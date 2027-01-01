const IS_AR = document.documentElement.lang === 'ar';
  const T = {
    // ── Common / Shared ──
    typeFirst: (name) => IS_AR ? `اكتب ${name} أولًا.` : `Type the ${name[0].toLowerCase()}${name.slice(1)} first.`,
    pageOf: (page, pages) => IS_AR ? `الصفحة ${page} من ${pages}` : `Page ${page} of ${pages}`,
    running: IS_AR ? 'جارٍ التنفيذ...' : 'Running...',
    saving: IS_AR ? 'جارٍ الحفظ...' : 'Saving...',
    run: IS_AR ? 'تشغيل' : 'Run',
    cancel: IS_AR ? 'إلغاء' : 'Cancel',
    view: IS_AR ? 'عرض' : 'View',
    copy: IS_AR ? 'نسخ' : 'Copy',
    copyFailed: IS_AR ? 'تعذّر النسخ.' : 'Could not copy.',
    lastUpdate: IS_AR ? 'آخر تحديث' : 'Last update',
    students: IS_AR ? 'الطلاب' : 'Students',
    recentStudents: IS_AR ? 'الطلاب الأخيرون' : 'Recent students',
    pages: IS_AR ? 'الصفحات' : 'Pages',
    goFound: (n) => (IS_AR ? `النتائج: ${n}` : `${n} result${n === 1 ? '' : 's'}`),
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

    // ── Plan Viewer ──
    showPrereqFor: (c) => IS_AR ? `عرض متطلبات ${c}` : `Show prerequisites for ${c}`,
    termHeading: (term) => IS_AR ? `الفصل ${term}` : `Term ${term}`,
    pqNoTerm: IS_AR ? 'بلا فصل' : 'No term',
    pqOnly: { M: IS_AR ? 'للطلاب' : 'men', F: IS_AR ? 'للطالبات' : 'women' },
    pqSum: (courses, hours) => IS_AR
      ? `${pluralAr(courses, { one: 'مقرر واحد', two: 'مقرران', few: '{n} مقررات', many: '{n} مقررًا', other: '{n} مقرر' })}، ${T.hoursText(hours)}`
      : `${courses} course${courses === 1 ? '' : 's'}, ${T.hoursText(hours)}`,
    pqHint: IS_AR ? 'اختر مقررًا لترى ما يتطلبه وما يفتحه.' : 'Choose a course to see what it needs and opens.',
    pqNeeds: IS_AR ? 'يتطلب' : 'Needs',
    pqNeedsNone: IS_AR ? 'بلا متطلبات سابقة' : 'No prerequisites',
    pqOpens: IS_AR ? 'ويفتح' : 'Opens',
    pqChain: (n) => IS_AR
      ? `أطول سلسلة: ${pluralAr(n, { two: 'فصلان', few: '{n} فصول', many: '{n} فصلًا', other: '{n} فصل' })}`
      : `Longest chain: ${n} terms`,
    pqFailed: IS_AR ? 'تعذّر تحميل الخطة.' : 'The plan could not be loaded.',
    pqLinksFailed: IS_AR ? 'تعذّر تحميل المتطلبات السابقة.' : 'The prerequisites could not be loaded.',
    preExport: (code) => IS_AR ? `تصدير ${code || 'XLSX'}` : `Export ${code || 'XLSX'}`,
    listSep: IS_AR ? '، ' : ', ',
    /* A word, not a dash: "—" is ambiguous between "no prerequisites" and "not
       known", and those are exactly the two states this column must keep
       apart — so each gets its own word. */
    noPrereqsShort: IS_AR ? 'لا يوجد' : 'None',
    prereqsUnknownShort: IS_AR ? 'غير متاح' : 'Unavailable',

    // ── One student ──
    sdStates: {
      passed: IS_AR ? 'مجتاز' : 'Passed',
      studying: IS_AR ? 'قيد الدراسة' : 'Studying',
      open: IS_AR ? 'متاح للتسجيل' : 'Can register',
      locked: IS_AR ? 'غير متاح' : 'Locked',
    },
    sdNoneIn: {
      open: IS_AR ? 'لا يوجد مقرر متاح للتسجيل.' : 'No course can be registered.',
      studying: IS_AR ? 'لا توجد مقررات قيد الدراسة.' : 'No course is being studied.',
      locked: IS_AR ? 'لا يوجد مقرر غير متاح.' : 'No course is locked.',
      passed: IS_AR ? 'لا توجد مقررات مجتازة.' : 'No course is passed.',
      all: IS_AR ? 'لا توجد مقررات في الخطة.' : 'The plan has no courses.',
    },
    sdNoMatch: IS_AR ? 'لا يوجد مقرر مطابق.' : 'No course matches.',
    sdChip: (code, state) => `${code}${IS_AR ? '، ' : ', '}${state}`,
    sdNextTerm: IS_AR ? 'أول فصل فيه مقرر متاح للتسجيل' : 'The first term with a course to register',
    sdInNext: IS_AR ? 'ضمن الفصل القادم' : 'In the next term',
    sdFailed: IS_AR ? 'لم يُجتز سابقًا' : 'Failed before',
    sdClear: IS_AR ? '(إلغاء التصفية)' : '(clear)',
    sdMet: IS_AR ? 'مستوفى' : 'Met',
    sdNotMet: IS_AR ? 'غير مستوفى' : 'Not met',
    sdEarnedHours: (n) => IS_AR ? `الساعات المكتسبة ${n}` : `${n} earned hours`,
    sdElective: (slot) => IS_AR ? `مقرر اختياري (${slot})` : `Elective (${slot})`,
    sdElectives: IS_AR ? 'أحد هذه المقررات' : 'One of these courses',
    sdWeight: (n) => IS_AR ? `الأهمية ${n}` : `Importance ${n}`,
    sdNeedsTitle: IS_AR ? 'المتطلبات' : 'Needs',
    sdNeedsNothing: IS_AR ? 'لا يتطلب أي مقرر.' : 'It needs no other course.',
    sdOpensTitle: IS_AR ? 'يفتح' : 'Opens',
    sdNeedsFirst: IS_AR ? 'ينقصه' : 'Needs first',
    sdHours: IS_AR ? 'الساعات' : 'Hours',
    sdPlanTerm: IS_AR ? 'فصل الخطة' : 'Plan term',
    sdNoneRecommended: IS_AR ? 'لا توجد مقررات موصى بها لهذا الفصل.' : 'No courses are recommended for this term.',
    sdRecommendFailed: IS_AR ? 'تعذّر تحميل المقررات الموصى بها.' : 'The recommended courses could not be loaded.',
    sdNoneToTake: IS_AR ? 'لا يوجد مقرر متاح للتسجيل.' : 'No course can be registered.',
    sdFewToTake: (n) => IS_AR
      ? (n ? `المقررات المتاحة للتسجيل: ${n} فقط` : 'لا يوجد مقرر متاح للتسجيل')
      : (n ? `Only ${n} course${n === 1 ? '' : 's'} can be registered` : 'No course can be registered'),
    sdManyLocked: (n) => IS_AR ? `المقررات غير المتاحة: ${n}` : `${n} courses are locked`,
    sdHoldsBack: (name, n) => IS_AR ? `المقررات التي تنتظر ${name}\u200F: ${n}` : `${n} courses wait for ${name}`,
    hoursText: (n) => IS_AR
      ? pluralAr(n, { one: 'ساعة واحدة', two: 'ساعتان', few: '{n} ساعات', many: '{n} ساعة', other: '{n} ساعة' })
      : `${n} hour${n === 1 ? '' : 's'}`,
    hoursShort: (n) => IS_AR ? `${n} س` : `${n} h`,
    none: IS_AR ? 'لا يوجد' : 'None',
    electiveUnnamed: IS_AR ? 'لم يحدد القسم المقرر بعد' : 'not named by the department yet',
    electiveUsed: IS_AR ? 'مقرراته مجتازة أو قيد الدراسة' : 'its courses are all passed or being taken',
    noDownstream: IS_AR ? 'لا يفتح أي مقرر آخر.' : 'It opens no other course.',
    failedLoadPlan: IS_AR ? 'تعذّر تحميل خطة الطالب.' : 'Failed to load student plan.',
    passFirst: IS_AR ? 'الأولوية للاجتياز' : 'Pass first',

    // ── Reading many students from the portal ──
    scLooking: IS_AR ? 'جارٍ فحص طلاب قاعدة البيانات…' : 'Checking the students of the database…',
    scRoster: (n, out) => IS_AR ? `الطلاب: ${n}، المستبعدون: ${out}` : `${n} student${n === 1 ? '' : 's'}, ${out} left out`,
    scCurrent: (n) => IS_AR ? `الطلاب الحاليون${n == null ? '' : `: ${n}`}` : `${n == null ? 'Current' : `${n} current`} student${n === 1 ? '' : 's'}`,
    scTermName: IS_AR ? 'الفصل' : 'Term',
    scAtOnce: IS_AR ? 'في الوقت نفسه' : 'At the same time',
    scTerm: (year, term) => IS_AR ? `الفصل ${term}، ${year}` : `Term ${term}, ${year}`,
    scStates: IS_AR
      ? { running: 'قيد التنفيذ', finished: 'اكتمل', stopped: 'توقف', failed: 'فشل', started: 'بدأ', idle: 'خامل' }
      : { running: 'Running', finished: 'Finished', stopped: 'Stopped', failed: 'Failed', started: 'Started', idle: 'Idle' },
    scDone: (n, all) => IS_AR ? safeHtml`الطلاب <b>${n}</b> من ${all}` : safeHtml`<b>${n}</b> of ${all} student${all === 1 ? '' : 's'}`,
    scLeft: (n) => IS_AR
      ? (n < 1 ? 'بقي أقل من دقيقة' : `بقي نحو ${pluralAr(n, { one: 'دقيقة', two: 'دقيقتين', few: '{n} دقائق', other: '{n} دقيقة' })}`)
      : n < 1 ? 'less than a minute left' : `about ${n} minute${n === 1 ? '' : 's'} left`,
    scTook: (n) => IS_AR
      ? (n < 1 ? 'أقل من دقيقة' : pluralAr(n, { one: 'دقيقة', two: 'دقيقتان', few: '{n} دقائق', other: '{n} دقيقة' }))
      : n < 1 ? 'less than a minute' : `${n} min`,
    scRead: IS_AR ? 'قُرئ' : 'Read',
    scNotRead: IS_AR ? 'لم يُقرأ' : 'Not read',
    scSpeed: IS_AR ? 'في الثانية' : 'Each second',
    scStarted: IS_AR ? 'البدء' : 'Started',
    scEnded: IS_AR ? 'الانتهاء' : 'Ended',
    scProcess: IS_AR ? 'رقم العملية' : 'Process',
    scPid: (pid) => IS_AR ? `العملية ${pid}` : `process ${pid}`,
    scMany: (n) => IS_AR ? `في الوقت نفسه: ${n}` : `${n} at the same time`,
    scExit: (code) => IS_AR ? `رمز الخروج ${code}` : `exit code ${code}`,
    scNoExit: IS_AR ? 'لم تُعرف نهايتها' : 'its end was not seen',
    scNoRuns: IS_AR ? 'لا توجد عمليات بعد.' : 'No runs yet.',
    scAll: IS_AR ? 'عرض الكل' : 'Show all',
    scLess: IS_AR ? 'عرض أقل' : 'Show less',
    scFromTo: IS_AR ? 'اكتب رقمًا من 1 إلى 8.' : 'Type a number from 1 to 8.',
    scrapeStatusUnavailable: IS_AR ? 'تعذّر تحميل حالة أداة الجلب.' : 'Could not load scraper status.',
    scrapeControlUnavailable: IS_AR ? 'العملية تعمل لكن مقبض التحكم فُقد بعد إعادة تشغيل خدمة الويب. لا يمكن إيقاف معرّف عملية غير موثوق؛ أعد تشغيل الخدمة أو الحاوية قبل أي تشغيل جديد.' : 'The scraper is running, but its control handle was lost after a web restart. An unverified PID cannot be stopped; restart the service or container before another run.',
    noLogsYet: IS_AR ? 'لا توجد سجلات حتى الآن.' : 'No logs yet.',
    startScrapeTitle: IS_AR ? 'بدء جلب البيانات؟' : 'Start batch scraping?',
    startScrapeBody: IS_AR ? 'سيتم تشغيل أداة الجلب في الخلفية.' : 'This will run the scraper in the background.',
    startScraping: IS_AR ? 'بدء الجلب' : 'Start scraping',
    failedStartScrape: (err) => IS_AR ? `تعذّر بدء الجلب: ${err}` : `Failed to start scrape: ${err}`,
    stopScrapeTitle: IS_AR ? 'إيقاف عملية الجلب؟' : 'Stop scraping process?',
    stopScrapeBody: IS_AR ? 'سيتم إرسال إشارة إيقاف. قد يُكمل الطالب الجاري معالجته.' : 'This will send a stop signal. Any in-progress student may still complete.',
    stopScraping: IS_AR ? 'إيقاف الجلب' : 'Stop scraping',
    failedStopScrape: (err) => IS_AR ? `تعذّر إيقاف الجلب: ${err}` : `Failed to stop scrape: ${err}`,
    databaseStudentsInvalid: (count) => IS_AR ? `لا يمكن البدء: توجد ${count} سجلات طلاب ناقصة أو غير صالحة.` : `Cannot start: ${count} database student records are incomplete or invalid.`,
    databaseStudentsEmpty: IS_AR ? 'لا يوجد طلاب في قاعدة البيانات.' : 'There are no students in the database.',
    databaseStudentsNoneEligible: IS_AR ? 'لا يوجد طلاب حاليون مؤهلون للجلب في قاعدة البيانات.' : 'There are no eligible current students to scrape.',
    databaseSourceUnavailable: IS_AR ? 'تعذّر فحص طلاب قاعدة البيانات.' : 'Could not inspect the database student roster.',
    oracleSelectFile: IS_AR ? 'يُرجى اختيار ملف Oracle.' : 'Please select an Oracle file.',
    oracleGenerated: (count, path, skipped) => IS_AR
      ? `الطلاب: ${count}، في الملف \u2068${path}\u2069${skipped ? `، الأسطر المتجاوَزة: ${skipped}` : ''}`
      : `${count} student${count === 1 ? '' : 's'} in ${path}${skipped ? `, ${skipped} line${skipped === 1 ? '' : 's'} skipped` : ''}`,
    failedGenerateCsv: IS_AR ? 'تعذّر إنشاء ملف CSV' : 'Failed to generate CSV',

    // ── What a cohort should take next, and why a course is recommended ──
    baOf: (n) => IS_AR ? (n < 20 ? `المقررات: ${n}` : `المقررات الأكثر توصية: ${n}`) : n < 20 ? `${n} course${n === 1 ? '' : 's'}` : `${n} most recommended courses`,
    baStudents: IS_AR ? 'الطلاب' : 'Students',
    daId: IS_AR ? 'الرقم' : 'ID',
    daProgram: IS_AR ? 'البرنامج' : 'Program',
    daTerm: IS_AR ? 'الفصل الفعلي' : 'Real term',
    daNext: IS_AR ? 'الفصل التالي' : 'Next term',
    daRecommended: IS_AR ? 'المقررات الموصى بها' : 'Recommended',
    daSome: (some, none) => IS_AR ? `لديهم توصيات: ${some}، بدون توصيات: ${none}` : `${some} with a recommendation, ${none} without`,

    // ── Debug Report ──
    debugReport: IS_AR ? 'تقرير التشخيص' : 'Debug report',
    networkErrorDebug: IS_AR ? 'خطأ في الاتصال أثناء تحميل تقرير التشخيص.' : 'Network error while loading debug report.',
    debugFailed: IS_AR ? 'فشل تقرير التشخيص' : 'Debug report failed',
    failedLoadDebug: IS_AR ? 'تعذّر تحميل تقرير التشخيص.' : 'Failed to load debug report.',
    debugCopied: IS_AR ? 'تم نسخ ملخص التشخيص' : 'Debug summary copied',
    debugLoaded: IS_AR ? 'تم تحميل تقرير التشخيص' : 'Debug report loaded',

    // ── Conflict Matrix ──
    conflictMatrixFailed: IS_AR ? 'فشل تحميل مصفوفة التعارض' : 'Conflict matrix failed',
    and: IS_AR ? 'و' : 'and',
    cmCount: (n, all) => n === all ? T.hpCount(n) : IS_AR ? `الطلاب: ${n} من ${all}` : `${n} of ${all} students`,
    cmOf: (courses, pairs) => IS_AR ? `المقررات: ${courses}، الأزواج: ${pairs}` : `${courses} course${courses === 1 ? '' : 's'}, ${pairs} pair${pairs === 1 ? '' : 's'}`,
    cmTip: (n) => IS_AR ? `الطلاب المشتركون: ${n}` : `${n} student${n === 1 ? '' : 's'} in both`,
    cmBoth: (one, other, n) => IS_AR ? `${one} و ${other}، الطلاب المشتركون: ${n}` : `${one} and ${other}: ${n} student${n === 1 ? '' : 's'} in both`,
    cmOwn: (code, n) => IS_AR ? `${code}\u200F، الطلاب: ${n}` : `${code}: ${n} student${n === 1 ? '' : 's'}`,
    cmMore: (n) => IS_AR ? `عرض الباقي: ${n}` : `${n} more`,
    cmAll: (n) => IS_AR ? `عرض كل الأزواج: ${n}` : `All ${n} pairs`,
    cmNobody: IS_AR ? 'لا يوجد طالب بهذه الخيارات.' : 'There is no student with these choices.',
    cmNoCourse: IS_AR ? 'لا يوجد مقرر موصى به لهؤلاء الطلاب.' : 'No course is recommended to these students.',

    // ── Who may take a course ──
    elCount: (n) => IS_AR ? `المؤهلون: ${n}` : `${n} eligible`,
    elOf: (n) => IS_AR ? `من أصل ${n}` : `of ${n} student${n === 1 ? '' : 's'}`,
    elOfPlan: (n, all) => IS_AR ? `${n} من ${all}` : `${n} of ${all}`,
    elNobody: IS_AR ? 'لا يوجد طلاب مؤهلون بهذه الخيارات.' : 'Nobody may take it with these choices.',
    elNotInPlan: (code, program) => IS_AR
      ? (program ? `المقرر ${code} ليس في خطة ${program}.` : `المقرر ${code} ليس في أي خطة.`)
      : (program ? `${code} is not in the plan of ${program}.` : `${code} is in no plan.`),
    elPrograms: IS_AR ? 'البرامج' : 'Programs',
    failedLoadEligibility: IS_AR ? 'تعذّر تحميل تقرير الأهلية.' : 'Failed to load eligibility report.',
    elGpa: IS_AR ? 'المعدل' : 'GPA',
    elJoined: IS_AR ? 'الالتحاق' : 'Joined',
    idsCopied: (n) => IS_AR ? `تم نسخ ${n} رقم طالب — الصقها في صفحة التوافر الجماعي` : `Copied ${n} student IDs — paste into Group Availability`,

    // ── Advisor ──
    aaMissing: IS_AR
      ? { advId: 'اكتب رقم المرشد.', advName: 'اكتب الاسم الكامل.', advEmail: 'اكتب البريد الإلكتروني.', advDept: 'اكتب قسمًا واحدًا على الأقل.' }
      : { advId: 'Type the advisor ID.', advName: 'Type the full name.', advEmail: 'Type the email.', advDept: 'Type at least one department.' },
    aaRefused: IS_AR
      ? { advId: 'رقم المرشد غير صالح أو موجود مسبقاً.', advName: 'الاسم غير صالح.', advEmail: 'البريد الإلكتروني غير صالح أو مستخدم مسبقاً.', advDept: 'القسم غير صالح.' }
      : { advId: 'Advisor ID is invalid or already exists.', advName: 'The name is invalid.', advEmail: 'Email is invalid or already used.', advDept: 'The department is invalid.' },
    aaEmail: IS_AR ? 'اكتب البريد كاملًا، مثل advisor@uni.edu.' : 'Type the whole address, like advisor@uni.edu.',
    advisorSaved: (id, name) => IS_AR ? `تم حفظ المرشد: ${id} • ${name}` : `Advisor saved: ${id} • ${name}`,

    // ── High Priority ──
    hpCount: (n) => IS_AR ? `الطلاب: ${n}` : `${n} student${n === 1 ? '' : 's'}`,
    hpThis: IS_AR ? 'النواقص لهذا النمط' : 'Missing this parity',
    hpOther: IS_AR ? 'النواقص للنمط الآخر' : 'Missing other',
    hpTotal: IS_AR ? 'الإجمالي' : 'Total',
    hpSooner: (n) => IS_AR ? (n === 1 ? 'أبكر بفصل' : n === 2 ? 'أبكر بفصلين' : `أبكر بـ${n} ${n <= 10 ? 'فصول' : 'فصلًا'}`) : `${n} ${n === 1 ? 'term' : 'terms'} sooner`,
    hpElective: (slot) => IS_AR ? safeHtml`المقرر الاختياري <bdi>${slot}</bdi>` : `elective ${slot}`,
    hpNeedsSwap: IS_AR ? 'الجدول ممتلئ: بدلًا من مقرر آخر' : 'timetable full: in place of another course',
    hpTermsOnly: (terms) => {
      const each = terms.map((one) => one.split('/')).map(([year, term]) => (IS_AR ? `السنة ${year}، الفصل ${term}` : `Term ${term}, ${year}`));
      return IS_AR ? `خيار «يقرّب التخرج» يقارن بجدول الطالب في الفصل. اختر: ${each.join('، أو ')}.` : `"Shortens graduation" compares with the timetable students have in the term. Choose ${each.join(', or ')}.`;
    },
    hpMainTerms: IS_AR ? 'هذا التقرير للفصل 1 أو الفصل 2.' : 'This report is for Term 1 or Term 2.',
    hpJoinYearsInvalid: IS_AR ? 'اكتب سنة الالتحاق هكذا: 45 أو 1445. ولأكثر من سنة: 44, 45.' : 'Write the join year like 45 or 1445. For more than one: 44, 45.',

    // ── Export ──
    linkCopied: IS_AR ? 'تم نسخ الرابط' : 'Link copied',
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

    // ── Strings the panels' scripts write after load ──
    /* Words from fixed vocabularies the server sends (recommendation mode,
       trace status, scrape action): translated for display only, never
       compared. Any other value passes through unchanged. */
    modeLabel: (m) => (IS_AR ? ({ strict: 'صارم', relaxed: 'مرن' }[m] || m) : m),
    traceStatus: (s) => (IS_AR ? { PASSED: 'مُجتاز', STUDYING: 'قيد الدراسة', MISSING: 'ناقص' } : { PASSED: 'Passed', STUDYING: 'Studying', MISSING: 'Missing' })[s] || s,
    networkError: IS_AR ? 'خطأ في الاتصال' : 'Network error',
    networkRequestFailed: IS_AR ? 'خطأ في الاتصال بالشبكة.' : 'Network request failed.',
    networkRetriesFailed: IS_AR ? 'تعذّر الاتصال بالشبكة بعد عدة محاولات' : 'Network request failed after retries',
    missingRequired: (label, fields) => IS_AR ? `${label}: حقول مطلوبة غير مكتملة (${fields})` : `${label}: missing required fields (${fields})`,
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
    failedSaveAdvisor: IS_AR ? 'تعذّر حفظ المرشد.' : 'Failed to save advisor.',
    seedFailedMeta: IS_AR ? 'فشل بذر المرشدين.' : 'Seed advisors failed.',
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
    seedSucceeded: IS_AR ? 'تم بذر المرشدين بنجاح' : 'Advisors seeded successfully',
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
  const main = document.querySelector('main');
  /* The field that is ready to type in when a panel opens. */
  const PANEL_FOCUS = {
    student: 'studentIdInput', batch: 'batchYear', prereq: 'preProgram',
    scrape: 'scrapeSource', debug: 'dbgYear', conflictmatrix: 'cmYear',
    eligibility: 'elCourse', advisoradmin: 'advId', highpriority: 'hpYear',
    plan: 'planProgram',
  };
  /* Open one panel. Its name over the page is the one it has in the menu, and a panel that is a
     work of its own (data-fill) gets the window to its edges. */
  function activatePanel(target) {
    const panel = document.getElementById(target);
    panels.forEach((one) => { one.classList.toggle('active', one === panel); one.hidden = one !== panel; });
    links.forEach((one) => one.classList.toggle('active', one.dataset.target === target));
    const link = [...links].find((one) => one.dataset.target === target);
    const name = link?.querySelector('.nav-t')?.textContent.trim() || panel?.dataset.name;
    if (name) q('currentModule').textContent = name;
    if (panel?.dataset.fill) main.dataset.fill = panel.dataset.fill; else delete main.dataset.fill;
    document.querySelectorAll('.db-acts').forEach((one) => { one.hidden = one.dataset.for !== target; });
    panel?.dispatchEvent(new Event('db:open'));
    main.scrollTop = 0;
    if (!panel || target === 'overview') return;
    const starting = document.readyState !== 'complete';
    const begin = () => {
      const field = q(PANEL_FOCUS[target]);
      if (starting && field?.value && target === 'student') return; // the address named the student
      if (field) { field.focus({ preventScroll: true }); if (field.value) field.select?.(); return; }
      const heading = panel.querySelector('h2, h3, h4');
      if (!heading) return;
      if (!heading.hasAttribute('tabindex')) heading.setAttribute('tabindex', '-1');
      heading.focus({ preventScroll: true });
    };
    /* A page that opens at #panel loses its focus once more when it has loaded. */
    if (starting) window.addEventListener('load', () => setTimeout(begin), { once: true });
    else requestAnimationFrame(begin);
  }

  links.forEach(link => link.addEventListener('click', (e) => {
    e.preventDefault();
    const target = link.dataset.target;
    if (!target) return;
    activatePanel(target);
    // pushState updates the URL without triggering the browser's
    // native scroll-to-anchor behaviour that location.hash causes.
    history.pushState(null, '', '#' + target);
  }));

  // ── The first page ────────────────────────────────────────────
  /* A row that leads somewhere: a press anywhere on it is a press on its link, or its button. */
  document.addEventListener('click', (e) => {
    const row = e.target.closest('tr.db-go');
    if (!row || e.target.closest('a, button, input, label') || String(window.getSelection())) return;
    row.querySelector('a, button').click();
  });
  /* Who waits for an advisor: all of them, or those with one kind of question. */
  q('ovTabs')?.addEventListener('click', (e) => {
    const tab = e.target.closest('[data-show]');
    if (!tab) return;
    const queue = q('ovQueue'), kind = tab.dataset.show;
    q('ovTabs').querySelectorAll('.ux-tab').forEach((one) => one.classList.toggle('active', one === tab));
    queue.dataset.show = kind;
    queue.setAttribute('aria-labelledby', tab.id);
    if (q('ovClear')) q('ovClear').hidden = Boolean(queue.querySelector(kind === 'all' ? 'tr[data-kind]' : `tr[data-kind="${kind}"]`));
  });


  // ── The plan of a programme, and what comes before what ───────
  /* Two panels: `prereq` has the map, `plan` the list, the terms and the map again. */
  const planField = { prereq: 'preProgram', plan: 'planProgram' };
  const planCode = (code) => String(code ?? '').toUpperCase().replace(/\s+/g, '');
  const plans = new Map(); // programme -> the promise of its plan

  /* A plan and its prerequisites, asked for once. Without the second the plan still shows, and says
     what is missing (`known`); the next time both are asked for again. */
  function planOf(program) {
    if (!plans.has(program)) {
      const of = `program=${encodeURIComponent(program)}`, { year, term } = q('plan').dataset;
      const late = new Promise((_done, give) => { setTimeout(give, 10000); });
      const asked = Promise.all([
        fetchJsonWithRetry(`/report/program-plan/?${of}&year=${year}&term=${term}`).catch(() => ({ data: { error: T.networkErrorReport } })),
        Promise.race([fetchJsonWithRetry(`/report/prerequisites/?${of}`), late]).catch(() => null),
      ]).then(([plan, before]) => {
        if (!plan.res?.ok || !plan.data?.items?.length) throw new Error(preciseError(plan.res, plan.data, T.pqFailed));
        const read = readPlan(program, plan.data.items, before?.res?.ok ? before.data?.items : null);
        if (!read.known) plans.delete(program);
        return read;
      });
      plans.set(program, asked);
      asked.catch(() => plans.delete(program));
    }
    return plans.get(program);
  }

  function readPlan(program, rows, before) {
    const needs = new Map(), opens = new Map();
    const join = (map, from, to) => { if (!map.get(from)?.includes(to)) map.set(from, [...(map.get(from) || []), to]); };
    (before || []).forEach((row) => String(row.prerequisite_course_code).split(',').map(planCode).filter(Boolean)
      .forEach((one) => join(needs, planCode(row.course_code), one)));
    const courses = rows.map((row) => {
      const code = planCode(row.course_code), own = needs.get(code) || [];
      // An elective is the courses named for it. Each needs something else; one alone speaks for it.
      const named = row.electives || [], shown = named.length ? named : [row];
      if (named.length === 1) named[0].prerequisites.forEach((one) => join(needs, code, one));
      return {
        code, elective: row.elective, term: row.programme_term, hours: Number(row.credit_hours) || 0,
        slot: named.length ? code : '',
        codes: shown.map((one) => one.course_code),
        // Men and women can have different ones: then each says whose it is.
        names: shown.map((one) => (courseDisplayName(one.course_name) || one.course_code) + (one.sides?.length === 1 ? ` (${T.pqOnly[one.sides[0]]})` : '')),
        needs: shown.map((one) => [...new Set([...own, ...(one.prerequisites || [])])]),
      };
    });
    const links = [...needs].flatMap(([to, all]) => all.map((from) => ({ course_code: to, prerequisite_course_code: from })));
    links.forEach((one) => join(opens, one.prerequisite_course_code, one.course_code));
    const numbers = [...new Set(courses.map((c) => c.term))].sort((a, b) => (a ?? 99) - (b ?? 99));
    const terms = numbers.map((term) => {
      const its = courses.filter((c) => c.term === term);
      return { name: term ? T.termHeading(term) : T.pqNoTerm, courses: its, hours: its.reduce((sum, c) => sum + c.hours, 0) };
    });
    return {
      program, courses, terms, links, needs, opens, known: Boolean(before),
      of: new Map(courses.map((c) => [c.code, c])),
      hours: terms.reduce((sum, one) => sum + one.hours, 0),
    };
  }
  /* "CS403 +2": the first of the courses an elective can be, in the room of one code. */
  const pqLabel = (c) => c.codes[0] + (c.codes.length > 1 ? ` +${c.codes.length - 1}` : '');
  const pqName = (c) => (c.names.length > 2 ? `${c.names[0]} / …` : c.names.join(' / ')) + (c.slot ? ` (${c.slot})` : '');

  /* The courses that can only follow one another, a term each: the longest such row of the plan. */
  function longestChain(plan) {
    const rows = new Map();
    const row = (code, after) => {
      if (rows.has(code)) return rows.get(code);
      if (after.includes(code)) return [];
      const before = (plan.needs.get(code) || []).filter((one) => !sdNeed(one).hours).map((one) => row(one, [...after, code]));
      const found = [...before.reduce((best, one) => (one.length > best.length ? one : best), []), code];
      rows.set(code, found);
      return found;
    };
    return plan.courses.map((c) => row(c.code, [])).reduce((best, one) => (one.length > best.length ? one : best), []);
  }

  /* A map with the line at its foot: what the chosen course needs and opens, and the longest chain. */
  const phone = window.matchMedia('(max-width: 768px)');
  const filled = window.matchMedia('(min-width: 1025px) and (min-height: 640px)'); // the pane is as high as the window lets it
  function prereqMap(id) {
    const host = q(id), [about, chain] = host.nextElementSibling.children;
    let plan = null, drawn = null, chosen = '', mode = 'depth', places = null;
    const label = (code) => (plan.of.has(code) ? pqLabel(plan.of.get(code)) : code);
    const tell = (one) => {
      chosen = one?.code || '';
      if (!one) { about.textContent = T.pqHint; return; }
      const needs = plan.needs.get(chosen) || [], opens = plan.opens.get(chosen) || [];
      const words = needs.map((code) => (sdNeed(code).hours ? sdNeed(code).name : label(code))).join(T.listSep);
      about.innerHTML = safeHtml`<span><b><bdi dir="ltr">${one.label}</bdi></b> <bdi>${one.name}</bdi></span>
        <span>${needs.length ? safeHtml`${T.pqNeeds} <bdi>${words}</bdi>` : T.pqNeedsNone}</span>
        ${opens.length ? safeHtml`<span>${T.pqOpens} <bdi>${opens.map(label).join(T.listSep)}</bdi></span>` : ''}`;
    };
    const draw = () => {
      if (!plan) return;
      const each = (of) => Object.fromEntries(plan.courses.map((c) => [c.code, of(c)]));
      const held = chosen;
      drawn = PrereqGraph.render(plan.links, host, {
        // A phone has the courses of a term under each other, and no room for lines.
        mode: phone.matches ? 'term' : mode,
        termOf: each((c) => c.term), nameOf: each(pqName), labelOf: each(pqLabel), hoursOf: each((c) => c.hours),
        extraNodes: plan.courses.map((c) => c.code), legend: false, onChoose: tell,
      });
      const map = host.querySelector('.has-lines'), lines = map?.querySelector('svg');
      // Ten terms fit a window of 1280.
      if (map) map.style.minWidth = `${parseFloat(map.style.minWidth) - 14}px`;
      places = map && {
        map, lines, top: parseFloat(lines.style.top), tall: parseFloat(lines.style.height),
        boxes: [...map.querySelectorAll('.pg-node')].map((box) => [box, parseFloat(box.style.top), parseFloat(box.style.height)]),
      };
      spread();
      tell(null);
      if (held) drawn.choose(held);
    };
    /* The rows of the map with lines move apart where the window is higher, and a little together
       where it then fits. What is wrong in the plan is said under it. */
    const spread = () => {
      if (!places || !host.clientHeight) return;
      const { map, lines, top, tall, boxes } = places, said = host.querySelector('.pg-warn');
      const room = filled.matches ? (host.clientHeight - 34 - top - (said ? said.offsetHeight + 12 : 0)) / tall : 1;
      const k = room < .9 ? 1 : Math.min(room, 1.8);
      map.style.height = `${top + tall * k}px`;
      lines.style.height = `${tall * k}px`;
      boxes.forEach(([box, its, high]) => { box.style.top = `${top + (its + high / 2 - top) * k - high / 2}px`; });
    };
    new ResizeObserver(spread).observe(host);
    phone.addEventListener('change', draw);
    return {
      show(next) {
        if (next === plan) return;
        plan = next;
        chosen = '';
        draw();
        const row = longestChain(plan);
        chain.hidden = row.length < 2;
        chain.innerHTML = safeHtml`<span>${T.pqChain(row.length)}</span> ${row.map((code, i) => safeHtml`${i ? uiIcon('chevron-forward', 13) : ''}<b><bdi dir="ltr">${label(code)}</bdi></b>`)}`;
      },
      lay(next) { mode = next; draw(); },
      has: (program, code) => plan?.program === program && plan.of.has(code),
      find: (text) => drawn?.find(text),
      choose(code) {
        drawn.choose(code);
        // A map that was hidden gets its shape in the next frame, and the course its place.
        requestAnimationFrame(() => requestAnimationFrame(() => {
          host.querySelector('.is-on')?.scrollIntoView({ block: 'center', inline: 'center' });
        }));
      },
    };
  }
  const planMap = { prereq: prereqMap('preGraph'), plan: prereqMap('planMap') };

  /* The list: a term after the other, and what each course needs; "Unavailable" where that is not
     known, which is not "None". */
  function drawPlanList(plan) {
    const first = (c) => c.needs.map((one) => (one.length ? sdNeeds(one) : T.noPrereqsShort)).join(' / ');
    document.querySelector('#planTable tbody').innerHTML = safeHtml`${plan.terms.map((one) => safeHtml`
      <tr role="row" class="table-group-row"><th role="rowheader" scope="rowgroup" colspan="4">${one.name} <span class="n">${T.pqSum(one.courses.length, one.hours)}</span></th></tr>
      ${one.courses.map((c) => safeHtml`<tr role="row">
        <td role="cell" class="is-main pq-code"><button type="button" data-course="${c.code}" title="${T.showPrereqFor(pqLabel(c))}"><bdi dir="ltr">${c.codes.join(' / ')}</bdi></button>${c.slot ? safeHtml`<small>${T.hpElective(c.slot)}</small>` : ''}</td>
        <td role="cell" class="is-main pq-name"><bdi>${c.names.join(' / ')}</bdi></td>
        <td role="cell" class="pq-first${c.needs.some((each) => each.length) ? '' : ' db-no'}${plan.known && !c.needs.some((each) => each.length) ? ' is-none' : ''}" data-label="${T.sdNeedsTitle}">${plan.known ? first(c) : T.prereqsUnknownShort}</td>
        <td role="cell" class="num pq-hours" data-label="${T.sdHours}">${c.hours}</td>
      </tr>`)}`)}`;
    clearTableSort(q('planTable'));
  }
  /* The terms beside each other, each under how many of the most hours it has. */
  function drawPlanTerms(plan) {
    const host = q('planTerms'), most = Math.max(...plan.terms.map((one) => one.hours), 1);
    const first = (c) => (c.needs.length === 1 && c.needs[0].length ? safeHtml`<span class="pq-needs"><bdi>${sdNeeds(c.needs[0])}</bdi></span>` : '');
    Object.entries({
      n: plan.terms.length,
      half: Math.ceil(plan.terms.length / 2),
      rows: 1 + Math.max(...plan.terms.map((one) => one.courses.length)),
    }).forEach(([name, n]) => host.style.setProperty(`--${name}`, n));
    host.innerHTML = safeHtml`${plan.terms.map((one) => safeHtml`<section class="pq-term">
      <div class="pq-h"><h2>${one.name}</h2><span class="num" title="${T.hoursText(one.hours)}">${one.hours}</span>${barOf(one.hours / most)}</div>
      ${one.courses.map((c) => safeHtml`<button type="button" class="${c.elective ? 'pq-course is-elective' : 'pq-course'}" data-course="${c.code}" title="${c.names.length > 2 ? c.names.join(' / ') : ''}">
        <span class="pq-top"><b><bdi dir="ltr">${pqLabel(c)}</bdi></b><span title="${T.hoursText(c.hours)}">${c.hours}</span></span><span class="pq-name"><bdi lang="${/[\u0600-\u06ff]/.test(pqName(c)) ? 'ar' : 'en'}">${pqName(c)}</bdi></span>${first(c)}</button>`)}
    </section>`)}`;
  }

  /* One of the three views of the plan. ux-controls.js keeps the rest of what a tab is. */
  function showPlanView(name) {
    q('planTabs').querySelectorAll('[data-plan-tab]').forEach((tab) => {
      const on = tab.dataset.planTab === name;
      tab.classList.toggle('active', on);
      q(`planView${tab.dataset.planTab}`).hidden = !on;
    });
    q('plan').dataset.view = name;
  }
  q('planTabs').addEventListener('click', (e) => {
    const tab = e.target.closest('[data-plan-tab]');
    if (tab) showPlanView(tab.dataset.planTab);
  });
  /* A course of the list or of the terms leads to its place on the map. */
  q('plan').addEventListener('click', (e) => {
    const one = e.target.closest('[data-course]');
    if (!one) return;
    showPlanView('Map');
    planMap.plan.choose(one.dataset.course);
    q('planMap').querySelector('.is-on')?.focus({ preventScroll: true });
  });

  /* Each panel shows the plan of the programme in its bar, from when it is opened. The other panel
     is about the same programme. */
  Object.entries(planField).forEach(([id, fieldId]) => {
    const panel = q(id), field = q(fieldId);
    const [note, before, after] = ['.db-note', '.db-before', '.db-after'].map((one) => panel.querySelector(one));
    const sums = [...panel.querySelectorAll('.pq-sum'), ...document.querySelectorAll(`.db-acts[data-for="${id}"] .pq-sum`)];
    let shown = '';
    const show = async () => {
      const program = field.value;
      if (!program || program === shown) return;
      shown = program;
      [before, after].forEach((one) => one.setAttribute('aria-busy', 'true'));
      let plan = null, wrong = '';
      try { plan = await planOf(program); } catch (error) { wrong = error.message; }
      if (shown !== program) return;
      [before, after].forEach((one) => one.removeAttribute('aria-busy'));
      if (!plan?.known) {
        shown = ''; // the same programme may be asked for again
        wrong ||= T.pqLinksFailed;
      }
      // The map is nothing without the prerequisites; the plan is.
      const there = id === 'plan' ? Boolean(plan) : Boolean(plan?.known);
      note.firstElementChild.textContent = wrong;
      note.hidden = !wrong;
      note.dataset.tone = there ? 'warning' : 'critical';
      before.hidden = true;
      after.hidden = !there;
      sums.forEach((one) => { one.textContent = there ? T.pqSum(plan.courses.length, plan.hours) : ''; });
      if (!there) return;
      if (id === 'plan') { drawPlanList(plan); drawPlanTerms(plan); }
      planMap[id].show(plan);
      if (id === 'prereq') preFind();
    };
    panel.addEventListener('db:open', show);
    note.querySelector('button').addEventListener('click', show);
    field.addEventListener('change', () => {
      Object.values(planField).forEach((other) => { q(other).value = field.value; });
      preLink();
      show();
    });
  });

  q('preMode').addEventListener('click', (e) => {
    const one = e.target.closest('[data-mode]');
    if (!one || one.getAttribute('aria-pressed') === 'true') return;
    q('preMode').querySelectorAll('[data-mode]').forEach((other) => other.setAttribute('aria-pressed', String(other === one)));
    planMap.prereq.lay(one.dataset.mode);
    preFind();
  });
  /* The course to find steps out of the others; Enter chooses it. Typed as its code it is also the
     one the file is about. */
  const preLink = () => {
    const code = planCode(q('preCourse').value), program = q('preProgram').value;
    const one = planMap.prereq.has(program, code) ? code : '';
    q('preXlsx').href = `/export/prerequisites.xlsx?program=${encodeURIComponent(program)}&course_code=${encodeURIComponent(one)}`;
    q('preXlsx').querySelector('.db-word').textContent = T.preExport(one);
  };
  const preFind = () => { planMap.prereq.find(q('preCourse').value); preLink(); };
  q('preCourse').addEventListener('input', preFind);
  q('preCourse').form.addEventListener('submit', (e) => {
    e.preventDefault();
    const code = planMap.prereq.find(q('preCourse').value);
    if (!code) return;
    planMap.prereq.find('');
    planMap.prereq.choose(code);
  });
  preLink();

  // ── One student ───────────────────────────────────────────────
  /* The plan as a map, its courses by state, what to take next, and the course that is chosen.
     `sd` is what the server said about the student; `sdSeen` is what the list shows of it. */
  let sd = null;
  const sdSeen = { state: 'open', term: null, waits: null };
  const SD_PILLS = { passed: 'pill-g', studying: 'pill-b', open: 'pill-g is-ring', locked: 'pill-muted' };
  const SD_KEYS = { passed: 'is-passed', studying: 'is-studying', open: 'is-open', locked: 'is-locked' };
  const SD_RANK = { passed: 0, studying: 1, open: 2, locked: 3 };

  /* A course that was failed is one to register again, or a locked one. */
  const sdState = (c) => (c.status === 'passed' || c.status === 'studying' ? c.status : c.can_register ? 'open' : 'locked');
  const sdPill = (state) => safeHtml`<span class="pill-status ${SD_PILLS[state]}">${T.sdStates[state]}</span>`;
  const sdMode = () => document.querySelector('input[name="mode"]:checked')?.value || 'strict';

  /* A course of the plan as a page writes it. An elective of the plan is the courses that are
     mapped to it this term; where none is, a note says why. */
  function sdLabel(c) {
    if (!c.electives?.length) return c.course_code;
    return c.electives.map((one) => one.course_code).join(' / ');
  }
  const sdName = (c) => (c.electives?.length ? c.electives.map((one) => one.course_name).join(' / ') : c.course_name);
  const sdNote = (c) => (!c.electives || c.electives.length ? '' : c.electives_used ? T.electiveUsed : T.electiveUnnamed);
  /* "146(HOURS)" is a number of earned hours; anything else is a course. */
  function sdNeed(code) {
    const hours = /^(\d+)\(HOURS\)$/.exec(code);
    return hours ? { hours: Number(hours[1]), name: T.sdEarnedHours(hours[1]) } : { code, name: code };
  }
  const sdNeeds = (codes) => codes.map((code) => sdNeed(code).name).join(T.listSep);

  const detectNextSuggestedTerm = (terms) => terms.find((t) => t.courses.some((c) => c.can_register))?.term ?? null;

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

  const sdByImportance = (a, b) => Number(b.importance_score || 0) - Number(a.importance_score || 0);

  /* What to take next: the recommendations for the chosen term, or as many hours as asked for. */
  function sdPicks() {
    const way = q('spTargetStrategy').value;
    if (way === 'recommended') {
      return (sd.recommended || []).map((code) => {
        const slot = sd.courses.find((c) => c.course_code === code || c.electives?.some((one) => one.course_code === code));
        const option = slot?.electives?.find((one) => one.course_code === code);
        return { code, slot: slot?.course_code, name: (option || slot)?.course_name || '', hours: (option || slot)?.credit_hours ?? null };
      });
    }
    const pool = sd.courses.filter((c) => c.can_register).sort(sdByImportance);
    return selectTargetPlanCourses(pool, sdTarget(), way).picks
      .map((c) => ({ code: sdLabel(c), slot: c.course_code, name: sdName(c), hours: c.credit_hours }));
  }
  const sdTarget = () => Number(q('spTargetCredits').querySelector('[aria-pressed="true"]')?.value || 18);

  function sdDrawNext() {
    const picks = sdPicks();
    const recommended = q('spTargetStrategy').value === 'recommended';
    const hours = picks.reduce((sum, one) => sum + Number(one.hours || 0), 0);
    sd.next = new Set(picks.map((one) => one.slot));
    q('spTargetCredits').hidden = recommended;
    q('sdNextHours').textContent = picks.length ? T.hoursText(hours) : '';
    q('sdMeter').toggleAttribute('hidden', recommended || !picks.length);
    q('sdMeter').firstElementChild.setAttribute('width', String(Math.min(100, (100 * hours) / sdTarget())));
    q('sdNext').innerHTML = picks.length
      ? safeHtml`${picks.map((one) => safeHtml`<li><button type="button" class="row-in" data-course="${one.slot || ''}"><bdi dir="ltr" class="row-code">${one.code}</bdi><span class="row-name"><bdi>${one.name}</bdi></span><span class="row-end">${one.hours ?? ''}</span></button></li>`)}`
      : safeHtml`<li class="db-none">${recommended ? (sd.recommended ? T.sdNoneRecommended : T.sdRecommendFailed) : T.sdNoneToTake}</li>`;
  }

  /* The plan at a glance. A press on a course chooses it; the same courses stand in the list, so
     the keyboard need not stop at each of them here. */
  function sdDrawMap() {
    const next = detectNextSuggestedTerm(sd.data.terms);
    q('sdMap').innerHTML = safeHtml`${sd.data.terms.filter((t) => t.courses.length).map((t) => safeHtml`<li>
      <button type="button" class="sd-term${t.term === next ? ' is-next' : ''}" data-term="${t.term}" aria-pressed="${String(sdSeen.term === t.term)}" title="${t.term === next ? T.sdNextTerm : ''}"><b>${T.termHeading(t.term)}</b><span>${T.hoursShort(t.courses.reduce((sum, c) => sum + Number(c.credit_hours || 0), 0))}</span></button>
      <div class="sd-chips">${t.courses.map((c) => safeHtml`<button type="button" tabindex="-1" class="sd-chip ${SD_KEYS[sdState(c)]}${c.electives?.length > 1 ? ' is-many' : ''}${c.course_code === sd.chosen ? ' is-on' : ''}" data-course="${c.course_code}" title="${sdName(c)}" aria-label="${T.sdChip(sdLabel(c), T.sdStates[sdState(c)])}"><bdi dir="ltr">${c.electives?.length ? c.electives[0].course_code + (c.electives.length > 1 ? ' +' + (c.electives.length - 1) : '') : c.course_code}</bdi></button>`)}</div>
    </li>`)}`;
  }

  function sdRows() {
    const find = foldSearch(q('sdFind').value);
    const sort = q('sdSort').value;
    const rows = sd.courses.filter((c) => (sdSeen.state === 'all' || sdState(c) === sdSeen.state)
      && (sdSeen.term === null || c.programme_term === sdSeen.term)
      && (!sdSeen.waits || c.missing_prereqs.includes(sdSeen.waits))
      && (!find || foldSearch(`${c.course_code} ${sdLabel(c)} ${sdName(c)}`).includes(find)));
    if (sort === 'importance') rows.sort(sdByImportance);
    else if (sort === 'status') rows.sort((a, b) => SD_RANK[sdState(a)] - SD_RANK[sdState(b)]);
    else if (sort === 'code') rows.sort((a, b) => String(a.course_code).localeCompare(String(b.course_code)));
    return rows;
  }

  function sdDrawList() {
    const rows = sdRows();
    q('sdList').dataset.show = sdSeen.state;
    q('sdList').setAttribute('aria-labelledby', `sdTab-${sdSeen.state}`);
    q('sdRows').innerHTML = safeHtml`${rows.map((c) => {
      const state = sdState(c), opens = sd.opens.get(c.course_code) || [];
      return safeHtml`<tr role="row" class="sd-row${c.course_code === sd.chosen ? ' selected' : ''}" data-course="${c.course_code}">
        <td role="cell" class="sd-mark">${sd.next.has(c.course_code) ? safeHtml`<span class="visually-hidden">${T.sdInNext}</span>` : ''}</td>
        <th role="rowheader" scope="row" class="sd-code is-main"><button type="button" class="row-code" aria-current="${String(c.course_code === sd.chosen)}"><bdi dir="ltr">${sdLabel(c)}</bdi>${c.electives?.length ? safeHtml` <small><bdi dir="ltr">${c.course_code}</bdi></small>` : ''}</button></th>
        <td role="cell" class="sd-name is-main"><div class="sd-named"><span><bdi>${sdName(c)}</bdi></span>${c.status === 'failed' ? safeHtml` <span class="pill-status pill-r">${T.sdFailed}</span>` : ''}${sdNote(c) ? safeHtml` <small>${sdNote(c)}</small>` : ''}</div></td>
        <td role="cell" class="sd-state">${sdPill(state)}</td>
        <td role="cell" class="num sd-hours" data-label="${T.sdHours}">${c.credit_hours ?? '–'}</td>
        <td role="cell" class="num sd-in" data-label="${T.sdPlanTerm}">${c.programme_term || '–'}</td>
        <td role="cell" class="num sd-weight">${Number(c.importance_score || 0).toFixed(1)}</td>
        <td role="cell" class="sd-lacks" data-label="${T.sdNeedsFirst}">${state === 'locked' ? sdNeeds(c.missing_prereqs) : ''}</td>
        <td role="cell" class="sd-opens${opens.length ? '' : ' is-none'}" data-label="${T.sdOpensTitle}">${opens.length ? safeHtml`<b>${opens.length}</b> <bdi dir="ltr">${opens.join(', ')}</bdi>` : safeHtml`<span class="db-no">–</span>`}</td>
      </tr>`;
    })}`;
    const filtered = sdSeen.term !== null || sdSeen.waits || q('sdFind').value.trim();
    q('sdNone').hidden = rows.length > 0;
    q('sdNone').textContent = rows.length ? '' : filtered ? T.sdNoMatch : T.sdNoneIn[sdSeen.state];
    q('sdList').querySelector('table').hidden = !rows.length;
    sdDrawOnly();
  }

  /* What narrows the list: one term, or the courses that wait for one other. The courses that hold
     the most back stand ready to be pressed beside the locked ones. */
  function sdDrawOnly() {
    const only = q('sdOnly');
    const hints = sdSeen.state === 'locked' ? sd.data.blocker_hints || [] : [];
    only.hidden = !hints.length && sdSeen.term === null;
    only.innerHTML = safeHtml`${hints.length ? safeHtml`<span class="sd-first">${T.passFirst}</span>${hints.map((h) => safeHtml`<button type="button" class="chip-toggle" data-waits="${h.course_code}" aria-pressed="${String(sdSeen.waits === h.course_code)}"><bdi>${sdNeed(h.course_code).name}</bdi> <span class="n">${h.blocks}</span></button>`)}` : ''}${sdSeen.term === null ? '' : safeHtml`<button type="button" class="chip-toggle" data-clear="term" aria-pressed="true">${T.termHeading(sdSeen.term)}<span class="visually-hidden"> ${T.sdClear}</span></button>`}`;
  }

  function sdDrawCourse() {
    const box = q('sdCourse');
    const c = sd.byCode.get(sd.chosen);
    box.hidden = !c;
    if (!c) return;
    const opens = sd.opens.get(c.course_code) || [];
    const needs = c.prerequisites.map((code) => {
      const need = sdNeed(code), other = sd.byCode.get(code);
      const met = !c.missing_prereqs.includes(code);
      return safeHtml`<li><span class="row-in">${need.code ? safeHtml`<bdi dir="ltr" class="row-code">${code}</bdi>` : ''}<span class="row-name"><bdi>${need.code ? other?.course_name || '' : need.name}</bdi></span><span class="row-end">${other ? sdPill(sdState(other)) : safeHtml`<span class="pill-status ${met ? 'pill-g' : 'pill-muted'}">${met ? T.sdMet : T.sdNotMet}</span>`}</span></span></li>`;
    });
    box.innerHTML = safeHtml`
      <h2 class="side-h sd-title"><bdi dir="ltr">${sdLabel(c)}</bdi> <span><bdi>${c.electives?.length > 1 ? T.sdElective(c.course_code) : sdName(c)}</bdi></span><span class="n sd-end">${c.credit_hours === null ? '' : T.hoursText(c.credit_hours)}</span></h2>
      ${sdNote(c) ? safeHtml`<p class="db-quiet">${sdNote(c)}</p>` : ''}
      <p class="sd-about">${sdPill(sdState(c))}<span>${T.termHeading(c.programme_term)}</span><span>${T.sdWeight(Number(c.importance_score || 0).toFixed(1))}</span></p>
      ${c.electives?.length > 1 ? safeHtml`<h3>${T.sdElectives}</h3><ul class="rows">${c.electives.map((one) => safeHtml`<li><span class="row-in"><bdi dir="ltr" class="row-code">${one.course_code}</bdi><span class="row-name"><bdi>${one.course_name}</bdi></span><span class="row-end">${sdPill(sdState(one))}</span></span></li>`)}</ul>` : ''}
      <h3>${T.sdNeedsTitle}</h3>${needs.length ? safeHtml`<ul class="rows">${needs}</ul>` : safeHtml`<p class="db-quiet">${T.sdNeedsNothing}</p>`}
      <h3>${T.sdOpensTitle}</h3>${opens.length ? safeHtml`<p class="sd-tags">${opens.map((code) => safeHtml`<button type="button" class="pill" data-course="${code}"><bdi dir="ltr">${code}</bdi></button>`)}</p>` : safeHtml`<p class="db-quiet">${T.noDownstream}</p>`}`;
  }

  function sdChoose(code, show = true) {
    if (!sd?.byCode.has(code)) return;
    sd.chosen = code;
    q('sdMap').querySelectorAll('.sd-chip').forEach((one) => one.classList.toggle('is-on', one.dataset.course === code));
    q('sdRows').querySelectorAll('tr').forEach((row) => {
      row.classList.toggle('selected', row.dataset.course === code);
      row.querySelector('button').setAttribute('aria-current', String(row.dataset.course === code));
    });
    sdDrawCourse();
    /* Where the panel stands under the list, it comes into view. */
    if (show && window.matchMedia('(max-width: 1024px)').matches) q('sdCourse').scrollIntoView({ behavior: 'smooth', block: 'start' });
  }

  function sdShow(state) {
    sdSeen.state = state;
    sdSeen.waits = null;
    q('sdTabs').querySelectorAll('.ux-tab').forEach((tab) => tab.classList.toggle('active', tab.dataset.show === state));
  }

  function sdDraw(data, recommended) {
    const courses = data.terms.flatMap((t) => t.courses);
    // An elective that a course of this term is taken for is being studied, as that course.
    for (const c of courses.filter((one) => one.taken)) {
      Object.assign(c, { status: 'studying', can_register: false, electives: [{ ...c.taken, course_name: c.taken.course_name || c.course_name }] });
    }
    sd = { data, courses, recommended, chosen: null, next: new Set(), byCode: new Map(courses.map((c) => [c.course_code, c])), opens: new Map() };
    courses.forEach((c) => c.prerequisites.forEach((code) => sd.opens.set(code, [...(sd.opens.get(code) || []), c.course_code])));
    const count = { all: courses.length, passed: 0, studying: 0, open: 0, locked: 0 };
    courses.forEach((c) => { count[sdState(c)] += 1; });

    const who = data.student;
    q('sdNumber').textContent = data.student_id;
    q('sdProgram').textContent = data.program;
    q('sdStanding').textContent = who.standing;
    q('sdStanding').hidden = !who.standing;
    q('sdName').textContent = who.name;
    q('sdGpa').textContent = who.gpa ?? '–';
    q('sdEarned').textContent = who.earned;
    q('sdHours').textContent = courses.reduce((sum, c) => sum + Number(c.credit_hours || 0), 0);
    q('sdRegistered').textContent = who.registered;
    q('sdPassed').textContent = count.passed;
    q('sdCourses').textContent = count.all;
    q('sdTabs').querySelectorAll('.ux-tab').forEach((tab) => { tab.querySelector('.ux-tab-count').textContent = count[tab.dataset.show]; });

    const alerts = [];
    if (count.open <= 2) alerts.push(['pill-r', T.sdFewToTake(count.open)]);
    else if (count.open <= 4) alerts.push(['pill-a', T.sdFewToTake(count.open)]);
    if (count.locked >= 10) alerts.push(['pill-a', T.sdManyLocked(count.locked)]);
    (data.blocker_hints || []).filter((h) => Number(h.blocks || 0) >= 3).slice(0, 3)
      .forEach((h) => alerts.push(['pill-r', T.sdHoldsBack(sdNeed(h.course_code).name, h.blocks)]));
    q('sdAlerts').hidden = !alerts.length;
    q('sdAlerts').innerHTML = safeHtml`${alerts.map(([tone, words]) => safeHtml`<li class="pill-status ${tone}">${words}</li>`)}`;

    sdSeen.term = null;
    q('sdFind').value = '';
    sdShow('open');
    sdDrawNext();
    sd.chosen = (sdRows()[0] || courses[0])?.course_code ?? null;
    sdDrawMap();
    sdDrawList();
    sdDrawCourse();
  }

  function sdLinks(number) {
    const asked = `student_id=${encodeURIComponent(number)}&year=${encodeURIComponent(q('sdYear').value)}&semester=${encodeURIComponent(q('sdTerm').value)}&mode=${sdMode()}`;
    q('studentCsvLink').href = `/export/student.csv?${asked}`;
    q('spCsvExport').href = `/export/student-plan.csv?student_id=${encodeURIComponent(number)}&eligibility_mode=${sdMode()}`;
    q('studentCtxFullProfile').href = `/planner/?student=${encodeURIComponent(number)}`;
    history.replaceState(null, '', `/?${asked}#student`);
    carry({ student_id: 'studentIdInput', year: 'sdYear', semester: 'sdTerm' });
    exSync();
  }

  /* What is on the page: nothing yet, a plan, or what went wrong. */
  function sdPage(error) {
    const loaded = Boolean(sd) && !error;
    q('sdError').hidden = !error;
    q('sdError').firstElementChild.textContent = error || '';
    ['sdFigures', 'sdWork'].forEach((id) => { q(id).hidden = !loaded; });
    document.querySelectorAll('.sd-loaded').forEach((one) => { one.hidden = !loaded; });
    q('sdEmpty').hidden = loaded || Boolean(error);
    if (!loaded) q('sdAlerts').hidden = true;
  }

  let sdAsked = 0;
  async function sdLoad(recommended) {
    const number = q('studentIdInput').value.trim();
    if (!number) return;
    const mine = ++sdAsked;
    const look = q('loadStudentPlan');
    look.setAttribute('aria-busy', 'true');
    q('sdWork').setAttribute('aria-busy', 'true');
    let res, data, next = recommended, error = '';
    try {
      const asked = `year=${encodeURIComponent(q('sdYear').value)}&semester=${encodeURIComponent(q('sdTerm').value)}&mode=${sdMode()}`;
      const [plan, said] = await Promise.all([
        fetchJsonWithRetry(`/report/student-plan/?student_id=${encodeURIComponent(number)}&eligibility_mode=${sdMode()}`),
        recommended ? null : fetchJsonWithRetry(`/recommend/${encodeURIComponent(number)}/?${asked}`).catch(() => null),
      ]);
      ({ res, data } = plan);
      if (said) next = said.res.ok ? said.data.recommendations : null;
      if (!res.ok || !Array.isArray(data?.terms)) error = preciseError(res, data, T.failedLoadPlan);
    } catch (err) {
      error = T.failedLoadPlan;
    }
    if (mine !== sdAsked) return;
    look.removeAttribute('aria-busy');
    q('sdWork').removeAttribute('aria-busy');
    if (error) sd = null;
    else { sdDraw(data, next ?? null); sdLinks(number); }
    sdPage(error);
  }

  q('sdForm').addEventListener('submit', (e) => { e.preventDefault(); sdLoad(); });
  q('sdMode').addEventListener('change', () => sdLoad());
  ['sdTerm', 'sdYear'].forEach((id) => q(id).addEventListener('change', () => { if (sd && q(id).checkValidity()) sdLoad(); }));
  q('spPrintPdf').onclick = () => window.print();
  q('copyStudentCsv').onclick = () => copyOut(q('studentCsvLink').href, T.linkCopied);
  q('sdTabs').addEventListener('click', (e) => {
    const tab = e.target.closest('[data-show]');
    if (!tab || !sd) return;
    sdShow(tab.dataset.show);
    sdDrawList();
  });
  q('sdSort').onchange = () => sdDrawList();
  q('sdFind').oninput = () => sdDrawList();
  q('sdMap').addEventListener('click', (e) => {
    const term = e.target.closest('[data-term]');
    if (!term) return;
    const number = Number(term.dataset.term);
    sdSeen.term = sdSeen.term === number ? null : number;
    sdShow('all');
    q('sdMap').querySelectorAll('.sd-term').forEach((one) => one.setAttribute('aria-pressed', String(Number(one.dataset.term) === sdSeen.term)));
    sdDrawList();
  });
  q('sdOnly').addEventListener('click', (e) => {
    const chip = e.target.closest('button');
    if (!chip) return;
    if (chip.dataset.clear) {
      sdSeen.term = null;
      q('sdMap').querySelectorAll('.sd-term').forEach((one) => one.setAttribute('aria-pressed', 'false'));
    } else {
      sdSeen.waits = sdSeen.waits === chip.dataset.waits ? null : chip.dataset.waits;
    }
    sdDrawList();
    (q('sdOnly').querySelector(`[data-waits="${chip.dataset.waits}"]`) || q('sdTabs').querySelector('.active')).focus();
  });
  q('student').addEventListener('click', (e) => {
    const one = e.target.closest('[data-course]');
    if (one && !String(window.getSelection())) sdChoose(one.dataset.course);
  });
  q('spTargetStrategy').onchange = () => { sdDrawNext(); sdDrawList(); };
  q('spTargetCredits').addEventListener('click', (e) => {
    const one = e.target.closest('button');
    if (!one) return;
    q('spTargetCredits').querySelectorAll('button').forEach((b) => b.setAttribute('aria-pressed', String(b === one)));
    sdDrawNext();
    sdDrawList();
  });
  /* The plan stands open where there is room for it beside its list. */
  q('sdPlan').open = !window.matchMedia('(max-width: 768px)').matches;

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

  // ── What the reports share ────────────────────────────────────
  /* What a field says, in the digits the server reads: a box, a list, or a choice between buttons. */
  function said(id) {
    const field = q(id);
    const text = field?.matches('.ux-seg') ? field.querySelector('input:checked')?.value : field?.value;
    const plain = String(text || '').trim().replace(/[\u0660-\u0669\u06f0-\u06f9]/g, (digit) => digit.charCodeAt(0) & 15);
    return field?.dataset.years === undefined ? plain : joinYears(plain) ?? plain;
  }
  /* The years of joining, as the numbers of their students begin: 1445 is 45, and several stand with
     commas. null for what is no such year: a report would find nobody, or everybody. */
  function joinYears(text) {
    const parts = text.split(/[,\u060c\s]+/).filter(Boolean);
    if (parts.some((part) => !/^\d{1,7}$/.test(part) || /^(19|20)\d\d$/.test(part))) return null;
    return parts.map((part) => part.replace(/^14(?=\d\d$)/, '')).join(',');
  }
  /* A question to the server: the name of each part with the field that says it, or with what works
     it out. */
  const question = (fields) => Object.entries(fields)
    .map(([name, one]) => `${name}=${encodeURIComponent(typeof one === 'function' ? one() : said(one))}`).join('&');

  /* What is said under the bar of a panel: what keeps it from an answer. About a field of the
     settings it stands over the settings, which cover that place, and about one in the list beside
     the field. The field is marked until somebody types. */
  function noteOf(panel) {
    const form = panel.querySelector('form'), note = panel.querySelector('.db-note');
    const say = (words, field) => {
      const settings = field?.closest('.fb-panel'), line = field?.closest('th');
      if (settings) settings.prepend(note); else if (line) line.append(note); else form.after(note);
      note.firstElementChild.textContent = words;
      note.hidden = !words;
      if (!field) return;
      if (settings) settings.closest('details').open = true;
      field.setAttribute('aria-invalid', 'true');
      field.focus();
    };
    panel.addEventListener('input', () => {
      const field = panel.querySelector('[aria-invalid]');
      if (!field) return;
      field.removeAttribute('aria-invalid');
      say('');
    });
    return say;
  }

  /* Links to a file of what the fields of a panel say, also before its report has run: at every
     change, and before the press that downloads, since a value the browser fills in sends no event.
     Where the report could not be asked for, its form says why instead. */
  function filesOf(panelId, fields, links, wrong) {
    const panel = q(panelId), form = panel.querySelector('form');
    const sync = () => Object.entries(links).forEach(([id, path]) => { q(id).href = `${path}?${question(fields)}`; });
    ['input', 'change'].forEach((type) => panel.addEventListener(type, sync));
    panel.addEventListener('reset', () => setTimeout(sync));
    Object.keys(links).forEach((id) => q(id).addEventListener('click', (e) => {
      sync();
      if (!amiss(form.querySelectorAll('input[id]')) && !wrong?.()) return;
      e.preventDefault();
      form.requestSubmit();
    }));
    sync();
    return sync;
  }

  /* How much of the largest, beside its number (partials/bar_of.html). */
  const barOf = (share) => safeHtml`<svg class="bar-of" viewBox="0 0 100 10" preserveAspectRatio="none" aria-hidden="true" focusable="false"><rect width="${Math.round(share * 100)}" height="10"></rect></svg>`;

  /* Put words on the clipboard, and say that they are there. */
  async function copyOut(words, done) {
    let copied = true;
    try {
      await navigator.clipboard.writeText(words);
    } catch {
      /* A page without https has no clipboard, but the browser copies what is selected. */
      const held = document.activeElement, field = document.createElement('textarea');
      field.className = 'visually-hidden';
      field.value = words;
      document.body.append(field);
      field.select();
      copied = document.execCommand('copy');
      field.remove();
      held?.focus();
    }
    toast(copied ? done : T.copyFailed, copied);
  }

  /* The first of these fields that says too little, or what nobody can read, and what to say of it. */
  function amiss(fields) {
    for (const field of fields) {
      const name = field.closest('.fb-search')?.querySelector('.fb-lbl')?.textContent || field.getAttribute('aria-label');
      if (field.required && !said(field.id)) return [field, T.typeFirst(name)];
      if (field.dataset.years !== undefined && joinYears(said(field.id)) === null) return [field, T.hpJoinYearsInvalid];
    }
    return null;
  }

  /* A report: its form asks, its answer is drawn under the bar, and what went wrong is said there.
     The same question asked twice is one question, and the newest is the one whose answer shows.
     `wrong` may keep it from asking for a reason of its own: [the field, what to say]. */
  function wireReport(id, { path, fields, key, draw, failed, wrong }) {
    const panel = q(id), form = panel.querySelector('form'), say = noteOf(panel);
    const [before, after] = ['.db-before', '.db-after'].map((one) => panel.querySelector(one));
    const busy = [form.querySelector('[type="submit"]'), before, after];
    let waiting = '';
    form.addEventListener('change', () => carry(fields));
    /* The fields as they began, and no answer. */
    form.addEventListener('reset', () => {
      waiting = '';
      busy.forEach((one) => one.removeAttribute('aria-busy'));
      say('');
      before.hidden = false;
      after.hidden = true;
    });
    form.addEventListener('submit', async (e) => {
      e.preventDefault();
      const [field, words] = amiss(form.querySelectorAll('input[id]')) || wrong?.() || [];
      if (field) { say(words, field); return; }
      const settings = form.querySelector('details');
      if (settings?.open) {
        if (settings.contains(document.activeElement)) settings.querySelector('summary').focus();
        settings.open = false;
      }
      const asked = question(fields);
      if (asked === waiting) return;
      waiting = asked;
      busy.forEach((one) => one.setAttribute('aria-busy', 'true'));
      let res, data;
      try {
        ({ res, data } = await fetchJsonWithRetry(`${path}?${asked}`));
      } catch {
        data = { error: T.networkErrorReport };
      }
      if (asked !== waiting) return;
      waiting = '';
      busy.forEach((one) => one.removeAttribute('aria-busy'));
      const answered = res?.ok && Array.isArray(data?.[key]);
      before.hidden = true;
      after.hidden = !answered;
      say(answered ? '' : preciseError(res, data, failed));
      if (answered) draw(data, asked);
    });
  }

  /* The rows of a long list, a hundred on a page. All of them stay in the table, so that a sort and
     a copy take them all; a sort begins at the first page again. */
  function pagesOf(tableId) {
    const table = q(tableId), wrap = table.closest('.table-wrap');
    const foot = wrap.parentElement.querySelector('.list-foot');
    const [all, back, next] = ['all', '-1', '1'].map((one) => foot.querySelector(`[data-page="${one}"]`));
    let at = 0;
    const show = () => {
      const rows = [...table.tBodies[0].rows], whole = all.getAttribute('aria-pressed') === 'true';
      const last = Math.max(0, Math.ceil(rows.length / 100) - 1), held = document.activeElement;
      at = Math.min(Math.max(at, 0), last);
      rows.forEach((row, i) => { row.hidden = !whole && Math.floor(i / 100) !== at; });
      foot.hidden = !last;
      foot.querySelector('.pg-nav').hidden = whole;
      foot.querySelector('.pg-info').textContent = T.pageOf(at + 1, last + 1);
      back.disabled = at === 0;
      next.disabled = at === last;
      if (held === next && next.disabled) back.focus();
      if (held === back && back.disabled) next.focus();
    };
    const turn = (to) => {
      at = to;
      show();
      wrap.scrollTop = 0;
      if (wrap.getBoundingClientRect().top < 0) wrap.scrollIntoView();
    };
    foot.addEventListener('click', (e) => {
      const one = e.target.closest('[data-page]');
      if (!one) return;
      if (one === all) all.setAttribute('aria-pressed', String(all.getAttribute('aria-pressed') !== 'true'));
      turn(one === all ? 0 : at + Number(one.dataset.page));
    });
    ['click', 'keydown'].forEach((type) => table.tHead.addEventListener(type, () => { at = 0; show(); }));
    return () => { clearTableSort(table); all.setAttribute('aria-pressed', 'false'); turn(0); };
  }

  // ── What a cohort should take next ────────────────────────────
  const batchFields = { year: 'batchYear', semester: 'batchSemester', program: 'batchProgram', section: 'batchSection', mode: 'batchMode' };
  const codesOf = (codes) => safeHtml`<span class="db-codes">${codes.map((code) => safeHtml`<bdi dir="ltr">${code}</bdi> `)}</span>`;
  filesOf('batch', batchFields, { batchCsv: '/export/aggregate.csv', batchXlsx: '/export/aggregate.xlsx' });
  wireReport('batch', {
    path: '/report/summary/', fields: batchFields, key: 'top_recommended_courses', failed: T.batchLoadFailed,
    draw({ student_count: students, top_recommended_courses: courses }) {
      q('batchCount').textContent = T.hpCount(students);
      q('batchOf').textContent = courses.length ? T.baOf(courses.length) : '';
      q('batchTable').closest('.table-wrap').hidden = !courses.length;
      q('batchNone').hidden = courses.length > 0;
      q('batchNone').querySelector('.empty-title').textContent = students ? T.cmNoCourse : T.cmNobody;
      q('batchTable').classList.toggle('is-one', !courses[0]?.show_programs);
      q('batchTable').tBodies[0].innerHTML = safeHtml`${courses.map((one, at) => safeHtml`<tr role="row">
        <td role="cell" class="num ba-rank">${at + 1}</td>
        <td role="cell" class="ba-code is-main"><bdi dir="ltr">${one.course_code}</bdi></td>
        <td role="cell" class="ba-name is-main"><bdi>${one.name}</bdi></td>
        <td role="cell" class="ba-programs">${codesOf(one.programs)}</td>
        <td role="cell" class="num ba-n" data-label="${T.baStudents}">${barOf(one.count / courses[0].count)}<b>${one.count}</b></td></tr>`)}`;
      clearTableSort(q('batchTable'));
    },
  });

  // ── Why a course is recommended ───────────────────────────────
  const dbgFields = { year: 'dbgYear', semester: 'dbgSemester', section: 'dbgSection', program: 'dbgProgram', join_years: 'dbgJoin', limit: 'dbgLimit', mode: 'dbgMode' };
  const dbgPages = pagesOf('dbgTable'), dbgStates = { PASSED: 'pill-g', STUDYING: 'pill-b', MISSING: 'pill-r' };
  const dbgRoom = window.matchMedia('(min-width: 1025px)');
  let dbgFound = [];
  filesOf('debug', dbgFields, { dbgCsv: '/export/recommendation-debug.csv', dbgXlsx: '/export/recommendation-debug.xlsx' });

  /* One student: what each recommended course needs, and whether they have it; then what they passed
     and what they study. It stands beside the list, or over it in a window that is its own. */
  function dbgChoose(at) {
    const one = dbgFound[at];
    q('dbgTable').querySelectorAll('[data-student]').forEach((button) => {
      const on = Number(button.dataset.student) === at;
      button.setAttribute('aria-pressed', String(on));
      button.closest('tr').classList.toggle('selected', on);
    });
    /* A number of hours is no course: the report has no state for it. */
    const need = ({ prerequisite, status }) => {
      const { hours, name } = sdNeed(prerequisite);
      return hours ? safeHtml`<li>${name}</li>` : safeHtml`<li><bdi dir="ltr">${name}</bdi><span class="pill-status ${dbgStates[status]}">${T.traceStatus(status)}</span></li>`;
    };
    const part = (name, codes, body) => safeHtml`<section class="side-sec"><h3 class="side-h">${name} <span class="n">${codes.length}</span></h3>${codes.length ? body : safeHtml`<p class="db-quiet">${T.none}</p>`}</section>`;
    q('dbgTrace').innerHTML = safeHtml`<section class="side-sec">
        <h2 id="dbgWho" class="db-code"><bdi>${one.name}</bdi></h2>
        <dl class="db-facts"><div><dt>${T.daId}</dt><dd>${one.student_id}</dd></div><div><dt>${T.daProgram}</dt><dd>${one.program}</dd></div>
          <div><dt>${T.daTerm}</dt><dd>${one.real_term}</dd></div><div><dt>${T.daNext}</dt><dd>${one.next_term}</dd></div></dl>
        <button type="button" class="btn btn-sm btn-export da-copy" data-copy="${at}">${uiIcon('copy', 14)}${T.copySummary}</button></section>
      ${part(T.daRecommended, one.recommended_courses, safeHtml`<ul class="da-why">${one.recommendation_details.map((course) => safeHtml`<li><bdi dir="ltr" class="row-code">${course.course_code}</bdi>${course.prerequisite_status.length
        ? safeHtml`<ul>${course.prerequisite_status.map(need)}</ul>` : safeHtml`<span class="db-quiet">${T.pqNeedsNone}</span>`}</li>`)}</ul>`)}
      ${part(T.sdStates.studying, one.studying, codesOf(one.studying))}${part(T.sdStates.passed, one.passed, codesOf(one.passed))}`;
  }
  const dbgPlace = () => {
    (dbgRoom.matches ? q('dbgSide') : q('dbgDialog').querySelector('.da-window')).append(q('dbgTrace'));
    if (dbgRoom.matches && dbgFound.length && !q('dbgTrace').hasChildNodes()) dbgChoose(0);
  };
  dbgRoom.addEventListener('change', () => { UXControls.dialog.close(q('dbgDialog')); dbgPlace(); });
  dbgPlace();

  wireReport('debug', {
    path: '/report/recommendation-debug/', fields: dbgFields, key: 'items', failed: T.failedLoadDebug,
    draw({ items, total_students: all }) {
      const some = items.filter((one) => one.recommended_courses.length).length;
      const codes = (name, list) => (list.length ? safeHtml`<td role="cell" data-label="${name}">${codesOf(list)}</td>` : safeHtml`<td role="cell" class="is-none"><span class="db-no">–</span></td>`);
      dbgFound = items;
      q('dbgCount').textContent = T.cmCount(items.length, all);
      q('dbgOf').textContent = items.length ? T.daSome(some, items.length - some) : '';
      q('debug').querySelectorAll('.dbg-some').forEach((one) => { one.hidden = !items.length; });
      q('dbgNone').hidden = items.length > 0;
      q('dbgNone').querySelector('.empty-title').textContent = T.cmNobody;
      q('dbgTable').tBodies[0].innerHTML = safeHtml`${items.map((one, at) => safeHtml`<tr role="row" class="db-go">
        <td role="cell" class="da-id">${one.student_id}</td>
        <td role="cell" class="da-name is-main"><button type="button" data-student="${at}" aria-pressed="false"><bdi>${one.name}</bdi></button></td>
        <td role="cell" class="da-program">${one.program}</td>
        <td role="cell" class="da-term">${one.real_term}${uiIcon('arrow-forward', 12)}${one.next_term}</td>
        ${codes(T.sdStates.studying, one.studying)}${codes(T.daRecommended, one.recommended_courses)}</tr>`)}`;
      dbgPages();
      q('dbgTrace').replaceChildren();
      dbgPlace();
    },
  });
  q('dbgTable').addEventListener('click', (e) => {
    const one = e.target.closest('[data-student]');
    if (!one) return;
    dbgChoose(Number(one.dataset.student));
    q('dbgSide').scrollTop = 0;
    if (!dbgRoom.matches) UXControls.dialog.open(q('dbgDialog'), { initialFocus: () => q('dbgTrace').parentElement, returnFocus: () => one });
  });
  q('dbgTrace').addEventListener('click', (e) => {
    const copy = e.target.closest('[data-copy]');
    if (!copy) return;
    const one = dbgFound[copy.dataset.copy];
    copyOut(T.debugSummary(one.student_id, one.program, one.real_term, one.next_term, one.recommended_courses.join(', ') || '-'), T.debugCopied);
  });

  // ── Which courses share students ──────────────────────────────
  const cmFields = { year: 'cmYear', semester: 'cmSemester', section: 'cmSection', program: 'cmProgram', join_years: 'cmJoin', limit: 'cmLimit' };
  const cmFile = '/export/conflict-matrix.xlsx';
  filesOf('conflictmatrix', cmFields, { cmXlsx: cmFile });
  const cmTwo = ([one, other]) => safeHtml`<bdi dir="ltr">${one}</bdi>${uiIcon('swap', 14)}<bdi dir="ltr">${other}</bdi>`;
  let cmPairs = [], cmStudents = [];

  /* The students of two courses, beside the matrix: the first five, or all of them. */
  function cmChoose(at, whole = false) {
    const pair = cmPairs[at], [one, other, count] = pair;
    const both = cmStudents.filter((who) => who.recommended_courses.includes(one) && who.recommended_courses.includes(other));
    const shown = whole ? both : both.slice(0, 5);
    document.querySelectorAll('#conflictmatrix [data-pair]').forEach((cell) => cell.setAttribute('aria-pressed', String(Number(cell.dataset.pair) === at)));
    q('cmPair').innerHTML = safeHtml`<h2 class="side-h cx-two">${cmTwo(pair)}<span class="n">${T.hpCount(count)}</span></h2>
      <ul class="cx-pairs">${shown.map((who) => safeHtml`<li><div><bdi>${who.name}</bdi></div><span>${who.student_id}</span></li>`)}</ul>
      ${shown.length < both.length ? safeHtml`<button type="button" class="btn btn-link btn-sm cx-more" data-pair-all="${at}">${T.cmMore(both.length - shown.length)}</button>` : ''}`;
  }

  /* The pairs that share the most, and all of them where the matrix has no room. */
  function cmList(whole) {
    const shown = cmPairs.map((pair, at) => [pair, at]).sort(([a], [b]) => b[2] - a[2]).slice(0, whole ? cmPairs.length : 9);
    q('cmMost').innerHTML = safeHtml`${shown.map(([pair, at]) => safeHtml`<li><button type="button" data-pair="${at}"><span class="cx-two">${cmTwo(pair)}</span><b>${pair[2]}</b></button></li>`)}`;
    q('cmAll').hidden = shown.length === cmPairs.length;
    q('cmAll').textContent = T.cmAll(cmPairs.length);
    return shown[0]?.[1];
  }

  wireReport('conflictmatrix', {
    path: '/report/conflict-matrix/', fields: cmFields, key: 'courses', failed: T.conflictMatrixFailed,
    draw({ courses, matrix, students, student_count: looked, total_students: all }) {
      /* Those that share the most come first, so that the dark cells stand together. */
      const shares = matrix.map((row, i) => row.reduce((sum, n, j) => sum + (i === j ? 0 : n), 0));
      const order = courses.map((_, i) => i).sort((a, b) => shares[b] - shares[a]);
      cmPairs = [];
      cmStudents = students;
      const rows = order.map((i, at) => safeHtml`<tr role="row"><th role="rowheader" scope="row"><bdi dir="ltr">${courses[i]}</bdi></th>${order.slice(0, at + 1).map((j) => {
        const n = matrix[i][j];
        if (i === j) return safeHtml`<td role="gridcell" class="cx-own" title="${T.cmOwn(courses[i], n)}">${n}</td>`;
        if (!n) return safeHtml`<td role="gridcell"></td>`;
        cmPairs.push([courses[i], courses[j], n]);
        const step = [1, 6, 11, 21, 31, 46].filter((from) => n >= from).length;
        return safeHtml`<td role="gridcell"><button type="button" tabindex="-1" data-step="${step}" data-pair="${cmPairs.length - 1}" aria-label="${T.cmBoth(courses[i], courses[j], n)}">${n}</button></td>`;
      })}</tr>`);
      q('cmGrid').style.setProperty('--n', order.length);
      q('cmGrid').innerHTML = safeHtml`<tbody role="rowgroup">${rows}<tr role="row" class="cx-foot" aria-hidden="true"><td></td>${order.map((i) => safeHtml`<th><bdi dir="ltr">${courses[i]}</bdi></th>`)}</tr></tbody>`;
      q('cmCount').textContent = T.cmCount(looked, all);
      q('cmOf').textContent = courses.length ? T.cmOf(courses.length, cmPairs.length) : '';
      q('conflictmatrix').querySelectorAll('.cx-some').forEach((one) => { one.hidden = !courses.length; });
      q('cmSide').hidden = !cmPairs.length;
      q('cmNone').hidden = courses.length > 0;
      q('cmNone').querySelector('.empty-title').textContent = all ? T.cmNoCourse : T.cmNobody;
      if (!cmPairs.length) return;
      cmChoose(cmList(false));
      q('cmGrid').querySelector('button').tabIndex = 0;
    },
  });
  q('cmAll').onclick = () => { const at = q('cmMost').children.length; cmList(true); q('cmMost').children[at].firstElementChild.focus(); };
  q('conflictmatrix').addEventListener('click', (e) => {
    const cell = e.target.closest('[data-pair]'), more = e.target.closest('[data-pair-all]');
    if (!cell && !more) return;
    cmChoose(Number((cell || more).dataset[cell ? 'pair' : 'pairAll']), Boolean(more));
    if (more) q('cmPair').focus(); else q('cmPair').scrollIntoView({ block: 'nearest' });
  });

  /* In the matrix the arrows go from pair to pair, and one of them is where Tab comes in. */
  const cmGrid = q('cmGrid'), cmTip = document.createElement('div');
  cmGrid.addEventListener('keydown', (e) => {
    const on = IS_AR ? -1 : 1;
    const way = { ArrowUp: [-1, 0], ArrowDown: [1, 0], ArrowRight: [0, on], ArrowLeft: [0, -on] }[e.key];
    if (!way) return;
    e.preventDefault();
    let row = e.target.closest('tr').rowIndex, col = e.target.closest('td').cellIndex, next;
    do { row += way[0]; col += way[1]; next = cmGrid.rows[row]?.cells[col]; } while (next && !next.querySelector('button'));
    if (!next) return;
    e.target.tabIndex = -1;
    next.firstElementChild.tabIndex = 0;
    next.firstElementChild.focus();
  });
  /* Which two a cell is about, beside it while it is pointed at. */
  cmTip.className = 'ux-info-words';
  cmTip.hidden = true;
  cmTip.setAttribute('aria-hidden', 'true');
  q('conflictmatrix').append(cmTip);
  ['pointerover', 'focusin', 'pointerout', 'focusout'].forEach((type) => cmGrid.addEventListener(type, (e) => {
    const cell = e.target.closest('button'), leaves = type.endsWith('out');
    cmTip.hidden = leaves || !cell;
    if (cmTip.hidden) return;
    const [one, other, n] = cmPairs[cell.dataset.pair], at = cell.getBoundingClientRect();
    cmTip.innerHTML = safeHtml`<b><bdi dir="ltr">${one}</bdi></b> ${T.and} <b><bdi dir="ltr">${other}</bdi></b><br>${T.cmTip(n)}`;
    const { width, height } = cmTip.getBoundingClientRect();
    cmTip.style.left = `${IS_AR ? Math.max(8, at.left - width - 8) : Math.min(at.right + 8, innerWidth - width - 8)}px`;
    cmTip.style.top = `${Math.min(at.top, innerHeight - height - 8)}px`;
  }));

  // ── Who may take a course ─────────────────────────────────────
  const elPages = pagesOf('elTable');
  const elRows = (courses) => safeHtml`${courses.map((one) => safeHtml`<li><span class="row-in db-two"><bdi dir="ltr" class="row-code">${one.course_code}</bdi><span class="row-end">${one.term ? T.termHeading(one.term) : ''}</span><span class="row-name"><bdi>${one.name}</bdi></span></span></li>`)}`;

  /* The course itself. Where one plan has it: what it needs there and what it opens; else each plan
     that has it, and a press asks about that one alone. */
  function elSide(data) {
    const plans = data.per_program, only = plans.length === 1 ? plans[0] : null;
    const names = new Set(plans.map((one) => one.course.name));
    const needs = only?.course.needs || [], hours = only?.course.needs_hours, opens = only?.course.opens || [];
    q('elSide').innerHTML = safeHtml`
      <section class="side-sec"><h2 class="db-code"><bdi dir="ltr">${data.course_code}</bdi></h2>
        ${names.size === 1 ? safeHtml`<p class="db-name"><bdi>${plans[0].course.name}</bdi></p>` : ''}
        ${only ? safeHtml`<dl class="db-facts"><div><dt>${T.sdHours}</dt><dd>${only.course.hours ?? '–'}</dd></div><div><dt>${T.sdPlanTerm}</dt><dd>${only.course.term || '–'}</dd></div></dl>` : ''}</section>
      ${only ? safeHtml`<section class="side-sec"><h2 class="side-h">${T.sdNeedsTitle}</h2>${needs.length || hours
        ? safeHtml`<ul class="rows">${elRows(needs)}${hours ? safeHtml`<li><span class="row-in"><span class="row-name">${T.sdEarnedHours(hours)}</span></span></li>` : ''}</ul>`
        : safeHtml`<p class="db-quiet">${T.sdNeedsNothing}</p>`}</section>
      <section class="side-sec"><h2 class="side-h">${T.sdOpensTitle}${opens.length ? safeHtml` <span class="n">${opens.length}</span>` : ''}</h2>${opens.length
        ? safeHtml`<ul class="rows">${elRows(opens)}</ul>`
        : safeHtml`<p class="db-quiet">${T.noDownstream}</p>`}</section>`
        : safeHtml`<section class="side-sec"><h2 class="side-h">${T.elPrograms} <span class="n">${plans.length}</span></h2><ul class="rows">${plans.map((one) => safeHtml`<li><button type="button" class="row-in db-two" data-program="${one.program}"><bdi dir="ltr" class="row-code">${one.program}</bdi><span class="row-end">${T.elOfPlan(one.eligible_count, one.students)}</span><span class="row-name">${names.size > 1 ? safeHtml`<bdi>${one.course.name}</bdi>${T.listSep}` : ''}${one.course.term ? T.termHeading(one.course.term) : ''}</span></button></li>`)}</ul></section>`}`;
  }

  function elDraw(data, asked) {
    const people = data.eligible;
    q('elCount').textContent = T.elCount(people.length);
    q('elOf').textContent = T.elOf(data.total_students);
    q('elCsv').href = `${elFile}?${asked}`;
    q('eligibility').querySelectorAll('.el-some').forEach((one) => { one.hidden = !people.length; });
    q('elNone').hidden = people.length > 0;
    q('elNone').querySelector('.empty-title').textContent = data.per_program.length ? T.elNobody : T.elNotInPlan(data.course_code, data.filters?.program);
    q('elTable').tBodies[0].innerHTML = safeHtml`${people.map((one) => safeHtml`<tr role="row">
      <td role="cell" class="el-id">${one.student_id}</td>
      <td role="cell" class="el-name is-main"><bdi>${one.name}</bdi></td>
      <td role="cell" class="el-program">${one.program}</td>
      <td role="cell" class="num el-gpa" data-label="${T.elGpa}">${one.gpa ?? '–'}</td>
      <td role="cell" class="num el-earned" data-label="${T.sdHours}">${one.earned}</td>
      <td role="cell" class="num el-joined" data-label="${T.elJoined}">14${String(one.student_id).slice(0, 2)}</td></tr>`)}`;
    elPages();
    q('elSide').hidden = !data.per_program.length;
    if (data.per_program.length) elSide(data);
  }

  const elFields = { course_code: 'elCourse', section: 'elSection', program: 'elProgram', join_years: 'elJoin', mode: 'elMode' };
  const elFile = '/export/course-eligibility.csv';
  wireReport('eligibility', { path: '/report/course-eligibility/', fields: elFields, key: 'per_program', draw: elDraw, failed: T.failedLoadEligibility });
  q('elSide').addEventListener('click', (e) => {
    const one = e.target.closest('[data-program]');
    if (!one) return;
    q('elProgram').value = one.dataset.program;
    q('elRun').click();
  });
  /* Every number, in the order of the table; Group Availability reads one on each line. */
  q('elCopyIds').addEventListener('click', async () => {
    const ids = [...q('elTable').tBodies[0].querySelectorAll('.el-id')].map((one) => one.textContent);
    await copyOut(ids.join('\n'), T.idsCopied(ids.length));
  });

  // ── Advisors ──────────────────────────────────────────────────
  (() => {
    if (!q('advisoradmin')) return;
    const tell = (note, words, tone = '') => {
      note.textContent = words;
      note.dataset.tone = tone;
      note.hidden = !words;
    };

    /* One advisor, by hand. */
    const fields = ['advId', 'advName', 'advEmail', 'advDept'];
    const names = window.NameQuestion.forInput(q('advName'), q('advNameQuestion'));
    const wrong = (id, words) => {
      if (words) q(id).setAttribute('aria-invalid', 'true'); else q(id).removeAttribute('aria-invalid');
      q(`${id}Err`).textContent = words;
      q(`${id}Err`).hidden = !words;
    };
    /* Which field the server speaks of when it refuses one. */
    const spokenOf = (words) => [['advEmail', /email/i], ['advId', /advisor[ _]id/i], ['advDept', /department/i], ['advName', /full[ _]name/i]]
      .find(([, name]) => name.test(words))?.[0];
    fields.forEach((id) => q(id).addEventListener('input', () => { wrong(id, ''); tell(q('advSaid'), ''); }));

    q('aaForm').addEventListener('submit', async (e) => {
      e.preventDefault();
      const button = q('advSave'), note = q('advSaid');
      if (button.getAttribute('aria-busy')) return;
      const [advisor_id, full_name, email, department] = fields.map((id) => q(id).value.trim());
      const missing = { advId: !advisor_id, advName: !full_name, advEmail: !email, advDept: !department };
      fields.forEach((id) => wrong(id, missing[id] ? T.aaMissing[id] : ''));
      if (email && !/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(email)) wrong('advEmail', T.aaEmail);
      tell(note, '');
      const first = fields.find((id) => q(id).hasAttribute('aria-invalid'));
      if (first) { q(first).focus(); return; }
      button.setAttribute('aria-busy', 'true');
      try {
        const res = await fetch('/ops/advisors/upsert/', {
          method: 'POST',
          headers: csrfHeaders({ 'Content-Type': 'application/json' }),
          body: JSON.stringify({ advisor_id, full_name, email, department, person: names.answer() }),
        });
        const data = await res.json();
        const field = res.ok || data.question ? null : spokenOf(data.error);
        if (res.ok) {
          names.clear();
          tell(note, T.advisorSaved(advisor_id, full_name), 'done');
        } else if (data.question) {
          tell(note, data.error, 'warning');
          names.ask(data.question);
        } else if (field) {
          wrong(field, T.aaRefused[field]);
          q(field).focus();
        } else tell(note, preciseError(res, data, T.failedSaveAdvisor), 'critical');
      } catch (err) {
        tell(note, preciseError(null, null, T.networkRequestFailed, err), 'critical');
      }
      button.removeAttribute('aria-busy');
    });

    /* Many, from the names on the students: a preview, then the confirmation. The preview writes
       nothing. The confirmation sends its fingerprint back, so that the server refuses to do what was
       not shown, and the shared first password typed twice; both fields are emptied as soon as the
       request is built. */
    const preview = q('advSeedBtn'), sure = q('advSeedConfirmBtn'), cancel = q('advSeedCancelBtn'), note = q('advMeta');
    const password = q('advSeedPassword'), again = q('advSeedPasswordAgain');
    let fingerprint = null, accounts = 0, questions = [];

    const forgetPasswords = () => { password.value = again.value = ''; };
    function show(output) {
      /* A table made for a terminal: its ruler says nothing here. */
      const lines = output.replace(/^\n+|\s+$/g, '').split('\n').filter((line) => !/^-+$/.test(line));
      q('advSeedOutput').innerHTML = safeHtml`${lines.map((line) => safeHtml`<div>${line || '\u00a0'}</div>`)}`;
      q('advSeedOutput').hidden = !output;
      q('aaBefore').hidden = Boolean(output);
    }
    function reset() {
      fingerprint = null;
      accounts = 0;
      forgetPasswords();
      q('advSeedConfirm').hidden = true;
    }
    /* An answer makes one more account, unless it names somebody who already has one. */
    const needsPassword = (answers) => accounts > 0 || questions.some((one) => {
      const answer = answers[one.key];
      return Boolean(answer) && !one.people.find((person) => String(person.id) === answer)?.signs_in;
    });

    preview.addEventListener('click', async () => {
      if (preview.getAttribute('aria-busy')) return;
      reset();
      show('');
      tell(note, '');
      preview.setAttribute('aria-busy', 'true');
      try {
        const res = await fetch('/ops/advisors/seed/preview/', { method: 'POST', headers: csrfHeaders() });
        const data = await res.json();
        if (!res.ok) tell(note, preciseError(res, data, T.seedPreviewFailed), 'critical');
        else {
          show(data.output || '');
          if (!data.fingerprint) tell(note, T.seedNothingToDo);
          else {
            fingerprint = data.fingerprint;
            accounts = Number(data.new_accounts) || 0;
            questions = Array.isArray(data.questions) ? data.questions : [];
            q('advSeedSummary').textContent = accounts ? T.seedSummaryAccounts(accounts) : T.seedSummaryNoAccounts;
            q('advSeedPasswordRow').hidden = !accounts && !questions.length;
            window.NameQuestion.show(q('advSeedQuestions'), questions, { later: true });
            q('advSeedQuestionsBox').hidden = !questions.length;
            q('advSeedConfirm').hidden = false;
            tell(note, T.seedPreviewReady, 'info');
            (q('advSeedQuestions').querySelector('select') || (accounts ? password : sure)).focus();
          }
        }
      } catch (err) {
        tell(note, preciseError(null, null, T.networkRequestFailed, err), 'critical');
      }
      preview.removeAttribute('aria-busy');
    });

    sure.addEventListener('click', async () => {
      if (!fingerprint) return;
      const answers = window.NameQuestion.answers(q('advSeedQuestions'));
      const refuse = (words) => { tell(note, words, 'critical'); forgetPasswords(); password.focus(); };
      if (needsPassword(answers) && !password.value) { refuse(T.seedTypePassword); return; }
      if (password.value !== again.value) { refuse(T.seedPasswordsDiffer); return; }
      const body = JSON.stringify({ fingerprint, password: password.value, password_again: again.value, answers });
      forgetPasswords();
      const buttons = [preview, sure, cancel];
      buttons.forEach((one) => { one.disabled = true; });
      sure.setAttribute('aria-busy', 'true');
      tell(note, T.seedSeeding, 'info');
      try {
        const res = await fetch('/ops/advisors/seed/', { method: 'POST', headers: csrfHeaders({ 'Content-Type': 'application/json' }), body });
        const data = await res.json();
        if (res.ok) {
          reset();
          show(data.output || T.done);
          tell(note, T.seedSucceeded, 'done');
        } else if (res.status === 409) {
          reset();
          show(''); // what was shown is not true any more
          tell(note, T.seedStale, 'critical');
        } else tell(note, preciseError(res, data, T.seedFailedMeta), 'critical');
      } catch (err) {
        tell(note, preciseError(null, null, T.networkRequestFailed, err), 'critical');
      }
      buttons.forEach((one) => { one.disabled = false; });
      sure.removeAttribute('aria-busy');
      /* Refused: ready to type it again. Done, or to be looked at again: back to the preview. */
      (!fingerprint ? preview : accounts ? password : sure).focus();
    });
    again.addEventListener('keydown', (e) => { if (e.key === 'Enter') sure.click(); });
    cancel.addEventListener('click', () => {
      reset();
      show('');
      tell(note, T.seedCancelled);
      preview.focus();
    });
  })();

  // ── Missing high priority ─────────────────────────────────────
  const hpFields = {
    year: 'hpYear', semester: 'hpSemester', section: 'hpSection', program: 'hpProgram', join_years: 'hpJoin',
    discount: 'hpDiscount', min_score: 'hpMinScore', top_k: 'hpTopK', studying_counts_as_passed: 'hpStudying',
    missing_other: 'hpOther',
  };
  const hpPages = pagesOf('hpTable');

  /* The field that is wrong and what to say of it: the report is for the two main terms, and about
     graduation only for the term that is running or being planned. */
  function hpWrong({ year, semester }) {
    const terms = q('hpOther').dataset.terms.split(' '), asked = `${said(year)}/${said(semester)}`;
    if (said(semester) === '3') return [q(semester), T.hpMainTerms];
    return said('hpOther') === 'sooner' && !terms.includes(asked) ? [q(semester), T.hpTermsOnly(terms)] : null;
  }

  const hpFile = '/export/missing-high-priority.xlsx';
  filesOf('highpriority', hpFields, { hpXlsx: hpFile }, () => hpWrong(hpFields));
  /* The button of the settings says how many of them are not as they begin. For an empty box the
     server takes its default. */
  q('highpriority').addEventListener('input', () => {
    const changed = [...q('hpSettings').querySelectorAll('input, select')].filter((one) => (one.options
      ? !one.options[one.selectedIndex].defaultSelected
      : one.value.trim() && Number(one.value) !== Number(one.defaultValue))).length;
    q('hpChanged').textContent = changed;
    q('hpChanged').hidden = !changed;
  });

  /* A course that is missing and its score; an elective of the plan by the courses mapped to it, with
     its place in the plan. Then by how much it brings graduation forward, where that was asked. */
  const hpNames = (codes) => codes.map((code, i) => safeHtml`${i ? safeHtml`/<wbr>` : ''}${code}`);
  function hpCell(courses, label, sooner) {
    if (!courses.length) return safeHtml`<td role="cell" class="is-none"><span class="db-no">–</span></td>`;
    const rows = courses.map((one) => {
      const more = [one.electives && T.hpElective(one.course_code), sooner && T.hpSooner(one.terms_sooner), one.needs_swap && T.hpNeedsSwap].filter(Boolean);
      return safeHtml`<li><bdi dir="ltr">${hpNames(one.electives || [one.course_code])}</bdi> <span>${Number(one.score).toFixed(2)}</span>${more.map((words) => safeHtml` <small>${words}</small>`)}</li>`;
    });
    return safeHtml`<td role="cell" class="hp-missing" data-label="${label}"><ul class="hp-list" data-lines="${sooner ? 'each' : 'few'}">${rows}</ul></td>`;
  }

  /* The courses missed most. Where students may choose, the place in the plan is one course. */
  function hpMost(items) {
    const found = new Map();
    items.forEach((item) => [...item.missing_this_parity, ...item.missing_other].forEach((one) => {
      const key = one.electives ? `${item.program} ${one.course_code}` : one.course_code;
      const course = found.get(key) || { names: new Set(), students: 0, place: one.electives && one.course_code };
      (one.electives || [one.course_code]).forEach((code) => course.names.add(code));
      course.students += 1;
      found.set(key, course);
    }));
    const most = [...found.values()].sort((a, b) => b.students - a.students).slice(0, 15);
    q('hpMost').innerHTML = safeHtml`${most.map((one) => safeHtml`<li><span><bdi dir="ltr">${hpNames([...one.names])}</bdi>${one.place ? safeHtml` <small>${T.hpElective(one.place)}</small>` : ''}</span>${barOf(one.students / most[0].students)}<b>${one.students}</b></li>`)}`;
  }

  wireReport('highpriority', {
    path: '/report/missing-high-priority/', fields: hpFields, key: 'items', failed: T.failedLoadReport,
    wrong: () => hpWrong(hpFields),
    draw(data) {
      const sooner = data.params.missing_other === 'sooner';
      const items = [...data.items].sort((a, b) => b.missing_total - a.missing_total || a.student_id - b.student_id);
      q('hpCount').textContent = T.hpCount(items.length);
      q('highpriority').querySelectorAll('.hp-some').forEach((one) => { one.hidden = !items.length; });
      q('hpNone').hidden = items.length > 0;
      q('hpTable').tBodies[0].innerHTML = safeHtml`${items.map((one) => safeHtml`<tr role="row">
        <td role="cell" class="hp-name is-main"><bdi>${one.name}</bdi></td>
        <td role="cell" class="hp-id">${one.student_id}</td>
        <td role="cell" class="hp-program">${one.program}</td>
        <td role="cell" class="num hp-gpa${one.gpa !== null && Number(one.gpa) < 2 ? ' is-low' : ''}" data-label="${T.elGpa}">${one.gpa ?? '–'}</td>
        ${hpCell(one.missing_this_parity, T.hpThis, false)}${hpCell(one.missing_other, T.hpOther, sooner)}
        <td role="cell" class="num hp-total" data-label="${T.hpTotal}">${one.missing_total}</td></tr>`)}`;
      hpPages();
      if (items.length) hpMost(items);
      document.querySelectorAll('.sb-badge-hp').forEach((one) => { one.textContent = items.length || ''; });
    },
  });

  // ── The files of the reports ──────────────────────────────────
  /* Whose and for which term is asked here, for all of them at once; the rest is as it is set in the
     report itself. */
  const exBar = { year: 'exYear', semester: 'exSemester', program: 'exProgram', section: 'exSection' };
  const exFiles = {
    exAggregateCsv: { path: () => `/export/aggregate.${said('exAggregateAs')}`, fields: { ...batchFields, ...exBar } },
    exDebugCsv: { path: () => `/export/recommendation-debug.${said('exDebugAs')}`, fields: { ...dbgFields, ...exBar } },
    exHighPriorityXlsx: { path: () => hpFile, fields: { ...hpFields, ...exBar }, wrong: () => hpWrong(exBar) },
    exConflictXlsx: { path: () => cmFile, fields: { ...cmFields, ...exBar } },
    exEligibilityCsv: { path: () => elFile, fields: { ...elFields, course_code: 'exCourse', program: 'exProgram', section: 'exSection' } },
    exStudentCsv: { path: () => '/export/student.csv', fields: { student_id: 'exStudent', year: 'exYear', semester: 'exSemester', mode: 'sdMode' } },
    exPlanCsv: { path: () => '/export/student-plan.csv', fields: { student_id: 'exStudent', eligibility_mode: 'sdMode' } },
  };
  const exSay = noteOf(q('exports'));

  /* One setting of a report in words: the choice, or a box with its name. What is as it began goes
     without saying, but for what opens a course and how many students are looked at. */
  function exSetting(id) {
    const field = q(id), choice = field.querySelector('input:checked'), one = field.options?.[field.selectedIndex];
    const plain = choice ? choice.defaultChecked : one ? one.defaultSelected : field.value.trim() === field.defaultValue;
    if (plain && !/(Mode|Limit)$/.test(id)) return '';
    if (choice) return choice.parentElement.textContent.trim();
    const name = field.labels[0].querySelector('.fb-lbl') || field.labels[0];
    return `${name.firstChild.textContent.trim()}: ${one ? one.text : field.value.trim()}`;
  }
  function exSync() {
    Object.entries(exFiles).forEach(([id, { path, fields }]) => {
      q(id).href = `${path()}?${question(fields)}`;
      const set = Object.values(fields).filter((field) => !q('exports').contains(q(field))).map(exSetting).filter(Boolean);
      q(id).closest('tr').querySelector('.dx-how').innerHTML = safeHtml`${set.map((words) => safeHtml`<span>${words}</span>`)}`;
    });
  }
  /* The students, the term, the course and the student that a report was last asked about are those
     of the files as well. */
  function carry(fields) {
    Object.entries({ ...exBar, course_code: 'exCourse', student_id: 'exStudent' }).forEach(([name, id]) => {
      if (!fields[name]) return;
      const field = q(id), value = said(fields[name]);
      if (field.matches('.ux-seg')) field.querySelector(`[value="${value}"]`).checked = true;
      else field.value = value;
    });
  }
  main.addEventListener('change', exSync);
  main.addEventListener('reset', () => setTimeout(exSync));
  q('exports').addEventListener('input', exSync);
  q('exports').addEventListener('submit', (e) => e.preventDefault());
  q('exports').addEventListener('click', (e) => {
    const copy = e.target.closest('.ex-copy'), link = copy ? q(copy.dataset.linkId) : e.target.closest('.dx-do a');
    if (!link) return;
    exSync();
    const { fields = {}, wrong } = exFiles[link.id] || {};
    const [field, words = ''] = amiss(Object.values(fields).map(q)) || wrong?.() || [];
    exSay(words, q('exports').contains(field) ? field : null);
    if (field) e.preventDefault(); else if (copy) copyOut(link.href, T.linkCopied);
  });
  exSync();

  /* A file takes a moment to be made: its button says so, and takes no second press meanwhile. */
  document.addEventListener('click', (e) => {
    const link = e.target.closest('a[href^="/export/"]');
    if (!link || e.defaultPrevented) return;
    const button = link.closest('.ux-menu-anchor')?.querySelector('.btn') || link;
    button.setAttribute('aria-busy', 'true');
    setTimeout(() => button.removeAttribute('aria-busy'), 3000);
  });

  // ── Reading many students from the portal ─────────────────────
  (() => {
    const scrapePanel = q('scrape');
    if (!scrapePanel) return;
    const start = q('scrapeStart'), stop = q('scrapeStop'), state = q('scrapeState');
    const listFile = 'data/students_list.csv', scTones = { running: 'info', finished: 'ok', stopped: 'warning', failed: 'critical' };
    let known = false, running = false, timer = null, shown = null;
    /* The students of the database, once it has been looked at and all of them can be read. */
    let roster = null;
    let scrapeSourceRequestId = 0;
    let scrapeStatusRequestId = 0;

    const source = () => (q('scrapeSource').value === 'csv' ? 'csv' : 'database');
    /* A run can begin once the last one is known to be over, and it is known whom to read. */
    const mayStart = () => { start.disabled = !known || running || (source() === 'database' && !roster); };
    function say(words, tone = 'critical') {
      const note = q('scrapeMeta');
      note.dataset.tone = tone;
      note.firstElementChild.textContent = words;
      note.hidden = !words;
    }

    async function readSource() {
      const requestId = ++scrapeSourceRequestId, asked = source(), hint = q('scrapeSourceMeta');
      const tell = (words, tone = '') => { hint.textContent = words; hint.dataset.tone = tone; };
      roster = null;
      q('scrapeCsvWrap').hidden = asked !== 'csv';
      q('scrapeCsv').disabled = asked !== 'csv';
      tell(asked === 'csv' ? '' : T.scLooking);
      mayStart();
      if (asked === 'csv') return;
      try {
        const res = await fetch('/ops/scrape/source-summary/');
        const data = await res.json().catch(() => ({}));
        if (requestId !== scrapeSourceRequestId) return;
        if (!res.ok || !data.ok || !data.database) throw new Error(data.error || `HTTP ${res.status}`);
        const { total, valid, excluded, invalid, ready, roster_token: token } = data.database;
        if (ready && typeof token === 'string' && token) {
          roster = { token, words: T.scRoster(Number(valid), Number(excluded)) };
          tell(roster.words);
        } else if (ready) throw new Error('no roster token');
        else tell(!Number(total) ? T.databaseStudentsEmpty : !Number(valid) ? T.databaseStudentsNoneEligible : T.databaseStudentsInvalid(Number(invalid)), 'critical');
      } catch (err) {
        if (requestId !== scrapeSourceRequestId) return;
        console.error('[scrape] whom to read:', err);
        tell(T.databaseSourceUnavailable, 'critical');
      }
      mayStart();
    }

    /* The server writes its own local time: 2026-07-23 09:04:11. */
    const moment = (at) => new Date(String(at).replace(' ', 'T'));
    const dayOf = (at) => moment(at).toLocaleDateString(IS_AR ? 'ar-u-ca-gregory-nu-latn' : 'en-GB', {
      day: 'numeric', month: 'long', ...(moment(at).getFullYear() === new Date().getFullYear() ? {} : { year: 'numeric' }),
    });
    const timeOf = (at) => String(at).slice(11, 16);
    const isToday = (at) => moment(at).toDateString() === new Date().toDateString();
    const termOf = (said) => T.scTerm(...String(said).split('/'));

    /* How far a run has come: the last its counter says in the log,
       2418/3971 [17:32<11:15,  2.30it/s]. */
    const counter = /(\d+)\/(\d+) \[[\d:]+<([\d:]+|\?), *([\d.]+|\?) ?(it\/s|s\/it)\]/;
    function drawRun(data) {
      const log = String(data.log_tail || ''), far = counter.exec(log.split('\n').findLast((line) => counter.test(line)) || '');
      const done = /Done\. (\d+) succeeded, (\d+) not scraped/.exec(log);
      q('scNow').hidden = !data.started_at;
      q('scFar').hidden = q('scBar').hidden = !far;
      const facts = [];
      if (done) facts.push([T.scRead, done[1]], [T.scNotRead, done[2], Number(done[2]) > 0]);
      if (far) {
        const [, n, all, left, speed, unit] = far, share = Math.floor(100 * n / Math.max(all, 1));
        q('scDone').innerHTML = T.scDone(Number(n), Number(all));
        q('scLeft').textContent = running && left !== '?' ? T.scLeft(Math.round(left.split(':').reduce((sum, part) => 60 * sum + Number(part), 0) / 60)) : '';
        q('scBar').setAttribute('aria-valuenow', share);
        q('scBar').style.setProperty('--done', `${share}%`);
        if (running && Number(speed)) facts.push([T.scSpeed, (unit === 'it/s' ? Number(speed) : 1 / speed).toFixed(1)]);
      }
      const said = (at) => (isToday(at) ? timeOf(at) : `${dayOf(at)} ${timeOf(at)}`);
      if (data.started_at) facts.push([T.scStarted, said(data.started_at)]);
      if (!running && data.stopped_at) facts.push([T.scEnded, said(data.stopped_at)]);
      facts.push([T.scProcess, data.pid]);
      q('scFacts').innerHTML = safeHtml`${facts.map(([name, value, bad]) => safeHtml`<div class="${bad ? 'is-bad' : ''}"><dt>${name}</dt><dd>${value}</dd></div>`)}`;

      q('scrapeUpdatedAt').textContent = `${T.lastUpdate}: ${new Date().toLocaleTimeString('en-GB')}`;
      const file = String(data.log_path || '');
      q('scLogFile').textContent = file.split(/[\\/]/).pop();
      q('scLogFile').title = file;
      if (log === shown) return;
      shown = log;
      /* The counter writes over itself: of its lines only the last in a row is read. The newest line
         stays in sight, unless somebody went up to read. */
      const lines = log.split('\n').filter((line, i, all) => line.trim() && !(counter.test(line) && counter.test(all[i + 1] || '')));
      const out = q('scrapeOut'), low = out.scrollHeight - out.scrollTop - out.clientHeight < 40;
      const bad = /traceback|error|exception|\bfailed\b|\brefused\b|not scraped:/i;
      out.innerHTML = lines.length ? safeHtml`${lines.map((line) => safeHtml`<div class="${bad.test(line) ? 'is-bad' : ''}">${line}</div>`)}` : safeHtml`<p class="db-quiet">${T.noLogsYet}</p>`;
      if (low) out.scrollTop = out.scrollHeight;
      q('scrapeTermToggle').hidden = lines.length <= 12;
    }

    /* The runs, the newest first. Each has two events, when it began and how it ended. */
    function drawHistory(events, pid) {
      const runs = [];
      events.forEach((one) => {
        const begun = one.event === 'started' ? null : runs.findLast((run) => run.pid === one.pid && !run.end);
        if (begun) Object.assign(begun, { end: one.at, how: one.event, exit_code: one.exit_code });
        else runs.push({ ...one, how: one.event, ...(one.event === 'started' ? {} : { end: one.at }) });
      });
      q('scrapeHistory').innerHTML = runs.length ? safeHtml`${runs.reverse().map((one) => {
        const how = one.how === 'started' && running && one.pid === pid ? 'running' : one.how;
        const path = one.students_csv || listFile, took = Math.round((moment(one.end) - moment(one.at)) / 60000);
        const whom = one.student_source === 'database' ? T.scCurrent(one.student_count) : safeHtml`<bdi dir="ltr" title="${path}">${path.split(/[\\/]/).pop()}</bdi>`;
        const facts = [whom, one.end !== one.at && one.end && T.scTook(took), one.read_term && termOf(one.read_term), one.concurrency && T.scMany(one.concurrency), T.scPid(one.pid),
          how === 'failed' && (Number.isInteger(one.exit_code) ? T.scExit(one.exit_code) : T.scNoExit)];
        return safeHtml`<li><p class="sc-when">${dayOf(one.at)} <span>${timeOf(one.at)}</span></p><span class="pill-status" data-tone="${scTones[how] || ''}">${T.scStates[how] || how}</span>
          <p class="sc-of">${facts.filter(Boolean).map((words) => safeHtml`<span>${words}</span>`)}</p></li>`;
      })}` : safeHtml`<li class="db-quiet">${T.scNoRuns}</li>`;
    }

    async function readStatus() {
      const requestId = ++scrapeStatusRequestId;
      let res, data;
      try {
        res = await fetch('/ops/scrape/status/');
        data = await res.json().catch(() => ({}));
        if (requestId !== scrapeStatusRequestId) return;
        if (!res.ok || typeof data.running !== 'boolean') throw new Error(data.error || `HTTP ${res.status}`);
      } catch (err) {
        if (requestId !== scrapeStatusRequestId) return;
        console.error('[scrape] status:', err);
        known = false;
        stop.disabled = true;
        state.hidden = true;
        mayStart();
        follow(false);
        say(T.scrapeStatusUnavailable);
        return;
      }
      known = true;
      running = data.running;
      const lost = running && data.process_control_available === false;
      const fell = data.last_action === 'failed' || String(data.log_tail || '').includes('Traceback');
      const now = running ? 'running' : fell ? 'failed' : scTones[data.last_action] && data.last_action !== 'running' ? data.last_action : 'idle';
      state.hidden = false;
      state.dataset.tone = scTones[now] || '';
      state.textContent = T.scStates[now];
      say(lost ? T.scrapeControlUnavailable : '', 'warning');

      const held = document.activeElement;
      start.hidden = running;
      stop.hidden = !running;
      stop.disabled = !running || lost;
      mayStart();
      if (held?.hidden) toPress().focus();

      drawRun(data);
      drawHistory(Array.isArray(data.history) ? data.history : [], data.pid);
      follow(running);
    }
    /* What can be pressed now, for somebody whose button has gone. */
    const toPress = () => [running ? stop : start, q('scrapeRefresh')].find((one) => !one.disabled);
    /* A run is looked at again every three seconds, as long as somebody has the panel open. */
    function follow(on) {
      if (on && timer === null) timer = setInterval(() => { if (!scrapePanel.hidden) readStatus(); }, 3000);
      if (!on) { clearInterval(timer); timer = null; }
    }

    scrapePanel.addEventListener('db:open', () => { readSource(); readStatus(); });
    q('scrapeSource').addEventListener('change', readSource);
    q('scrapeRefresh').addEventListener('click', readStatus);
    q('scrapeTermToggle').addEventListener('click', () => {
      const whole = q('scrapeOut').classList.toggle('is-whole');
      q('scrapeTermToggle').setAttribute('aria-expanded', String(whole));
      q('scrapeTermToggle').textContent = whole ? T.scLess : T.scAll;
    });

    /* Ask the server to start or to stop, and look at once at what came of it. */
    async function order(button, path, body, failed) {
      if (button.getAttribute('aria-busy')) return;
      known = false;
      button.setAttribute('aria-busy', 'true');
      try {
        const res = await fetch(path, { method: 'POST', headers: { 'X-CSRFToken': csrfToken }, body });
        const data = await res.json();
        if (!res.ok) notify.error(failed(data.error || res.statusText));
      } catch (err) {
        notify.error(failed(err.message || String(err)));
      }
      button.removeAttribute('aria-busy');
      await Promise.all([readStatus(), readSource()]);
      if ([document.body, q('scrapeRefresh')].includes(document.activeElement)) toPress().focus();
    }

    q('scForm').addEventListener('submit', async (e) => {
      e.preventDefault();
      if (start.disabled || start.hidden || start.getAttribute('aria-busy')) return;
      const box = q('scrapeConcurrency'), concurrency = Number(said('scrapeConcurrency') || '2');
      if (!Number.isInteger(concurrency) || concurrency < 1 || concurrency > 8) {
        say(T.scFromTo);
        box.setAttribute('aria-invalid', 'true');
        box.focus();
        return;
      }
      const readTerm = q('scrapeTerm').value;
      const studentSource = source();
      const studentsCsv = studentSource === 'csv' ? q('scrapeCsv').value.trim() : '';
      const whom = studentSource === 'database' ? roster.words : safeHtml`<bdi dir="ltr">${studentsCsv || listFile}</bdi>`;
      const ok = await dlg.confirm({
        title: T.startScrapeTitle,
        body: safeHtml`<p>${T.startScrapeBody}</p><dl class="facts sc-sure"><div><dt>${T.students}</dt><dd>${whom}</dd></div><div><dt>${T.scTermName}</dt><dd>${termOf(readTerm)}</dd></div><div><dt>${T.scAtOnce}</dt><dd>${concurrency}</dd></div></dl>`,
        confirmText: T.startScraping, cancelText: T.cancel, waitForClose: true,
      });
      if (!ok) return;
      await order(start, '/ops/scrape/start/', new URLSearchParams({
        concurrency: String(concurrency),
        read_term: readTerm,
        student_source: studentSource,
        students_csv: studentsCsv,
        database_roster_token: studentSource === 'database' ? roster?.token || '' : '',
      }), T.failedStartScrape);
    });
    q('scrapeConcurrency').addEventListener('input', () => {
      if (!q('scrapeConcurrency').hasAttribute('aria-invalid')) return;
      q('scrapeConcurrency').removeAttribute('aria-invalid');
      say('');
    });
    stop.addEventListener('click', async () => {
      const ok = await dlg.confirm({ title: T.stopScrapeTitle, body: safeHtml`<p>${T.stopScrapeBody}</p>`, confirmText: T.stopScraping, cancelText: T.cancel, kind: 'danger', waitForClose: true });
      if (ok) await order(stop, '/ops/scrape/stop/', null, T.failedStopScrape);
    });

    /* A list of students from Oracle, as the file a run can read. */
    q('oracleStudentsForm').addEventListener('submit', async (e) => {
      e.preventDefault();
      const field = q('oracleStudentsFile'), button = q('oracleStudentsBtn'), result = q('oracleStudentsResult');
      const tell = (words, tone = '') => { result.textContent = words; result.dataset.tone = tone; result.hidden = false; };
      if (button.getAttribute('aria-busy')) return;
      if (!field.files.length) { tell(T.oracleSelectFile, 'critical'); field.focus(); return; }
      const body = new FormData();
      body.append('file', field.files[0]);
      body.append('program', q('oracleStudentsProgram').value);
      body.append('section', q('oracleStudentsSection').value);
      button.setAttribute('aria-busy', 'true');
      try {
        const res = await fetch('/ops/scrape/oracle-students-csv/', { method: 'POST', headers: { 'X-CSRFToken': csrfToken }, body });
        const data = await res.json();
        if (!data.ok) throw new Error(data.error);
        tell(T.oracleGenerated(data.count, data.path, data.skipped));
        /* The file is there to be read, so it is chosen. */
        q('scrapeSource').value = 'csv';
        readSource();
        q('scrapeCsv').value = data.path;
      } catch (err) {
        tell(`${T.failedGenerateCsv}: ${err.message || err}`, 'critical');
      }
      button.removeAttribute('aria-busy');
    });
  })();

  // ── Go to a student or a page: Ctrl or ⌘ with K ───────────────
  /* The pages are the links of the sidebar. A student is found by the number alone, and the last
     five that were opened from here are offered first. */
  (() => {
    const palette = q('cmdPalette'), input = q('cmdInput'), list = q('cmdResults');
    const panel = palette.querySelector('.sbp-panel'), empty = palette.querySelector('.sbp-empty'), count = palette.querySelector('[role="status"]');
    const KEPT = 'cmd_recent_students';
    let found = [], chosen = 0, from = null, behind = [];
    document.body.append(palette); // the rest of the page sleeps while it is open

    function recent() {
      try { return JSON.parse(localStorage.getItem(KEPT)).map(String).slice(0, 5); } catch { return []; }
    }
    function keep(number) {
      const numbers = [number, ...recent().filter((one) => one !== number)].slice(0, 5);
      try { localStorage.setItem(KEPT, JSON.stringify(numbers)); } catch { /* this browser keeps nothing */ }
    }
    function marked(words, typed) {
      const folded = foldSearch(words), at = typed && folded.length === words.length ? folded.indexOf(typed) : -1;
      return at < 0 ? words : safeHtml`${words.slice(0, at)}<mark>${words.slice(at, at + typed.length)}</mark>${words.slice(at + typed.length)}`;
    }

    function search() {
      const typed = foldSearch(input.value), number = typed.replace(/\s/g, '');
      const kept = recent().filter((one) => one.includes(number)), isNew = number && !kept.length && /^\d+$/.test(number);
      const students = (isNew ? [number] : kept).map((one) => ({ number: one }));
      const pages = [...document.querySelectorAll('#appSidebar .nav-sec .nav-a[href]')].map((link) => ({
        link, name: link.querySelector('.nav-t').textContent.trim(), group: link.closest('.nav-grp')?.querySelector('.nav-lbl-t')?.textContent.trim() || '',
      }));
      const named = pages.filter((one) => foldSearch(one.name).includes(typed));
      // And the pages of a group that is called so.
      const grouped = pages.filter((one) => !named.includes(one) && foldSearch(one.group).includes(typed));
      found = [...students, ...named, ...grouped];
      const option = (one, name, group) => safeHtml`<li class="sbp-opt" role="option" id="cmdOption-${found.indexOf(one)}"><span class="i" aria-hidden="true">${one.number ? uiIcon('user', 16) : ''}</span><span class="sbp-opt-t">${name}</span>${group ? safeHtml`<span class="sbp-opt-sec">${group}</span>` : ''}</li>`;
      const group = (name, options) => (options.length ? safeHtml`<li class="sbp-group" role="presentation">${name}</li>${options}` : '');
      list.innerHTML = safeHtml`${group(typed ? T.students : T.recentStudents, students.map((one) => option(one, marked(one.number, number))))}
        ${group(T.pages, [...named, ...grouped].map((one) => option(one, marked(one.name, typed), one.group)))}`;
      const options = list.querySelectorAll('.sbp-opt');
      found.forEach((one, i) => { if (one.link) options[i].querySelector('.i').append(...one.link.querySelector('.i').cloneNode(true).childNodes); });
      list.hidden = !found.length;
      empty.hidden = found.length > 0;
      count.textContent = T.goFound(found.length);
      choose(0);
    }
    function choose(at) {
      chosen = found.length ? (at + found.length) % found.length : 0;
      list.querySelectorAll('.sbp-opt').forEach((one, i) => one.setAttribute('aria-selected', String(i === chosen)));
      if (found.length) input.setAttribute('aria-activedescendant', `cmdOption-${chosen}`); else input.removeAttribute('aria-activedescendant');
    }
    /* The row, with the name of its group where it is the first. */
    const show = () => {
      const row = q(`cmdOption-${chosen}`), before = row?.previousElementSibling;
      if (before?.matches('.sbp-group')) before.scrollIntoView({ block: 'nearest' });
      row?.scrollIntoView({ block: 'nearest' });
    };

    function open() {
      from = document.activeElement;
      behind = [...document.body.children].filter((one) => one !== palette && !one.inert);
      behind.forEach((one) => { one.inert = true; });
      palette.hidden = false;
      input.value = '';
      search();
      list.scrollTop = 0;
      input.focus();
    }
    function close() {
      palette.hidden = true;
      behind.forEach((one) => { one.inert = false; });
      from?.focus({ preventScroll: true });
    }
    function go(one) {
      if (!one) return;
      close();
      if (one.link) { one.link.click(); return; }
      keep(one.number);
      q('studentIdInput').value = one.number;
      activatePanel('student');
      history.pushState(null, '', '#student');
      q('sdForm').requestSubmit();
    }

    /* The key and not its letter: with an Arabic keyboard it gives another one. */
    document.addEventListener('keydown', (e) => {
      if (!(e.ctrlKey || e.metaKey) || e.altKey || e.shiftKey || (e.code !== 'KeyK' && e.key.toLowerCase() !== 'k')) return;
      if (document.querySelector('dialog[open], .dlg-backdrop, #sbp:not([hidden])')) return;
      e.preventDefault();
      if (palette.hidden) open(); else close();
    });
    input.addEventListener('input', search);
    palette.addEventListener('keydown', (e) => {
      const to = { ArrowDown: chosen + 1, ArrowUp: chosen - 1, Home: 0, End: found.length - 1 }[e.key];
      if (to !== undefined) { choose(to); show(); } else if (e.key === 'Enter') go(found[chosen]); else if (e.key === 'Escape') close(); else if (e.key !== 'Tab') return;
      e.preventDefault();
      e.stopPropagation();
    });
    // A press beside the field leaves the keyboard in it.
    palette.addEventListener('pointerdown', (e) => {
      if (e.target !== input) e.preventDefault();
      if (!panel.contains(e.target)) close();
    });
    const pressed = (e) => [...list.querySelectorAll('.sbp-opt')].indexOf(e.target.closest('.sbp-opt'));
    list.addEventListener('click', (e) => go(found[pressed(e)]));
    list.addEventListener('pointermove', (e) => { if (pressed(e) >= 0 && pressed(e) !== chosen) choose(pressed(e)); });
  })();

  /* "?" says the keys. */
  document.addEventListener('keydown', (e) => {
    if (!['?', '؟'].includes(e.key) || e.target.closest('input, textarea, select, .sbp')) return;
    const keys = q('dbKeys'), from = document.activeElement;
    if (keys.open) UXControls.dialog.close(keys); else UXControls.dialog.open(keys, { returnFocus: () => from });
  });

  /* Wire up sortable tables (provided by shared-ux.js) */
  wireSortableTable('batchTable');
  wireSortableTable('planTable');
  wireSortableTable('dbgTable');
  wireSortableTable('elTable');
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

  /* The student the address names: the server has answered what to recommend already. */
  if (q('studentIdInput').value && q('sdError').hidden) {
    const said = q('student').dataset.recommended;
    sdLoad(said === undefined ? undefined : said.split(' ').filter(Boolean));
  } else if (!q('sdError').hidden) sdPage(q('sdError').textContent.trim());

  window.addEventListener('hashchange', () => {
    const raw = (window.location.hash || '').replace('#', '');
    if (standaloneRedirects[raw]) { window.location.href = standaloneRedirects[raw]; return; }
    const target = raw || inferredPanel || 'overview';
    if (document.getElementById(target)) {
      activatePanel(target);
    }
  });

  /* -- User Management JS → moved to standalone page at /user-management/ -- */
