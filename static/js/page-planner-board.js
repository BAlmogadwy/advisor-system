/* The staff's timetable builder: load a student, set the rules, choose the
   courses, build options, compare their weeks and apply one.

   Every node is made with createElement and textContent: nothing here writes
   markup, so the HTML-sink allow-list does not grow. Every visible string has an
   Arabic twin (IS_AR), counts go through pluralAr (shared-utils.js), and Latin
   codes and clock times sit in a left-to-right <bdi>. */
(() => {
  'use strict';

  const IS_AR = document.documentElement.lang === 'ar';
  const LANG = IS_AR ? 'ar' : 'en';
  const $ = (id) => document.getElementById(id);
  // Phones: the picker shows one panel at a time and the section popover is a sheet under its row.
  const PHONE = window.matchMedia('(max-width: 768px)');

  /* ── Strings ───────────────────────────────────────────────────────────── */
  const forms = (one, two, few, many) => ({ one, two, few, many, other: many });
  const T = {
    enterStudent: IS_AR ? 'أدخل رقم الطالب.' : 'Enter a student ID.',
    enterYear: IS_AR ? 'أدخل سنة من أربعة أرقام.' : 'Enter a four-digit year.',
    loading: IS_AR ? 'جارٍ تحميل بيانات الطالب…' : 'Loading student…',
    notFound: IS_AR ? 'لا يوجد طالب بهذا الرقم.' : 'No student found with that ID.',
    notYours: IS_AR ? 'لا يوجد طالب بهذا الرقم ضمن طلابك.' : 'No student of yours has that ID.',
    failed: IS_AR ? 'تعذّر تحميل بيانات الطالب. حاول مرة أخرى.' : 'The student could not be loaded. Try again.',
    planFailed: IS_AR
      ? 'تعذّر تحميل خطة الطالب، لذا لا تُعرض مقررات إضافية.'
      : "The student's plan could not be loaded, so no extra courses are listed.",
    sectionsFailed: IS_AR ? 'تعذّر تحميل بيانات الشُعب.' : 'Section data could not be loaded.',
    unnamed: IS_AR ? 'طالب بلا اسم' : 'Unnamed student',
    pageName: IS_AR ? 'خطة الفصل القادم' : 'Plan next term',
    gpa: IS_AR ? 'المعدل' : 'GPA',
    registered: IS_AR ? 'المسجّل' : 'Registered',
    needs: IS_AR ? 'يتطلب ' : 'needs ',
    inThisPlan: IS_AR ? '(ضمن هذه الخطة)' : '(in this plan)',
    any: IS_AR ? 'أي شعبة' : 'Any',
    anySection: IS_AR ? 'أي شعبة' : 'Any section',
    newTag: IS_AR ? 'جديد' : 'New',
    noRegistered: IS_AR ? 'لا مقررات مسجلة في هذا الفصل.' : 'No registered courses this term.',
    loadingPlan: IS_AR ? 'جارٍ تحميل خطة الطالب…' : "Loading the student's plan…",
    noSections: IS_AR ? 'لا شُعب هذا الفصل' : 'No sections this term',
    allFull: IS_AR ? 'كل الشُعب ممتلئة' : 'All sections full',
    unknown: '—',
    noClassesAtAll: IS_AR ? 'لا محاضرات مسجلة في هذا الفصل.' : 'No registered classes this term.',
    noGap: IS_AR ? 'بلا فجوات' : 'no gap',
    noFreeDay: IS_AR ? 'لا يوم فارغ' : 'no free day',
    noTimedClasses: IS_AR ? 'بلا محاضرات' : 'No timed classes',
    onlineOnly: window.PlanWeek.text(LANG).onlineOnly,
    // What each mark in the week means: the key names those that are there.
    marks: IS_AR
      ? { new: 'مضاف', chg: 'غير شعبته المسجّلة', same: 'شعبته المسجّلة', own: 'مسجّل', alt: 'شعبة أخرى' }
      : { new: 'added', chg: 'not the registered section', same: 'registered section', own: 'registered', alt: 'another section' },
    removeCourse: (code) => (IS_AR ? `إزالة ${code}` : `Remove ${code}`),
    added: (code) => (IS_AR ? ['أُضيف ', bdi(code), ' إلى الخطة.'] : ['Added ', bdi(code), ' to the plan.']),
    removed: (code) => (IS_AR ? ['أُزيل ', bdi(code), ' من الخطة.'] : ['Removed ', bdi(code), ' from the plan.']),
    noMatch: IS_AR ? 'لا مقرر مطابق' : 'No course matches',
    free2: IS_AR ? 'متاحة' : 'free',
    dayWord: (n) => (IS_AR
      ? pluralAr(n, forms('يوم واحد', 'يومان', '{n} أيام', '{n} يومًا'))
      : `${n} ${n === 1 ? 'day' : 'days'}`),
    sectionWord: (n) => (IS_AR
      ? pluralAr(n, forms('شعبة واحدة', 'شعبتان', '{n} شعب', '{n} شعبة'))
      : `${n} ${n === 1 ? 'section' : 'sections'}`),
    seatsLeft: (n) => (IS_AR
      ? pluralAr(n, forms('مقعد واحد متبقٍ', 'مقعدان متبقيان', '{n} مقاعد متبقية', '{n} مقعدًا متبقيًا'))
      : `${n} ${n === 1 ? 'seat' : 'seats'} left`),
    freeDays: (n) => (IS_AR
      ? pluralAr(n, forms('يوم فارغ', 'يومان فارغان', '{n} أيام فارغة', '{n} يومًا فارغًا'))
      : `${n} free days`),
    courseWord: (n) => (IS_AR
      ? pluralAr(n, forms('مقرر واحد', 'مقرران', '{n} مقررات', '{n} مقررًا'))
      : `${n} ${n === 1 ? 'course' : 'courses'}`),
    // "2 registered courses have no timetable slots (CS340, CS341)."
    untimed: (codes) => {
      const n = codes.length;
      const list = codes.flatMap((c, i) => (i ? [T.comma, bdi(c)] : [bdi(c)]));
      const lead = IS_AR
        ? `${pluralAr(n, forms('مقرر مسجّل واحد', 'مقرران مسجّلان', '{n} مقررات مسجّلة', '{n} مقررًا مسجّلًا'))} بلا مواعيد في الجدول`
        : `${n} registered ${n === 1 ? 'course has' : 'courses have'} no timetable slots`;
      return [`${lead} (`, ...list, ').'];
    },
    // The registrar's timetable was mapped to sections only in part (n rows came from a fallback).
    mappingPartial: (n) => (IS_AR ? `جودة الربط: جزئي (${n} احتياطي)` : `Mapping quality: partial (${n} fallback)`),
    advisor: IS_AR ? 'المرشد' : 'Advisor',
    // A section's programmes: "For AI / DS"; in Arabic «لبرنامج AI», «لبرامج AI / DS»; none: "Unassigned".
    forProgrammes: (list) => {
      if (!list.length) return [IS_AR ? 'غير مرتبط ببرنامج' : 'Unassigned'];
      return [IS_AR ? (list.length === 1 ? 'لبرنامج ' : 'لبرامج ') : 'For ', bdi(list.join(' / '))];
    },
    // Where the available courses come from.
    source: IS_AR
      ? { recommended: 'المقترحة', plan: 'خطة الطالب', eligible: 'ما يمكنه تسجيله', all: 'كل البرامج' }
      : { recommended: 'Recommended', plan: "Student's plan", eligible: 'Can register', all: 'All programs' },
    available: IS_AR ? 'المتاحة' : 'Available',
    plan: IS_AR ? 'الخطة' : 'Plan',
    addCourse: (code, secs) => {
      if (!secs.length) return IS_AR ? `إضافة ${code}` : `Add ${code}`;
      const list = IS_AR ? secs.join(' و') : (secs.length > 1 ? `${secs.slice(0, -1).join(', ')} and ${secs[secs.length - 1]}` : secs[0]);
      return IS_AR ? `إضافة ${code}، الشُعب ${list}` : `Add ${code}, section${secs.length > 1 ? 's' : ''} ${list}`;
    },
    tickedLine: (k, cr) => (IS_AR
      ? `${pluralAr(k, forms('مقرر محدد', 'مقرران محددان', '{n} مقررات محددة', '{n} مقررًا محددًا'))} · ${T.credits(cr).replace(' ', '\u00a0')}`
      : `${k} selected · ${T.credits(cr).replace(' ', '\u00a0')}`),
    plannedN: (n) => (IS_AR ? `${n} مخطَّطة` : `${n} planned`),
    registeredN: (n) => (IS_AR ? `${n} مسجّلة` : `${n} registered`),
    overLimitN: (n) => (IS_AR ? `${T.credits(n)} فوق الحد` : `${T.credits(n)} over the limit`),
    tagRecommended: IS_AR ? 'مقترح' : 'Recommended',
    tagCompare: IS_AR ? 'للمقارنة فقط' : 'Compare only',
    // A course mapped this term to an elective of the plan, and an elective nothing is mapped to.
    electiveOf: (slots) => [IS_AR ? 'اختياري ' : 'Elective ', ...slots.flatMap((slot, i) => (i ? [T.comma, bdi(slot)] : [bdi(slot)]))],
    canBe: (codes) => [...(codes.length > 1 ? [IS_AR ? 'أحد هذه: ' : 'One of: '] : []), ...codes.flatMap((code, i) => (i ? [T.comma, bdi(code)] : [bdi(code)]))],
    electiveChip: IS_AR ? 'اختياري' : 'Elective',
    electiveUnnamed: IS_AR ? 'لم يحدد القسم المقرر بعد' : 'the department has not named the course yet',
    electiveUsed: IS_AR ? 'مقرراته مجتازة أو قيد الدراسة' : 'its courses are all passed or being taken',
    // An open elective row a registered course outside the plan is counted for (an assumption).
    filledBy: (code) => (IS_AR
      ? [bdi(code), ' (مسجّل) يُحتسب له على الأرجح']
      : [bdi(code), ' (registered) likely counts for it']),
    compareWhy: IS_AR
      ? 'لا شعبة من برنامج هذا الطالب: يمكن بناؤه فقط مع «الشُعب من: أي برنامج».'
      : "No section of this student's program: it can be built only with Sections from: Any program.",
    tagFewSeats: IS_AR ? 'مقاعد قليلة' : 'Few seats',
    creditsUnknown: IS_AR ? 'عدد الساعات غير معروف' : 'hours not known',
    skippedUnknown: (codes, added) => [...(added ? [IS_AR ? `أُضيفت ${T.courseWord(added)}. ` : `Added ${added}. `] : []), IS_AR ? 'لم تُضف لأن ساعاتها غير معروفة: ' : 'Not added, their hours are not known: ', ...codes.flatMap((c, i) => (i ? [T.comma, bdi(c)] : [bdi(c)]))],
    creditsUnknownWhy: IS_AR ? 'عدد ساعات المقرر غير معروف، لذا لا يمكن إضافته.' : 'The hours of this course are not known, so it cannot be added.',
    leftTag: (n) => (IS_AR ? `${n} متبقٍ` : `${n} left`),
    addOnly: (n) => (IS_AR ? `أضف ${T.sectionWord(n)} فقط` : `Add only ${n === 1 ? 'this section' : `these ${T.sectionWord(n)}`}`),
    showAll: (n) => (IS_AR ? `عرض الكل ${n}` : `Show all ${n}`),
    blockedFold: (n) => (IS_AR ? `متطلبات سابقة ناقصة ${n}` : `Prerequisites missing ${n}`),
    // A course with no section this term (the section list is in): a build cannot place it.
    noSectionFold: (n) => (IS_AR ? `لا شُعب هذا الفصل ${n}` : `No section this term ${n}`),
    sections: IS_AR ? 'الشُعب' : 'Sections',
    tickCourse: (code) => (IS_AR ? `تحديد ${code}` : `Tick ${code}`),
    tickSection: (code, label) => (IS_AR ? `تحديد الشعبة ${label} من ${code}` : `Tick section ${label} of ${code}`),
    tickPlanned: (code) => (IS_AR ? `اختيار ${code} في الخطة` : `Select ${code} in the plan`),
    nothingHere: IS_AR ? 'لا مقررات لإضافتها من هذه القائمة.' : 'Nothing to add from this list.',
    // The "Recommended" source when it has nothing to show: there was nothing to recommend, or the
    // adviser has already moved every recommended course into the plan (a load adds none itself).
    noRecs: IS_AR ? 'لا مقررات مقترحة لهذا الطالب.' : 'Nothing is recommended for this student.',
    recsAllPlanned: IS_AR ? 'كل المقررات المقترحة موجودة في الخطة.' : 'Every recommended course is already in the plan.',
    allLoading: IS_AR ? 'جارٍ تحميل كل مقررات هذا الفصل…' : 'Loading every course offered this term…',
    allFailed: IS_AR ? 'تعذّر تحميل قائمة كل المقررات.' : 'The list of all courses could not be loaded.',
    sectionsBtn: (labels) => (IS_AR
      ? `${labels.length === 1 ? 'الشعبة' : 'الشعب'} ${labels.join('، ')}`
      : `${labels.length === 1 ? 'Section' : 'Sections'} ${labels.join(', ')}`),
    sectionsOfPlanned: (code, label) => `${code}: ${label}`,
    required: IS_AR ? 'إلزامي' : 'Required',
    requiredOn: (code) => (IS_AR ? `${code} إلزامي، اضغط للإلغاء` : `${code} is required, press to undo`),
    makeRequired: (code) => (IS_AR ? `اجعل ${code} إلزاميًا` : `Make ${code} required`),
    addedMany: (n) => (IS_AR ? `أُضيفت ${T.courseWord(n)} إلى الخطة.` : `Added ${n} courses to the plan.`),
    removedMany: (n) => (IS_AR ? `أُزيلت ${T.courseWord(n)} من الخطة.` : `Removed ${n} courses from the plan.`),
    // The registered courses use the whole limit and nothing is planned yet: not "over", just no room.
    noRoomLeft: IS_AR ? 'لا متّسع ضمن الحد' : 'no room left under the limit',
    rulesChanged: (n) => (IS_AR
      ? pluralAr(n, forms('قاعدة واحدة تغيّرت', 'قاعدتان تغيّرتا', '{n} قواعد تغيّرت', '{n} قاعدة تغيّرت'))
      : `${n} ${n === 1 ? 'rule' : 'rules'} changed`),
    credits: (n) => (IS_AR
      ? pluralAr(n, forms('ساعة واحدة', 'ساعتان', '{n} ساعات', '{n} ساعة'))
      : `${n} ${n === 1 ? 'hour' : 'hours'}`),
    creditUnit: (n) => (IS_AR ? pluralAr(n, forms('ساعة', 'ساعتان', 'ساعات', 'ساعة')) : (n === 1 ? 'hour' : 'hours')),
    minutes: (n) => (IS_AR ? `${n} د` : `${n} min`),
    hoursMinutes: (h, m) => (IS_AR ? `${h} س${m ? ` ${m} د` : ''}` : `${h} h${m ? ` ${m} min` : ''}`),
    ends: IS_AR ? 'تنتهي' : 'ends',
    gap: IS_AR ? 'فجوة' : 'gap',
    freeOne: (day) => (IS_AR ? `${day} فارغ` : `${day} free`),
    maxError: (max) => (IS_AR ? `أدخل عددًا صحيحًا من 1 إلى ${max}.` : `Enter a whole number from 1 to ${max}.`),
    termButton: (year, term) => (IS_AR ? [`الفصل ${term}، `, bdi(year)] : [`Term ${term}, `, bdi(year)]),
    bandProgress: IS_AR ? 'التقدم' : 'Progress',
    optionsCurrent: IS_AR ? 'الخيارات تطابق هذه المقررات والقواعد' : 'The options match these courses and rules',
    // Build is off for want of a course to place: what to do.
    buildWhy: IS_AR ? 'أضف مقررًا إلى الخطة لبناء الخيارات.' : 'Add a course to the plan to build options.',

    // Build, options and apply.
    buildFirst: IS_AR ? 'ابنِ الخيارات' : 'Build options',
    rebuild: IS_AR ? 'أعد بناء الخيارات' : 'Rebuild options',
    building: IS_AR ? 'جارٍ بناء الخيارات… قد يستغرق ذلك حتى 10 ثوانٍ' : 'Building options… this can take up to 10 seconds',
    planChanged: IS_AR ? 'تغيّرت الخطة. ابنِ الخيارات مرة أخرى لعرضها.' : 'The plan changed. Build again to see options.',
    buildFailed: IS_AR ? 'تعذّر بناء الخيارات. حاول مرة أخرى.' : 'The build failed. Try again.',
    tooMany: IS_AR ? 'طلبات بناء كثيرة. حاول بعد لحظات.' : 'Too many builds. Try again in a moment.',
    sessionExpired: IS_AR ? 'انتهت جلستك. سجّل الدخول مرة أخرى ثم أعد المحاولة.' : 'Your session has expired. Sign in again, then retry.',
    requestFailed: IS_AR ? 'فشل الطلب' : 'Request failed',
    noOption: IS_AR ? 'لم يُعثر على خيار يحقق القيود الحالية.' : 'No option could be built under the current constraints.',
    noFeasible: IS_AR
      ? 'لا توجد نتيجة صالحة تحقق جميع المقررات الإلزامية والشُعب المحدَّدة ضمن القيود الحالية.'
      : 'No valid result satisfies every must-take course and the sections chosen under the current constraints.',
    failMust: IS_AR ? 'تعذر إدراج المقرر الإلزامي ضمن القيود الحالية.' : 'The must-take course could not be placed under the current constraints.',
    failPinned: IS_AR ? 'تعذر استخدام الشُعب المحدَّدة.' : 'The chosen sections could not be used.',
    failCredits: IS_AR ? 'يتعارض حد الساعات مع القيود المطلوبة.' : 'The limit of hours conflicts with the required constraints.',
    // In keep mode the limit covers the registered courses too. A course that only lacks room is
    // said so with the numbers, or it reads as a clash (the old page's sentences, #287).
    noRoomUnderLimit: IS_AR
      ? 'لا يمكن إضافة مقررات: المقررات المسجلة تستنفد حد الساعات كاملًا.'
      : 'Nothing can be added: the registered courses use the whole limit of hours.',
    overLimit: (credits, limit) => (IS_AR
      ? `${T.credits(credits)}، أعلى من حد ${limit} ساعة لهذا البناء`
      : `${T.credits(credits)}, above the limit of ${T.credits(limit)}`),
    noRoom: (limit, kept) => (IS_AR
      ? `لا متّسع ضمن حد ${limit} ساعة: الساعات المسجلة ${kept}`
      : `No room left under the limit of ${T.credits(limit)}: ${T.credits(kept)} registered`),
    aboveRoom: (credits, room, limit, kept) => (IS_AR
      ? `${T.credits(credits)}، والمتبقي من حد ${limit} ساعة ${room} فقط (المسجّل ${kept})`
      : `${T.credits(credits)}, and only ${room} of the ${T.credits(limit)} are left (${kept} registered)`),
    besideOthers: (limit, kept) => (IS_AR
      ? `تعذّر إدراجه ضمن حد ${limit} ساعة (المسجّل منها ${kept})، أو أن شُعبه متعارضة`
      : `Could not fit within the limit of ${T.credits(limit)} (${kept} registered), or its sections clash`),
    withinLimit: (limit) => (IS_AR
      ? `تعذّر إدراجه ضمن حد ${limit} ساعة، أو أن شُعبه متعارضة`
      : `Could not fit within the limit of ${T.credits(limit)}, or its sections clash`),
    notScheduledList: (codes) => [IS_AR ? 'غير مجدولة: ' : 'Not scheduled: ', ...codes.flatMap((c, i) => (i ? [T.comma, bdi(c)] : [bdi(c)]))],
    reason: {
      DID_NOT_FIT: IS_AR ? 'تعذّر إدراجه ضمن حد الساعات، أو أن شُعبه متعارضة' : 'Could not fit within the limit of hours, or its sections clash',
      ALL_SECTIONS_CLASH: IS_AR ? 'كل الشُعب تتعارض مع الخطة المختارة' : 'Every section clashes with the chosen plan',
      NOT_ON_FILE: IS_AR ? 'لا توجد شعبة مطروحة لهذا الطالب هذا الفصل' : 'No section is offered to this student this term',
      MEETING_DATA_INCOMPLETE: IS_AR ? 'بيانات لقاءات الشعبة غير مكتملة' : 'Section meeting data is incomplete',
      SEARCH_BUDGET_EXHAUSTED: IS_AR ? 'انتهى وقت البحث قبل إدراجه' : 'The search ran out of time before placing it',
      SOLVER_MODEL_INVALID: IS_AR ? 'رفض المُحلّل هذا البناء' : 'The solver rejected this build',
    },
    noReason: IS_AR ? 'سبب غير محدد' : 'no reason given',
    lastBuild: IS_AR ? 'آخر بناء' : 'Last build',
    // A small phone draws its number alone ("+3"); the word is still read out.
    moreOptions: (n) => el('span', '', el('span', 'plb-more-w', IS_AR ? 'المزيد ' : 'More '), el('span', 'plb-more-n', String(n))),
    moreLabel: IS_AR ? 'خيارات أخرى' : 'More options',
    optionName: (name) => (IS_AR ? ['الخيار ', bdi(name)] : ['Option ', bdi(name)]),
    clashNote: (n) => (IS_AR
      ? `${pluralAr(n, forms('لقاء مخطَّط واحد يتعارض', 'لقاءان مخطَّطان يتعارضان', '{n} لقاءات مخطَّطة تتعارض', '{n} لقاءً مخطَّطًا يتعارض'))} مع لقاء مسجّل.`
      : `${n} planned ${n === 1 ? 'class overlaps' : 'classes overlap'} a registered class.`),
    notScheduled: (n) => (IS_AR
      ? pluralAr(n, forms('مقرر واحد غير مجدول', 'مقرران غير مجدولين', '{n} مقررات غير مجدولة', '{n} مقررًا غير مجدول'))
      : `${n} not scheduled`),
    // The sections of an option that the others do not have.
    sectionsApart: (n) => (IS_AR ? T.otherSections(n) : `${n} other ${n === 1 ? 'section' : 'sections'}`),
    notScheduledHere: IS_AR ? 'غير مجدول في هذا الخيار' : 'not scheduled in this option',
    gradWith: (name) => (IS_AR ? ['يتخرّج مع ', bdi(name)] : ['Graduates with ', bdi(name)]),
    fLoad: IS_AR ? 'الساعات' : 'Hours',
    fCampus: IS_AR ? 'أيام الحضور' : 'Days on campus',
    fFree: IS_AR ? 'يوم بلا محاضرات' : 'Free day',
    fLast: IS_AR ? 'نهاية آخر محاضرة' : 'Last class ends',
    fGap: IS_AR ? 'أطول فجوة' : 'Longest gap',
    fNone: IS_AR ? 'لا يوجد' : 'None',
    nOf: (n, all) => (IS_AR ? `${n} من ${all}` : `${n} of ${all}`),
    loadOf: (n, cap) => (IS_AR ? `${n} من ${T.credits(cap)}` : `${n} of ${T.credits(cap)}`),
    comparisonOnly: IS_AR
      ? 'للمقارنة فقط: تتضمن الخيارات شُعب برامج أخرى'
      : "Comparison only: other programs' sections are included",
    nothingToSave: IS_AR ? 'لا شُعب في هذا الخيار للحفظ' : 'This option has no sections to save',
    keptRegistered: (n) => (IS_AR
      ? `المقررات المسجّلة تبقى كما هي (${n}). لا يغيّرها هذا الحفظ.`
      : `Registered courses stay as they are (${n}). This save does not change them.`),
    droppedRegistered: IS_AR
      ? 'تم تجاهل المقررات المسجّلة عند بناء هذا الخيار. لا يغيّرها هذا الحفظ، وقد تتعارض معه الشُعب المحفوظة.'
      : 'Registered courses were ignored when this option was built. This save does not change them, so the saved sections may clash with them.',
    replaceWarn: IS_AR
      ? 'يستبدل هذا جدول الطالب المخطَّط المحفوظ لهذا الفصل. تُزال أي شُعب مخططة محفوظة سابقًا غير موجودة في هذا الخيار.'
      : "This replaces the student's saved planned sections for this term. Any previously saved planned section that is not in this option is removed.",
    apply: IS_AR ? 'تطبيق' : 'Apply',
    saving: IS_AR ? 'جارٍ الحفظ…' : 'Saving…',
    saved: IS_AR ? 'تم الحفظ' : 'Saved',
    saveFailed: IS_AR ? 'فشل حفظ الشُعب. لم يُحفظ شيء.' : 'The sections could not be saved. Nothing was saved.',
    savedNoReload: IS_AR ? 'تم الحفظ، لكن تعذّرت إعادة تحميل الطالب. أدخل رقمه مرة أخرى.' : 'Saved, but the student could not be reloaded. Enter the ID again.',
    removedPlanned: (n) => (IS_AR
      ? pluralAr(n, forms('أُزيل مقرر مخطط محفوظ سابقًا', 'أُزيل مقرران مخططان محفوظان سابقًا', 'أُزيلت {n} مقررات مخططة محفوظة سابقًا', 'أُزيل {n} مقررًا مخططًا محفوظًا سابقًا'))
      : `${n} previously saved planned ${n === 1 ? 'course was' : 'courses were'} removed`),
    clashSaved: (n) => (IS_AR
      ? pluralAr(n, forms('يتعارض لقاء واحد مع الجدول المسجّل', 'يتعارض لقاءان مع الجدول المسجّل', 'تتعارض {n} لقاءات مع الجدول المسجّل', 'يتعارض {n} لقاءً مع الجدول المسجّل'))
      : `${n} ${n === 1 ? 'class clashes' : 'classes clash'} with the registered timetable`),
    // Where a save went (the code: StudentTermSection rows with source "planner" are the WORKING
    // snapshot class; registrar rows outrank them when this page reads the student back).
    savedWhere: (n, year, term) => (IS_AR
      ? [`تم حفظ ${pluralAr(n, forms('شعبة واحدة', 'شعبتين', '{n} شعب', '{n} شعبة'))} كجدول مخطَّط لهذا الطالب للفصل `, bdi(`${year}/${term}`), '. المقررات المسجّلة لم تتغيّر.']
      : [`Saved ${n} ${n === 1 ? 'section' : 'sections'} as this student's planned timetable for `, bdi(`${year}/${term}`), '. Registered courses are unchanged.']),
    savedShown: IS_AR
      ? 'لا جدول مسجّل لهذا الطالب في هذا الفصل، لذا تعرض هذه الصفحة الشُعب المحفوظة كأسبوعه.'
      : 'No registered timetable is on file for this term, so this page now shows the saved sections as the week.',
    // The out-of-date build.
    stale: IS_AR ? 'تغيّرت الخطة منذ هذا البناء. أعد البناء قبل التطبيق.' : 'The plan changed since this build. Rebuild to apply.',
    staleOld: IS_AR ? 'مضى على هذا البناء أكثر من 30 دقيقة. أعد البناء قبل التطبيق.' : 'This build is over 30 minutes old. Rebuild before applying.',
    notInBuild: IS_AR ? 'ليس في هذا البناء' : 'not in this build',
    // The course detail panel.
    close: IS_AR ? 'إغلاق' : 'Close',
    detailSections: IS_AR ? 'الشعبة' : 'Section',
    anySectionOpt: IS_AR ? 'أي شعبة' : 'Any section',
    anySectionHint: IS_AR ? 'يختار البناء الشعبة المناسبة.' : 'The build chooses the section.',
    seatsTaken: (taken, max) => (IS_AR ? `${taken} من ${max} مشغولة` : `${taken} of ${max} taken`),
    seatsFull: IS_AR ? 'ممتلئة' : 'Full',
    seatsUnknown: IS_AR ? 'السعة غير معروفة' : 'seats unknown',
    noSeatNumbers: IS_AR ? 'لا تتوفر أرقام المقاعد بعد' : 'No seat numbers yet',
    clashFlag: IS_AR ? 'يتعارض مع مقرر مسجّل' : 'Clashes with a registered class',
    inOptions: (names) => [IS_AR ? 'في ' : 'in ', ...names.flatMap((n, i) => (i ? [T.comma, bdi(n)] : [bdi(n)]))],
    cannotFull: IS_AR ? 'غير متاحة: الشُعب الممتلئة غير مسموحة في القواعد.' : 'Not available: full sections are off in the rules.',
    cannotClash: IS_AR ? 'غير متاحة: تتعارض مع مقرر مسجّل، والمسجّل مُبقى عليه.' : 'Not available: it clashes with a registered class, and registered courses are kept.',
    tickBroken: IS_AR ? 'محدَّدة، لكن لم يعد استخدامها ممكنًا. ' : 'Ticked, but it can no longer be used. ',
    tickGone: IS_AR ? 'محدَّدة، لكنها ليست في قائمة الشُعب الحالية.' : 'Ticked, but it is not in the current section list.',
    noCatalog: IS_AR ? 'بيانات الشُعب غير متاحة.' : 'Section data is not available.',
    // "Only these": several allowed sections for a course.
    onlyOpt: IS_AR ? 'هذه فقط' : 'Only these',
    onlyNone: IS_AR
      ? 'حدِّد الشُعب التي يجوز للبناء استخدامها. ما لم تُحدَّد شعبة، تُستخدم أي شعبة.'
      : 'Tick the sections the build may use. Until one is ticked, any section may be used.',
    onlyPicks: IS_AR ? 'يختار البناء إحدى الشُعب المحدَّدة.' : 'The build picks one of the ticked sections.',
    sixMax: IS_AR ? 'ست شُعب على الأكثر.' : 'Six sections at most.',
    // On an option's row, the other ticked sections: "or M4", "or 2 others".
    orOthers: (labels) => [IS_AR ? 'أو ' : 'or ', labels.length === 1 ? bdi(labels[0]) : T.otherSections(labels.length)],
    // The status line after a change to the allowed sections.
    onlyStatus: (code, labels) => {
      const tag = (l) => bdi(l);
      if (!labels.length) return [bdi(code), IS_AR ? ': يجوز استخدام أي شعبة.' : ': any section may be used.'];
      if (labels.length === 1) {
        return IS_AR ? [bdi(code), ': يجوز استخدام ', tag(labels[0]), ' فقط.'] : [bdi(code), ': only ', tag(labels[0]), ' may be used.'];
      }
      if (labels.length === 2) {
        return IS_AR ? [bdi(code), ': يجوز استخدام ', tag(labels[0]), ' أو ', tag(labels[1]), ' فقط.']
          : [bdi(code), ': only ', tag(labels[0]), ' or ', tag(labels[1]), ' may be used.'];
      }
      return [bdi(code), IS_AR ? `: يجوز استخدام ${T.sectionWord(labels.length)} فقط.` : `: only ${T.sectionWord(labels.length)} may be used.`];
    },
    // The week's dashed blocks.
    // Why these options.
    whyMethod: {
      A: IS_AR ? 'تحاول جدولة أكبر عدد ممكن من مقررات الخطة.' : 'Tries to schedule as many courses of the plan as it can.',
      B: IS_AR ? 'تبحث عن أسبوع مضغوط: أيام أقل وفجوات أقل معًا.' : 'Looks for a compact week: few days and few gaps together.',
      C: IS_AR ? 'تقلّل أيام الحضور أولًا ثم الفجوات.' : 'Uses the fewest days first, then the fewest gaps.',
    },
    whyMethodName: (letter) => (IS_AR ? ['الطريقة ', bdi(letter)] : ['Method ', bdi(letter)]),
    whyCount: (n) => (IS_AR
      ? (n ? pluralAr(n, forms('خيار واحد', 'خياران', '{n} خيارات', '{n} خيارًا')) : 'بلا خيارات')
      : (n ? `${n} ${n === 1 ? 'option' : 'options'}` : 'no option')),
    whyUnscheduled: IS_AR ? 'مقررات غير مجدولة' : 'Courses left unscheduled',
    whyAllPlaced: IS_AR ? 'جُدول كل مقرر في الخطة في كل خيار.' : 'Every course in the plan was scheduled in each option.',
    // Projected graduation.
    gradNone: IS_AR ? 'ابنِ الخيارات لعرض التوقع.' : 'Build options to see the projection.',
    gradLoading: IS_AR ? 'جارٍ حساب الإكمال المتوقع…' : 'Calculating projected completion…',
    gradExpired: IS_AR ? 'أعد بناء الخيارات لتحديث التوقع.' : 'Build the options again to refresh the projection.',
    gradUnavailable: IS_AR ? 'التوقع غير متاح' : 'Projection unavailable',
    gradBusy: IS_AR ? 'طلبات كثيرة جدًا. حاول بعد لحظات.' : 'Too many requests. Try again in a moment.',
    gradRetry: IS_AR ? 'حاول مرة أخرى' : 'Try again',
    gradUnresolved: IS_AR ? 'تعذّر تحديد فصل الإكمال' : 'Completion term unresolved',
    gradNoReg: IS_AR ? 'لا يوجد تسجيل رسمي لهذا الفصل' : 'No registrar registration for this term',
    gradSame: IS_AR ? 'الفصل نفسه كما هو الآن' : 'Same term as now',
    gradAsRegistered: IS_AR ? 'كما هو مسجّل' : 'As registered',
    gradReasons: IS_AR ? 'أسباب على مستوى المقررات' : 'Course-level reasons',
    gradWaiting: IS_AR ? 'لا يمكن دراسة أي مقرر في هذا الفصل' : 'No course can be taken in this term',
    gradRetainedExpected: IS_AR
      ? 'يتضمن الخيار المقررات المحتفَظ بها من الخطة المتوقعة.'
      : 'This option includes retained courses from the expected plan.',
    gradRetainedWorking: IS_AR
      ? 'يتضمن الخيار المقررات المحتفَظ بها من الجدول قيد العمل.'
      : 'This option includes retained courses from the working timetable.',
    // "Term 2, 1449": the year is a left-to-right island of its own.
    gradTerm: (year, term) => (IS_AR ? [`الفصل ${term}، `, bdi(year)] : [`Term ${term}, `, bdi(year)]),
    gradTermHead: IS_AR ? 'الفصل' : 'Term',
    gradTerms: IS_AR ? 'عدد الفصول' : 'Terms',
    gradEnds: IS_AR ? 'يكتمل في' : 'Completes',
    gradTermCount: (n) => (IS_AR
      ? (n === 1 ? 'فصل واحد' : n === 2 ? 'فصلان' : `${n} ${n <= 10 ? 'فصول' : 'فصلًا'}`)
      : `${n} ${n === 1 ? 'term' : 'terms'}`),
    gradTiming: (delta) => {
      const n = Math.abs(delta);
      if (!IS_AR) return `${n} ${n === 1 ? 'term' : 'terms'} ${delta < 0 ? 'sooner' : 'later'}`;
      let label = `بـ${n} ${n <= 10 ? 'فصول' : 'فصلًا'}`;
      if (n === 1) label = 'بفصل واحد';
      if (n === 2) label = 'بفصلين';
      return delta < 0 ? `أبكر ${label}` : `أبعد ${label}`;
    },
    gradAssumes: (planning, cap) => (IS_AR
      ? ['يشمل هذا الفصل (', bdi(planning), ') · يفترض اجتياز المقررات · حتى ', `${cap} ${cap === 1 ? 'ساعة' : cap === 2 ? 'ساعتان' : cap <= 10 ? 'ساعات' : 'ساعة'}`, ' في كل فصل لاحق']
      : ['Includes this term (', bdi(planning), ') · assumes courses are passed · up to ', T.credits(cap), ' per future term']),
    comma: IS_AR ? '، ' : ', ',
    // Option names, from the option's own week: "Mornings only", "Two afternoons", "Five lighter days".
    optMornings: IS_AR ? 'صباحي فقط' : 'Mornings only',
    optAfternoons: (n) => (IS_AR
      ? pluralAr(n, forms('يوم واحد بعد الظهر', 'يومان بعد الظهر', '{n} أيام بعد الظهر', '{n} يومًا بعد الظهر'))
      : (n === 1 ? 'One afternoon' : `${NUMBER_EN[n] || n} afternoons`)),
    optLighter: (n) => (IS_AR
      ? pluralAr(n, forms('يوم واحد أخف', 'يومان أخف', '{n} أيام أخف', '{n} يومًا أخف'))
      : (n === 1 ? 'One lighter day' : `${NUMBER_EN[n] || n} lighter days`)),
    suggested: IS_AR ? 'المقترح' : 'Suggested',
    // The guidance column.
    gWatch: IS_AR ? 'انتبه' : 'Watch',
    gStatus: IS_AR ? 'الحالة' : 'Status',
    gDepends: IS_AR ? 'يعتمد على' : 'Depends on',
    // What one course does to the forecast, said only when it changes graduation:
    // "If postponed: 1 term later" / "1 term sooner" (a tag in the row's meta area).
    ifPostponed: (delta) => `${IS_AR ? 'إن أُجِّل: ' : 'If postponed: '}${T.gradTiming(delta)}`,
    viewOption: (name) => (IS_AR ? ['عرض ', bdi(name)] : ['View ', bdi(name)]),
    whyOnly: IS_AR ? 'الجدول الوحيد الذي وجده هذا البناء.' : 'The only timetable this build found.',
    whyAllCourses: IS_AR ? 'الخيار الوحيد الذي يجدول كل المقررات.' : 'The only option that schedules every course.',
    // Why the suggested option comes before the next one: what the two share, then the key that
    // decided, with both values. "Same terms and days on campus as B1; ends earlier: 14:00
    // against 14:15."
    whyDecided: (name, shared, decider, mine, theirs) => {
      const word = IS_AR
        ? { terms: 'عدد الفصول', days: 'أيام الحضور', end: 'وقت الانتهاء' }
        : { terms: 'terms', days: 'days on campus', end: 'finish time' };
      const clause = IS_AR
        ? { unplaced: 'مقررات غير مجدولة أقل', terms: 'فصول أقل', days: 'أيام حضور أقل', end: 'ينتهي أبكر', gap: 'فجوات أقصر' }
        : { unplaced: 'fewer courses left out', terms: 'fewer terms', days: 'fewer days on campus', end: 'ends earlier', gap: 'shorter gaps' };
      const against = IS_AR ? ' مقابل ' : ' against ';
      const values = [': ', ...mine, against, ...theirs, '.'];
      const list = shared.map((key) => word[key]);
      if (!list.length) {
        const opening = clause[decider];
        return IS_AR
          ? [`${opening} من `, bdi(name), ...values]
          : [`${opening.charAt(0).toUpperCase()}${opening.slice(1)} than `, bdi(name), ...values];
      }
      const joined = IS_AR
        ? list.join(' و')
        : (list.length > 1 ? `${list.slice(0, -1).join(', ')} and ${list[list.length - 1]}` : list[0]);
      return IS_AR
        ? ['مثل ', bdi(name), ` في ${joined}؛ ${clause[decider]}`, ...values]
        : [`Same ${joined} as `, bdi(name), `; ${clause[decider]}`, ...values];
    },
    whyNoGap: IS_AR ? 'بلا فجوات' : 'none',
    whyLevel: (name) => (IS_AR
      ? ['يتساوى مع ', bdi(name), ' في كل المعايير؛ وقد ورد في نتيجة البناء قبله.']
      : ['Level with ', bdi(name), ' on every count; the build listed it first.']),
    whyTimed: (name) => (IS_AR
      ? ['له مواعيد محددة، بخلاف ', bdi(name), '.']
      : ['It has timed classes; ', bdi(name), ' has none.']),
    seatLine: (label, n) => [bdi(label), IS_AR ? ': ' : ' has ', T.seatsLeft(n)],
    fallbackLine: (name, facts) => [bdi(name), IS_AR ? ' هو البديل: ' : ' is the fallback: ', ...facts, '.'],
    allNearlyFull: IS_AR ? 'كل الخيارات تستخدم شعبة شبه ممتلئة.' : 'Every option uses a section that is nearly full.',
    statusScheduled: (done, total) => (IS_AR
      ? (done === total ? `${done} من ${total} مقررات مجدولة` : `${done} من ${total} مجدولة`)
      : (done === total ? `${done} of ${total} courses scheduled` : `${done} of ${total} scheduled`)),
    statusNone: IS_AR ? 'لا مقررات جديدة في هذا البناء' : 'No new courses in this build',
    statusClean: IS_AR ? 'بلا تعارضات' : 'no conflicts',
    statusClash: (n) => (IS_AR
      ? pluralAr(n, forms('يتعارض لقاء واحد مع لقاء مسجّل', 'يتعارض لقاءان مع لقاءات مسجّلة', 'تتعارض {n} لقاءات مع لقاءات مسجّلة', 'يتعارض {n} لقاءً مع لقاءات مسجّلة'))
      : (n === 1 ? '1 class clashes with a registered one' : `${n} classes clash with registered ones`)),
    detailsWord: IS_AR ? 'التفاصيل' : 'details',

    // The registered courses as rows of Your plan (S7). A row the registrar holds is "Registered";
    // one held only as a forecast (no registrar rows, an earlier apply) is "Expected".
    regTag: IS_AR ? 'مسجّل' : 'Registered',
    expTag: IS_AR ? 'متوقع' : 'Expected',
    // Its section control in Keep says the section ("M1"); the control's name says what holds it
    // too ("CS301: M1 · registered").
    regSection: (label, word) => `${label} · ${IS_AR ? word : word.toLowerCase()}`,
    // Once it can be edited, what it was: "Registered M1".
    regTagSec: (word, label) => [word, ...(label ? [' ', bdi(label)] : [])],
    // A registered course with no section, or one with no usable meetings: counted, never placed.
    loadOnlyNote: IS_AR ? 'ساعاته محتسبة، بلا موعد' : 'counted, no timetable',
    convLead: IS_AR ? 'أصبحت المقررات المسجّلة قابلة للتعديل (تجاهل). ' : 'Registered courses are now editable (Ignore). ',
    convSection: (code) => (IS_AR ? ['اختر شعبة للمقرر ', bdi(code), '.'] : ['Choose a section for ', bdi(code), '.']),
    convNotRequired: (code) => (IS_AR ? [bdi(code), ' لم يعد إلزاميًا.'] : [bdi(code), ' is no longer required.']),
    convCleared: IS_AR ? 'الخطة فارغة: ابدأ من جديد.' : 'The plan is empty: start from scratch.',
    convManual: IS_AR ? 'يمكنك تعديل أي منها أو إضافة مقررات.' : 'Change any of them, or add courses.',
    convBar: IS_AR ? 'المقررات المسجّلة قابلة للتعديل الآن' : 'Registered courses are editable now',
    changesWord: (n) => (IS_AR
      ? pluralAr(n, forms('تغيير واحد', 'تغييران', '{n} تغييرات', '{n} تغييرًا'))
      : `${n} ${n === 1 ? 'change' : 'changes'}`),
    backToKeep: IS_AR ? 'العودة إلى الإبقاء' : 'Back to Keep',
    backToKeepDrops: (n) => (IS_AR ? `العودة إلى الإبقاء (تلغي ${T.changesWord(n)})` : `Back to Keep (drops ${T.changesWord(n)})`),
    backDone: IS_AR ? 'أُبقيت المقررات المسجّلة كما سُجّلت.' : 'The registered courses are kept as registered again.',
    // The one confirm, by what it asks about.
    askMode: (n) => (IS_AR
      ? `العودة إلى الإبقاء تلغي ${T.changesWord(n)} في المقررات المسجّلة، وتبقى المقررات التي أضفتها.`
      : `Back to Keep drops ${T.changesWord(n)} to the registered courses. The courses you added stay.`),
    askModeGo: IS_AR ? 'إلغاء التغييرات' : 'Drop the changes',
    askModeKeep: IS_AR ? 'متابعة التعديل' : 'Keep editing',
    askEligConverted: IS_AR
      ? 'تغيير قاعدة المتطلبات السابقة يعيد تحميل المقررات المقترحة، ويزيل المقررات التي أضفتها، ويعيد المقررات المسجّلة كما سُجّلت.'
      : 'Changing the prerequisite rule reloads the recommended courses, clears the courses you added and keeps the registered courses as registered again.',
    askBoth: (n) => (IS_AR
      ? `الاستعادة تعيد القواعد المعتادة: يعاد تحميل المقررات المقترحة، وتزال المقررات التي أضفتها، وتلغى التغييرات على المقررات المسجّلة (${T.changesWord(n)}).`
      : `Reset puts back the usual rules: the recommended courses reload, the courses you added are cleared and ${T.changesWord(n)} to the registered courses ${n === 1 ? 'is' : 'are'} dropped.`),
    askBothGo: IS_AR ? 'استعد وامسح' : 'Reset and clear',
    askKeepCurrent: IS_AR ? 'إبقاء الحالي' : 'Keep current',
    // The section menu of an editable registered course.
    ownSection: IS_AR ? 'شعبته المسجّلة' : 'Registered section',
    clashRequired: (label) => (IS_AR ? ['يتعارض مع ', bdi(label), ' (إلزامي)'] : ['Clashes with ', bdi(label), ' (required)']),
    loadingSections: IS_AR ? 'جارٍ تحميل الشُعب…' : 'Loading the sections…',
    unrequire: (codes) => [IS_AR ? 'لا يمكن إدراج كل المقررات الإلزامية معًا: ' : 'Required courses that cannot all be placed: ',
      ...codes.flatMap((c, i) => (i ? [T.comma, bdi(c)] : [bdi(c)])),
      IS_AR ? '. أزل علامة «إلزامي» عن المقررات التي يجوز للبناء تغييرها.' : '. Turn Required off on those the build may move.'],
    // What an option changes against the registration.
    chgLead: IS_AR ? 'التغييرات: ' : 'Changes: ',
    chgNone: IS_AR ? 'لا تغيير على التسجيل' : 'No change to the registration',
    chg: {
      moved: (c) => [bdi(c.code), ' ', bdi(c.from), IS_AR ? ' ‹ ' : ' › ', bdi(c.to)],
      dropped: (c) => [bdi(c.code), IS_AR ? ' أُزيل' : ' dropped'],
      notPlaced: (c) => [bdi(c.code), IS_AR ? ' لم يوضع' : ' not placed'],
      added: (c) => [bdi(`+${c.code}`)],
    },
    // The kind of each row of the Changes list.
    kind: IS_AR
      ? { added: 'إضافة', moved: 'تغيير', dropped: 'حذف', notPlaced: 'لم يوضع' }
      : { added: 'Add', moved: 'Change', dropped: 'Remove', notPlaced: 'Not placed' },
    applyConverted: IS_AR ? 'يحفظ هذا الخطة كما بُنيت، ولا يتغيّر جدول التسجيل الرسمي.' : "This saves the plan as built. The registrar's timetable is unchanged.",
    // The credits line when the registered load is above the limit set.
    regOver: (n) => (IS_AR
      ? `المسجّل يزيد على الحد: ${T.credits(n)}، لا يتسع إلا لاستبدال مقرر بآخر بالساعات نفسها`
      : `registered courses are ${T.credits(n)} over the limit: only a swap for the same hours fits`),
    capRaised: (limit) => (IS_AR
      ? `الحد ${T.credits(limit)}، وهو المسجّل: يتسع لاستبدال مقرر بآخر بالساعات نفسها`
      : `the limit stands at ${T.credits(limit)}, the registered load: a swap for the same hours fits`),
    // Suggested swaps. A list whose items are nodes: "A, B and C", "A, B or C".
    andList: (items) => items.flatMap((item, i) => (i ? [IS_AR ? ' و' : (i < items.length - 1 ? ', ' : ' and '), ...item] : item)),
    orList: (items) => items.flatMap((item, i) => (i ? [IS_AR ? ' أو ' : (i < items.length - 1 ? ', ' : ' or '), ...item] : item)),
    otherSections: (n) => (IS_AR
      ? pluralAr(n, forms('شعبة أخرى', 'شعبتان أخريان', '{n} شعب أخرى', '{n} شعبة أخرى'))
      : `${n} ${n === 1 ? 'other' : 'others'}`),
    // "M3", "M3 or M7", and past two of them "M3 or 4 others at the same times".
    swapSection: (label, same) => {
      const named = [label, ...(same.length > 2 ? [] : same)].map((one) => [bdi(one)]);
      if (same.length <= 2) return T.orList(named);
      return [...named[0], IS_AR ? ` أو ${T.otherSections(same.length)} في المواعيد نفسها` : ` or ${T.otherSections(same.length)} at the same times`];
    },
    // "CS301 fits if ", and where other courses go for it "CS301 fits instead of CS305 or CS306 if ".
    swapLead: (codes, gone) => {
      const instead = gone.length ? [IS_AR ? ' بدلًا من ' : ' instead of ', ...T.orList(gone.map((some) => T.andList(some)))] : [];
      return IS_AR
        ? ['يمكن إدراج ', ...T.andList(codes), codes.length > 1 ? ' معًا' : '', ...instead, ' إذا ']
        : [...T.andList(codes), codes.length > 1 ? ' fit together' : ' fits', ...instead, ' if '];
    },
    // "CS301 moves from M1 to M3 (…)" after "fits if" (`led`) or on its own, and for the second
    // course "CS302 from M2 to M1 (…)".
    swapMove: (code, from, to, when, first, led) => (IS_AR
      ? [first ? (led ? 'انتقل ' : 'ينتقل ') : '', code, ' من ', from, ' إلى ', ...to, ...when]
      : [code, first ? ' moves from ' : ' from ', from, ' to ', ...to, ...when]),
    swapPlace: (code, to, when) => [code, IS_AR ? ' في ' : ' in ', ...to, ...when],
    swapAside: (code, to, when) => (IS_AR ? ['ينتقل ', code, ' إلى ', ...to, ...when] : [code, ' goes to ', ...to, ...when]),
    // The words of "Move students" (section_moves_copy.py) for what a change does to a week.
    swapDays: (n) => (IS_AR
      ? `أيام الحضور ${n < 0 ? 'أقل' : 'أكثر'} ${pluralAr(Math.abs(n), forms('بيوم واحد', 'بيومين', 'بـ{n} أيام', 'بـ{n} يومًا'))}`
      : `${T.dayWord(Math.abs(n))} ${n < 0 ? 'less' : 'more'} on campus`),
    swapWaiting: (n) => (IS_AR
      ? [`انتظار ${n < 0 ? 'أقل' : 'أطول'} في الأسبوع `, nb(`بـ${durationText(Math.abs(n))}`)]
      : [nb(durationText(Math.abs(n))), ` ${n < 0 ? 'less' : 'more'} waiting in the week`]),
    swapAlso: (codes) => (IS_AR
      ? ['يمكن إدراج ', ...T.andList(codes), ' أيضًا']
      : [...T.andList(codes), codes.length > 1 ? ' fit too' : ' fits too']),
    swapUse: IS_AR ? 'استخدم هذا التبديل' : 'Use this swap',
    swapOthers: (n) => (IS_AR
      ? pluralAr(n, forms('طريقة أخرى', 'طريقتان أخريان', '{n} طرق أخرى', '{n} طريقة أخرى'))
      : `${n} other ${n === 1 ? 'way' : 'ways'}`),
    swapsMore: (n) => (IS_AR
      ? pluralAr(n, forms('تبديلات لمقرر آخر', 'تبديلات لمقررين آخرين', 'تبديلات لـ{n} مقررات أخرى', 'تبديلات لـ{n} مقررًا آخر'))
      : `Swaps for ${n} more ${n === 1 ? 'course' : 'courses'}`),
    swapsNone: (codes) => (IS_AR
      ? ['لا يكفي تغيير شعبة أو شعبتين لإدراج ', ...T.orList(codes), '.']
      : ['No change of one or two sections makes room for ', ...T.orList(codes), '.']),
    swapUsed: (moves, codes) => (IS_AR
      ? [...T.andList(moves.map(([code, to]) => [code, ' في ', to])), '؛ ', ...T.andList(codes), codes.length > 1 ? ' إلزامية.' : ' إلزامي.']
      : [...T.andList(moves.map(([code, to]) => [code, ' takes ', to])), '; ', ...T.andList(codes), codes.length > 1 ? ' are required.' : ' is required.']),
  };
  const NUMBER_EN = ['', 'One', 'Two', 'Three', 'Four', 'Five', 'Six', 'Seven'];

  const DAY_ORDER = ['SUN', 'MON', 'TUE', 'WED', 'THU', 'FRI', 'SAT'];
  const ACADEMIC_DAYS = ['SUN', 'MON', 'TUE', 'WED', 'THU'];
  const DAY_FULL = IS_AR
    ? { SUN: 'الأحد', MON: 'الاثنين', TUE: 'الثلاثاء', WED: 'الأربعاء', THU: 'الخميس', FRI: 'الجمعة', SAT: 'السبت' }
    : { SUN: 'Sunday', MON: 'Monday', TUE: 'Tuesday', WED: 'Wednesday', THU: 'Thursday', FRI: 'Friday', SAT: 'Saturday' };
  const DAY_SHORT = IS_AR ? DAY_FULL : { SUN: 'Sun', MON: 'Mon', TUE: 'Tue', WED: 'Wed', THU: 'Thu', FRI: 'Fri', SAT: 'Sat' };
  const DAY_ALIASES = {
    SUN: 'SUN', SUNDAY: 'SUN', 'الأحد': 'SUN', 'الاحد': 'SUN',
    MON: 'MON', MONDAY: 'MON', 'الاثنين': 'MON', 'الإثنين': 'MON',
    TUE: 'TUE', TUESDAY: 'TUE', 'الثلاثاء': 'TUE',
    WED: 'WED', WEDNESDAY: 'WED', 'الأربعاء': 'WED',
    THU: 'THU', THURSDAY: 'THU', 'الخميس': 'THU',
    FRI: 'FRI', FRIDAY: 'FRI', 'الجمعة': 'FRI',
    SAT: 'SAT', SATURDAY: 'SAT', 'السبت': 'SAT',
  };

  const DEFAULT_RULES = Object.freeze({
    mode: 'keep', eligibility: 'strict', maxCredits: null, programOnly: true, allowFull: false, swap: true,
  });
  // For a later term than the running one, what is being studied now will be passed by then: it
  // opens other courses there, unless the adviser says otherwise.
  const [RUNNING_YEAR, RUNNING_TERM] = String($('plbRoot').dataset.running || '').split('/').map(Number);
  const usualEligibility = (year, term) => (
    Number(year) > RUNNING_YEAR || (Number(year) === RUNNING_YEAR && Number(term) > RUNNING_TERM)
      ? 'relaxed' : 'strict'
  );
  const SEAT_WARNING = 5;

  /* ── State: everything the screen draws is read from here ──────────────── */
  const state = {
    ctxGen: 0,         // student requests: only the newest may write
    gen: 0,            // the student on screen: a new one retires the old one's plan and sections
    catGen: 0,         // section-catalogue requests: only the newest may write
    ctx: null,         // {studentId, year, term} of the student on screen
    student: null,
    baseline: [],
    recs: [],
    filledBy: {},      // elective row code -> {course_code, basis, now}: the registered course it likely counts for
    planCourses: null, // null = not loaded / failed; [] = loaded, nothing
    planState: 'idle', // idle | loading | ready | error
    planCredits: null, // {done, total}: the plan's credits passed and in all, once the plan reply is in
    catalog: null,     // Map normalised course code -> [section]; null = unknown
    catalogAsked: new Set(), // the course codes the request behind `catalog` named
    catState: 'idle',  // the section catalogue: idle | loading | ready | error
    shortlist: [],
    // Ignore with the registered courses as rows (S7). `converted` is null in Keep; once a control of
    // a registered row is used it holds the registered courses as they were ({regs}), so a change
    // can be counted and Back to Keep can drop it. `loadOnly`: the registered courses with no
    // usable section, kept OUT of the shortlist (counted in every credit figure, never placed).
    converted: null,
    loadOnly: [],
    pickTab: 'avail',  // phones: which picker panel shows (avail | plan)
    hues: {},          // this student's course colours: code -> 1..HUES, kept while the plan changes
    rules: { ...DEFAULT_RULES },
    shownElig: null,   // the eligibility the recommendations on screen were loaded with
    defaults: { ...DEFAULT_RULES },
    focus: null,       // {kind, code}: where focus goes after the next redraw
    // The build loop. `build` is null until a reply is accepted, and again when another student
    // loads or a save lands: {options, shortlist, rules, at, madeAt, stale, ...}. A change to the
    // plan or the rules keeps it and sets `stale` ('changed'; 'old' after 30 minutes).
    build: null,
    selected: null,    // name of the option tab on screen; null = the Registered tab
    buildGen: 0,       // bumped whenever a reply in flight must no longer be believed
    inflight: 0,       // build requests not yet answered: the button waits for all of them
    applying: false,   // a save request is in flight
    fetchKeyboard: false, // Fetch had the keyboard when a load disabled it (see releaseFetch)
    maxDirty: false,   // the max-credits field was typed in since it last showed the applied value
    moreOpen: false,   // the "More options" disclosure
    detail: null,      // {code, name, credits, only}: the planned course whose section popover is open
    pick: null,        // the picker's own state (source, search, ticks, open rows); see newPick
    allCatalog: null,  // Map course key -> [section]: every course offered this term (source 4); null = not loaded
    allState: 'idle',  // idle | loading | ready | error
    allGen: 0,         // whole-term catalogue requests: only the newest may write
    altShown: null,    // what the week drew as dashed blocks last (see syncAlt)
    whyOpen: false,    // the "Why these options" disclosure
    gradWhy: false,    // the "Course-level reasons" disclosure of the projection band
  };
  const STALE_AFTER_MS = 30 * 60 * 1000;

  /* ── Small helpers ─────────────────────────────────────────────────────── */
  function el(tag, cls, ...kids) {
    const node = document.createElement(tag);
    if (cls) node.className = cls;
    for (const kid of kids) {
      if (kid === null || kid === undefined || kid === false) continue;
      node.append(typeof kid === 'number' ? String(kid) : kid);
    }
    return node;
  }
  // Appending null to a node writes the word "null" on the page. Only `el()` skips empty children,
  // so optional children handed straight to a node's append or replaceChildren go through this.
  const present = (...list) => list.filter((kid) => kid !== null && kid !== undefined && kid !== false);
  function bdi(text) {
    const node = document.createElement('bdi');
    node.dir = 'ltr';
    node.textContent = String(text);
    return node;
  }
  // A name may be Arabic or Latin: isolate it and let its own first letter set the direction.
  function isolate(text) {
    const node = document.createElement('bdi');
    node.textContent = String(text);
    return node;
  }
  function svg(parts, size) {
    const ns = 'http://www.w3.org/2000/svg';
    const root = document.createElementNS(ns, 'svg');
    root.setAttribute('viewBox', '0 0 24 24');
    root.setAttribute('width', String(size || 16));
    root.setAttribute('height', String(size || 16));
    root.setAttribute('fill', 'none');
    root.setAttribute('stroke', 'currentColor');
    root.setAttribute('stroke-width', '1.75');
    root.setAttribute('stroke-linecap', 'round');
    root.setAttribute('stroke-linejoin', 'round');
    root.setAttribute('aria-hidden', 'true');
    for (const [tag, attrs] of parts) {
      const node = document.createElementNS(ns, tag);
      for (const [name, value] of Object.entries(attrs)) node.setAttribute(name, value);
      root.append(node);
    }
    return root;
  }
  const ICONS = {
    plus: [['path', { d: 'M12 5v14M5 12h14' }]],
    x: [['path', { d: 'M6 6l12 12M18 6L6 18' }]],
    chev: [['path', { d: 'M6 9l6 6 6-6' }]],
    next: [['path', { d: 'M9 6l6 6-6 6' }]],
    pin: [['path', { d: 'M9 4h6l-1 6 3 3H7l3-3-1-6z' }], ['path', { d: 'M12 13v7' }]],
    warn: [['path', { d: 'M12 4l9 16H3z' }], ['path', { d: 'M12 10v4.5M12 17.2v.3' }]],
  };
  const norm = (code) => String(code || '').replace(/\s+/g, '').toUpperCase();
  const finitePositive = (value) => {
    if (value === null || value === undefined || value === '') return null;
    const n = Number(value);
    return Number.isFinite(n) && n > 0 ? n : null;
  };
  const finiteNonNegative = (value) => {
    if (value === null || value === undefined || value === '') return null;
    const n = Number(value);
    return Number.isFinite(n) && n >= 0 ? n : null;
  };
  function toMins(value) {
    if (value === null || value === undefined) return null;
    const m = /^(\d{1,2}):(\d{2})/.exec(String(value).trim());
    if (!m) return null;
    const h = Number(m[1]);
    const mi = Number(m[2]);
    return h > 23 || mi > 59 ? null : h * 60 + mi;
  }
  const hhmm = (mins) => `${String(Math.floor(mins / 60)).padStart(2, '0')}:${String(mins % 60).padStart(2, '0')}`;
  const normDay = (value) => {
    const v = String(value || '').trim();
    return DAY_ALIASES[v.toUpperCase()] || DAY_ALIASES[v] || null;
  };
  // A section's meetings, one group per distinct start and end: the days that share it (week order)
  // and the range, earliest first. A meeting with no usable time keeps its day in a group of its own.
  function meetingGroups(meetings) {
    const byTime = new Map();
    for (const m of meetings || []) {
      const st = toMins(m.start_time);
      const en = toMins(m.end_time);
      const range = st !== null && en !== null ? `${hhmm(st)}–${hhmm(en)}` : '';
      const day = normDay(m.day);
      if (!range && !day) continue;
      if (!byTime.has(range)) byTime.set(range, { range, start: range ? st : 1e9, days: [] });
      const group = byTime.get(range);
      if (day && !group.days.includes(day)) group.days.push(day);
    }
    const rank = (day) => DAY_ORDER.indexOf(day);
    for (const group of byTime.values()) group.days.sort((a, b) => rank(a) - rank(b));
    return [...byTime.values()].sort((a, b) => a.start - b.start || rank(a.days[0]) - rank(b.days[0]));
  }
  // "Sun 08:00–09:15 · Tue 10:00–11:15", and one group "Mon, Wed 10:00–11:15", in the words of the
  // shared week (PlanWeek.when, which leaves out a class without an hour).
  function whenNodes(meetings) {
    const parts = [];
    meetingGroups(meetings).forEach((group, i) => {
      if (i) parts.push(' · ');
      const days = group.days.map((d) => DAY_SHORT[d]).join(T.comma);
      parts.push(window.PlanWeek.time(days, group.range));
    });
    return parts;
  }
  const programmesOf = (section) => [...new Set(((section && section.programs) || []).map((p) => String(p).trim()).filter(Boolean))];
  function courseKeyOf(row) {
    const key = norm(row && row.course_key);
    if (key) return key;
    const code = norm(row && row.course_code);
    const num = norm(row && row.course_number);
    return code && num && code !== num ? `${code}${num}` : code || num;
  }
  function sectionCapacity(section) {
    const max = finiteNonNegative(section && section.available_capacity);
    const taken = finiteNonNegative(section && section.registered_count);
    if (max === null || taken === null) return { known: false, full: false, remaining: null };
    const remaining = Math.max(0, max - taken);
    return { known: true, full: remaining === 0, remaining };
  }
  // 1 to SEAT_WARNING seats left. An unknown capacity is never a warning, and a full one is not "few".
  const fewSeats = (cap) => cap.known && cap.remaining >= 1 && cap.remaining <= SEAT_WARNING;
  // A duration never breaks across two lines ("1 س 45 د" stays together).
  function nb(text) {
    const node = document.createElement('span');
    node.className = 'plb-nb';
    node.textContent = String(text);
    return node;
  }
  function findSection(tsid) {
    if (tsid === null || tsid === undefined) return null;
    for (const map of [state.catalog, state.allCatalog]) {
      if (!map) continue;
      for (const list of map.values()) {
        for (const section of list) if (String(section.term_section_id) === String(tsid)) return section;
      }
    }
    return null;
  }
  function durationText(mins) {
    if (mins < 60) return T.minutes(mins);
    return T.hoursMinutes(Math.floor(mins / 60), mins % 60);
  }

  /* ── Course names: one helper decides what the board calls a course ──────── */
  // Two names reach the board. The curriculum's (English): the plan's rows, the recommendations,
  // and the items made from them. The registrar's section name (Arabic): the registered rows and
  // the sections of the catalogue. Shown side by side they mixed languages in one list, so every
  // name on the board (Your plan, Available, at a glance, the popover, the week's labels) comes
  // from here: an English screen shows the curriculum name when it is known, else the section
  // name; an Arabic screen the section name when it is known, else the curriculum name. A "name"
  // that is only the course's code is not a name.
  const NAMES = { refs: null, curriculum: new Map(), section: new Map() };
  function nameMaps() {
    const refs = [state.planCourses, state.recs, state.baseline, state.catalog, state.allCatalog];
    if (NAMES.refs && refs.every((ref, i) => ref === NAMES.refs[i])) return NAMES;
    const curriculum = new Map();
    const section = new Map();
    const put = (map, code, name) => {
      const key = norm(code).split('::')[0];
      const text = String(name || '').trim();
      if (key && text && norm(text) !== key && !map.has(key)) map.set(key, text);
    };
    for (const course of state.planCourses || []) put(curriculum, course.code, course.name);
    for (const rec of state.recs) put(curriculum, rec.course_code, rec.course_name);
    for (const row of state.baseline) put(section, courseKeyOf(row), row.course_name);
    for (const map of [state.catalog, state.allCatalog]) {
      if (!map) continue;
      for (const [key, list] of map) for (const sec of list) put(section, key, sec.course_name);
    }
    Object.assign(NAMES, { refs, curriculum, section });
    return NAMES;
  }
  function courseName(code, fallback) {
    const maps = nameMaps();
    const key = norm(code).split('::')[0];
    const curriculum = maps.curriculum.get(key) || '';
    const section = maps.section.get(key) || '';
    return courseDisplayName((IS_AR ? section || curriculum : curriculum || section) || String(fallback || '').trim());
  }
  // A person's name that the registrar has in capitals, as the pages write it (readable_names.py).
  function personName(name) {
    const text = String(name || '').replace(/\s+/g, ' ').trim();
    if (!/[A-Z]/.test(text) || text !== text.toUpperCase()) return text;
    return text.replace(/[A-Z]+(?:['\u2019][A-Z]+)*/g, (part) => part[0] + part.slice(1).toLowerCase());
  }
  // The name node of a list row: an isolated name, or nothing.
  const nameNode = (cls, code, fallback) => {
    const name = courseName(code, fallback);
    return el('span', cls, name ? isolate(name) : '');
  };

  /* ── The one status line ───────────────────────────────────────────────── */
  // A line that says something: its words in one piece (the line itself is a row), and its tone.
  const TONES = { error: 'critical', warn: 'warning', ok: 'done' };
  function sayIn(line, kind, parts) {
    line.dataset.kind = kind || '';
    if (TONES[kind]) line.dataset.tone = TONES[kind];
    else delete line.dataset.tone;
    line.replaceChildren(...(parts.length ? [el('span', 'page-note-words', ...parts)] : []));
  }
  // A conversion of the registered courses is said once, in front of the change that made it
  // (convertRegistered sets this; the next message carries it).
  let convLead = false;
  function setStatus(kind, ...parts) {
    const lead = convLead && parts.length ? [T.convLead] : [];
    convLead = false;
    sayIn($('plbStatus'), kind, [...lead, ...parts]);
  }

  /* ── Rules ─────────────────────────────────────────────────────────────── */
  function changedRuleKeys() {
    return Object.keys(DEFAULT_RULES).filter((key) => state.rules[key] !== state.defaults[key]);
  }
  function renderRules() {
    const r = state.rules;
    // The controls on the board show the rules in force.
    $('plbProgOnly').checked = r.programOnly;
    $('plbProgAny').checked = !r.programOnly;
    $('plbFullIn').checked = r.allowFull;
    $('plbSwapIn').checked = r.swap;
    $('plbRegKeep').checked = r.mode === 'keep';
    $('plbRegIgnore').checked = r.mode === 'ignore';
    $('plbEligStrict').checked = r.eligibility === 'strict';
    $('plbEligRelaxed').checked = r.eligibility === 'relaxed';
    const field = $('plbMaxIn');
    if (!state.maxDirty) {
      field.value = r.maxCredits === null ? '' : String(r.maxCredits);
      field.removeAttribute('aria-invalid');
      $('plbMaxInErr').hidden = true;
      $('plbMaxInErr').textContent = '';
    }
    const changed = changedRuleKeys().length;
    // The number on the closed button; the panel's foot says it in words.
    $('plbRulesCount').textContent = changed ? String(changed) : '';
    $('plbRulesChanged').hidden = changed === 0;
    $('plbRulesChanged').textContent = changed ? T.rulesChanged(changed) : '';
    $('plbRulesUsual').hidden = changed !== 0;
  }
  const regulatoryMax = () => (state.student && finitePositive(state.student.regulatory_max_credits)) || 99;
  // Max credits as typed: '' is "not set" (null); a whole number from 1 to the regulatory maximum;
  // anything else is refused.
  function parseMaxCredits(raw) {
    // Arabic-Indic and Persian digits are read as the digits they are.
    const text = raw.trim().replace(/[\u0660-\u0669\u06F0-\u06F9]/g, (c) => String(c.charCodeAt(0) & 15))
      // Leading zeros are not part of the number ("018" is 18).
      .replace(/^0+(?=\d)/, '');
    if (text === '') return { ok: true, value: null };
    const ceiling = regulatoryMax();
    const value = /^\d{1,2}$/.test(text) ? Number(text) : NaN;
    if (!Number.isInteger(value) || value < 1 || value > ceiling) return { ok: false, ceiling };
    return { ok: true, value };
  }

  // What a change of rules does, whichever control made it. `quiet`: the caller redraws the
  // courses itself, once (a conversion of the registered courses).
  function commitRules(next, quiet) {
    const before = { ...state.rules };
    closeEligConfirm(false);
    state.rules = next;
    renderRules();
    // Options built under other rules are not options for these: they stay, marked out of date.
    // The swaps come with every build, so that rule only shows them or hides them.
    if (Object.keys(DEFAULT_RULES).some((key) => key !== 'swap' && state.rules[key] !== before[key])) planChanged();
    renderSwaps();
    // The other rules apply at once, whatever happens to the reload below.
    if (!quiet) renderCourses();
    if (state.ctx && state.rules.mode !== before.mode) renderWeek();
    if (state.ctx && (state.rules.programOnly !== before.programOnly || state.rules.mode !== before.mode)) {
      loadCatalog(state.gen);
    }
    // The recommendations depend on eligibility: reload them, as the current page does. If no reload
    // lands, loadStudent puts back the eligibility the page was loaded with.
    if (state.ctx && state.rules.eligibility !== before.eligibility) loadStudent({ reuse: true });
  }
  // A switch on the board.
  function changeRuleInPlace(key, value) {
    if (state.rules[key] === value) return;
    // Keep and Ignore move the registered courses: Ignore makes them rows of the plan (the same
    // conversion as a change to one of them), Keep drops those rows again (and asks first when
    // any of them was changed).
    if (key === 'mode' && state.ctx) {
      if (value === 'ignore') {
        closeEligConfirm(false);
        convertRegistered();
        renderCourses();
        renderActions();
        // Said only when there were registered courses to make editable.
        if (state.converted) setStatus('ok', T.convManual);
      } else requestBackToKeep('switch');
      return;
    }
    // The reload clears the plan back to the registered courses: when the adviser has added
    // courses or changed a registered one, an inline confirm says so and asks. The switch keeps
    // showing the rule in force until "Change and clear".
    if (key === 'eligibility' && state.ctx && isDirty()) {
      renderRules();
      openEligConfirm('elig', value);
      return;
    }
    closeEligConfirm(false);
    commitRules({ ...state.rules, [key]: value });
  }
  // The one confirm of the rules. `confirmKind`: what it asks about ('elig': a reload of the
  // recommendations; 'mode': Back to Keep with changes; 'both': Reset, which does the two).
  // `eligPending`: the eligibility asked about; `eligReset`: the question came from "Reset", so Go
  // puts back every usual rule, not only the eligibility. Null/false while it is closed.
  let eligPending = null;
  let eligReset = false;
  let confirmKind = null;
  // The template's own words (the eligibility question), kept for when it asks that again.
  let eligWords = null;
  // Escape closes the confirm wherever the keyboard is while it is open.
  function eligEscape(event) {
    if (event.key !== 'Escape' || event.defaultPrevented) return;
    event.preventDefault();
    closeEligConfirm(true);
  }
  function openEligConfirm(kind, value, reset) {
    // One question at a time: the notice bar's own Back to Keep question closes.
    closeConvAsk(false);
    if (!eligWords) {
      eligWords = { text: $('plbEligConfirmText').textContent, go: $('plbEligGo').textContent, keep: $('plbEligKeep').textContent };
    }
    confirmKind = kind;
    eligPending = value;
    eligReset = !!reset;
    const n = changesCount();
    let words = eligWords;
    if (kind === 'mode') words = { text: T.askMode(n), go: T.askModeGo, keep: T.askModeKeep };
    else if (kind === 'both') words = { text: T.askBoth(n), go: T.askBothGo, keep: T.askKeepCurrent };
    else if (state.converted) words = { ...eligWords, text: T.askEligConverted };
    $('plbEligConfirmText').textContent = words.text;
    $('plbEligGo').textContent = words.go;
    $('plbEligKeep').textContent = words.keep;
    $('plbEligConfirm').dataset.kind = kind;
    $('plbEligConfirm').hidden = false;
    document.addEventListener('keydown', eligEscape);
    $('plbEligGo').focus();
  }
  // `focusBack`: the keyboard returns to the switch asked about (Keep or Escape). Any other change
  // closes the confirm and leaves the keyboard where it is.
  function closeEligConfirm(focusBack) {
    const box = $('plbEligConfirm');
    if (box.hidden) return;
    const kind = confirmKind;
    box.hidden = true;
    eligPending = null;
    eligReset = false;
    confirmKind = null;
    document.removeEventListener('keydown', eligEscape);
    if (focusBack) {
      const on = document.querySelector(kind === 'mode' ? 'input[name="plbRegIn"]:checked' : 'input[name="plbEligIn"]:checked');
      if (on) on.focus();
    }
  }
  function goEligConfirm() {
    const kind = confirmKind;
    if (!kind) return;
    const value = eligPending;
    const reset = eligReset;
    const wasInside = $('plbEligConfirm').contains(document.activeElement);
    closeEligConfirm(false);
    if (kind === 'mode') {
      backToKeep(true);
      if (reset) commitRules({ ...state.defaults });
      return;
    }
    // The reload ends in Keep with the registered courses as registered (loadStudent), and only
    // once it lands: a reload that fails leaves the plan as it was. Reset puts back Keep itself,
    // so it drops an edited plan at once.
    if (reset && state.converted) backToKeep(false);
    commitRules(reset ? { ...state.defaults } : { ...state.rules, eligibility: value });
    if (wasInside) {
      const on = document.querySelector('input[name="plbEligIn"]:checked');
      if (on) on.focus();
    }
  }
  // "Reset": back to the usual rules, Keep among them. Putting back another eligibility reloads the
  // student, which clears what the adviser added or changed, so then it asks first, as the switch
  // does; going back to Keep with changes to the registered courses asks the same as Back to Keep.
  function resetRules() {
    const reload = state.ctx && state.defaults.eligibility !== state.rules.eligibility;
    const changes = state.converted ? changesCount() : 0;
    if (reload && isDirty()) {
      openEligConfirm(changes ? 'both' : 'elig', state.defaults.eligibility, true);
      return;
    }
    if (changes) {
      renderRules();
      openEligConfirm('mode', null, true);
      return;
    }
    closeEligConfirm(false);
    if (state.converted) backToKeep(false);
    commitRules({ ...state.defaults });
  }
  function commitMaxInPlace() {
    const field = $('plbMaxIn');
    const max = parseMaxCredits(field.value);
    const err = $('plbMaxInErr');
    if (!max.ok) {
      err.textContent = T.maxError(max.ceiling);
      err.hidden = false;
      field.setAttribute('aria-invalid', 'true');
      return;
    }
    field.removeAttribute('aria-invalid');
    err.hidden = true;
    err.textContent = '';
    if (max.value !== state.rules.maxCredits) commitRules({ ...state.rules, maxCredits: max.value });
    // What was applied is what the field says ("018" becomes "18").
    field.value = max.value === null ? '' : String(max.value);
    state.maxDirty = false;
  }

  /* ── Student ───────────────────────────────────────────────────────────── */
  // The bar shows the term as one button; Year and Semester sit behind it.
  function renderTermBtn() {
    const year = $('plbYear').value.trim() || '—';
    const term = $('plbTerm').value;
    $('plbTermBtn').replaceChildren(el('span', '', ...T.termButton(year, term)), svg(ICONS.chev, 14));
  }
  function setTermPop(open, focusBack) {
    $('plbTermPop').hidden = !open;
    $('plbTermBtn').setAttribute('aria-expanded', String(open));
    if (open) $('plbYear').focus();
    else if (focusBack) $('plbTermBtn').focus();
  }
  function renderContextChip() {
    const chip = $('plbContext');
    if (!state.ctx) { chip.hidden = true; return; }
    chip.replaceChildren(bdi(`${state.ctx.studentId} · ${state.ctx.year}/${state.ctx.term}`));
    chip.hidden = false;
  }
  // One row of the student's facts: what it is and its value.
  const factRow = (name, ...value) => el('div', 'plb-sf', el('dt', '', name), el('dd', '', ...value));
  // Plan credits passed over the plan's total, from the plan reply; null while it is loading or failed.
  function planProgress() {
    return state.planState === 'ready' && state.planCredits && state.planCredits.total > 0 ? state.planCredits : null;
  }
  // Who the page is about: the name, the program and the average in the bar, the rest at the end
  // of the panel beside the week.
  function renderStudent() {
    const host = $('plbStudent');
    const st = state.student;
    const program = $('plbProgram');
    const average = $('plbGpa');
    if (!st) {
      $('plbWho').textContent = T.pageName;
      program.hidden = true;
      average.hidden = true;
      host.replaceChildren();
      return;
    }
    const gpa = finiteNonNegative(st.gpa);
    $('plbWho').replaceChildren(st.name ? isolate(personName(st.name)) : T.unnamed);
    program.replaceChildren(bdi(st.program || ''));
    program.hidden = !st.program;
    average.replaceChildren(`${T.gpa} `, bdi(gpa === null ? '' : gpa.toFixed(2)));
    average.hidden = gpa === null;
    const advisor = personName(st.advisor_name);
    const progress = planProgress();
    host.replaceChildren(
      factRow(T.bandProgress, progress ? T.loadOf(progress.done, progress.total) : T.unknown),
      ...(advisor ? [factRow(T.advisor, isolate(advisor))] : []),
    );
  }

  /* ── The registered week: model, tab facts and grid ────────────────────── */
  // The registrar's own sources (core/services/timetable_snapshots.py REGISTRAR_SOURCES): a row of
  // any other source is a forecast (an expected plan, or sections saved from this page).
  const REGISTRAR_SOURCES = new Set(['scraper_timetable', 'fallback_studying']);
  function registeredCourses() {
    const seen = new Map();
    for (const row of state.baseline) {
      const key = `${courseKeyOf(row)}|${String(row.section || '').trim()}`;
      if (!courseKeyOf(row)) continue;
      if (!seen.has(key)) {
        seen.set(key, {
          key: courseKeyOf(row),
          code: String(row.course_code || row.course_key || ''),
          name: String(row.course_name || ''),
          section: String(row.section || '').trim(),
          credits: finiteNonNegative(row.credits),
          timed: false,
          // For the rows of Your plan: the section the student holds, whether a build can place it
          // (every meeting has a day and a start before its end), and who says so.
          tsid: null,
          complete: true,
          fallback: false,
          registrar: false,
        });
      }
      const entry = seen.get(key);
      if (entry.credits === null) entry.credits = finiteNonNegative(row.credits);
      const st = toMins(row.start_time);
      const en = toMins(row.end_time);
      if (normDay(row.day) && st !== null && en !== null) entry.timed = true;
      if (!(normDay(row.day) && st !== null && en !== null && en > st)) entry.complete = false;
      if (entry.tsid === null && row.term_section_id) entry.tsid = row.term_section_id;
      const source = String(row.source || '').trim().toLowerCase();
      if (source === 'fallback_studying' || !row.term_section_id) entry.fallback = true;
      if (REGISTRAR_SOURCES.has(source)) entry.registrar = true;
    }
    return [...seen.values()].map((entry) => ({ ...entry, complete: entry.complete && entry.tsid !== null }));
  }
  // Registered rows the registrar's timetable took from a fallback mapping: how many sections.
  function fallbackRows() {
    const keys = new Set();
    for (const row of state.baseline) {
      if (!String(row.source || '').toLowerCase().includes('fallback')) continue;
      keys.add(String(row.term_section_id || `${courseKeyOf(row)}|${row.section || ''}`));
    }
    return keys.size;
  }
  // When a class is and whether it is online, which the server says; null without a usable time.
  function timeOf(row) {
    const day = normDay(row.day);
    const st = toMins(row.start_time);
    const en = toMins(row.end_time);
    return !day || st === null || en === null || en <= st ? null : { day, st, en, online: row.online === true };
  }
  function registeredMeetings() {
    const meetings = [];
    for (const row of state.baseline) {
      const time = timeOf(row);
      if (!time) continue;
      meetings.push({
        ...time,
        code: String(row.course_code || row.course_key || ''),
        name: String(row.course_name || ''),
        section: String(row.section || '').trim(),
        key: courseKeyOf(row),
        kind: 'reg',
      });
    }
    return meetings;
  }
  // What an option does to a course. Of an edited plan: the section the student holds, another
  // section than that, or a course they do not hold.
  function markOf(mapping) {
    if (state.build.rules.mode !== 'ignore') return 'new';
    const held = state.build.registered || [];
    if (held.some((c) => String(c.tsid) === String(mapping.term_section_id))) return 'same';
    const keys = [courseKeyOf(mapping), norm(mapping.course_code)];
    return held.some((c) => c.complete && keys.includes(norm(c.key))) ? 'chg' : 'new';
  }
  // The meetings an option's mappings add; a mapping with no usable time adds nothing.
  function optionMeetings(opt) {
    const meetings = [];
    for (const mapping of opt.mappings || []) {
      const key = courseKeyOf(mapping);
      const mark = markOf(mapping);
      // Its item in the plan, if it is still there: what opens its panel from the week.
      const planned = state.shortlist.find((c) => norm(c.course_code) === norm(key));
      for (const time of (mapping.meetings || []).map(timeOf).filter(Boolean)) {
        meetings.push({
          ...time,
          code: shownCode(key || String(mapping.course_code || '')),
          name: planned ? planned.course_name : '',
          section: String(mapping.section || '').trim(),
          key,
          kind: 'new',
          mark,
          planned: Boolean(planned),
        });
      }
    }
    return meetings;
  }
  // What the student's week holds under an option: the registered classes (unless this build
  // ignored them) and the option's own, a planned class marked when it overlaps a registered one.
  function weekMeetings(opt) {
    const keepRegistered = !opt || state.build.rules.mode === 'keep';
    const reg = keepRegistered ? registeredMeetings() : [];
    const added = opt ? optionMeetings(opt) : [];
    for (const m of added) {
      for (const r of reg) {
        if (r.day === m.day && m.st < r.en && r.st < m.en) { m.clash = true; r.clash = true; }
      }
    }
    return [...reg, ...added];
  }
  // What a week comes to. An online class takes no day on campus, is not when the day ends and is
  // not waited for, as on the student's own pages; the day that has one is not a free day either.
  function weekModel(meetings) {
    const campus = meetings.filter((m) => !m.online).sort((a, b) => a.st - b.st || a.en - b.en);
    // The longest wait between two classes on one day.
    let longestGap = 0;
    const reach = {};
    for (const m of campus) {
      if (m.st > reach[m.day]) longestGap = Math.max(longestGap, m.st - reach[m.day]);
      reach[m.day] = Math.max(reach[m.day] || 0, m.en);
    }
    return {
      meetings, campus, longestGap,
      lastEnd: campus.length ? Math.max(...campus.map((m) => m.en)) : null,
      campusDays: Object.keys(reach).length,
      freeDays: ACADEMIC_DAYS.filter((day) => !meetings.some((m) => m.day === day)),
    };
  }
  // The three lines a tab shows about a week: how many days, which day is free, when it ends.
  function factsOf(model) {
    if (!model.meetings.length) return { first: T.noTimedClasses, second: [] };
    let free;
    if (model.freeDays.length === 0) free = T.noFreeDay;
    else if (model.freeDays.length === 1) free = T.freeOne(DAY_SHORT[model.freeDays[0]]);
    else free = T.freeDays(model.freeDays.length);
    if (!model.campusDays) return { first: `${T.onlineOnly} · ${free}`, second: [] };
    return {
      first: `${T.dayWord(model.campusDays)} · ${free}`,
      second: [
        `${T.ends} `, bdi(hhmm(model.lastEnd)), ' · ',
        ...(model.longestGap > 0 ? [`${T.gap} `, nb(durationText(model.longestGap))] : [T.noGap]),
      ],
    };
  }
  function renderTab(model) {
    const credits = registeredCredits();
    $('plbTabCredits').textContent = credits === null || !state.ctx ? '' : T.credits(credits);
    const facts1 = $('plbTabFacts1');
    const facts2 = $('plbTabFacts2');
    if (!state.ctx) { facts1.textContent = '—'; facts2.textContent = ''; return; }
    const facts = factsOf(model);
    const projection = projectionOf();
    const terms = projection ? termsNode(projection.baseline) : null;
    facts1.replaceChildren(...present(terms, terms ? ' · ' : null, facts.first));
    facts2.replaceChildren(...facts.second);
  }
  // One colour per course (planned and registered), given the first time the course appears for
  // this student and kept while other courses come and go; a hue freed by a removed course goes to
  // a NEW course only. Ten hues (--c1 to --c10): past ten courses the least-used hue is shared.
  const HUES = 10;
  function planKeys() {
    const keys = state.shortlist.map((c) => norm(c.course_code));
    for (const c of registeredCourses()) if (c.key && !keys.includes(norm(c.key))) keys.push(norm(c.key));
    if (state.build) for (const c of state.build.shortlist) if (!keys.includes(norm(c.course_code))) keys.push(norm(c.course_code));
    return keys;
  }
  function hueOf(code) {
    const key = norm(code);
    const keys = planKeys();
    if (!keys.includes(key)) return 0;
    for (const k of Object.keys(state.hues)) if (!keys.includes(k)) delete state.hues[k];
    if (!state.hues[key]) {
      // The first free hue; when all ten are taken, the one fewest courses share (the lowest of
      // those), never a count-based guess that can land on the most-used one.
      const uses = new Array(HUES + 1).fill(0);
      for (const hue of Object.values(state.hues)) if (hue >= 1 && hue <= HUES) uses[hue] += 1;
      let pick = 1;
      for (let hue = 2; hue <= HUES; hue += 1) if (uses[hue] < uses[pick]) pick = hue;
      state.hues[key] = pick;
    }
    return state.hues[key];
  }
  const swatch = (code) => window.PlanWeek.swatch(hueOf(code));

  // While the panel of a course in the plan is open, each ticked section of it that the week does not
  // already draw solid is drawn dashed (an alternative). A list of its own: it is never part of a
  // week's facts, a day's count, an option's name or the order of the tabs.
  function altMeetings(opt) {
    const d = state.detail;
    if (!d || !state.ctx) return [];
    const item = state.shortlist.find((c) => norm(c.course_code) === d.code);
    if (!item) return [];
    const used = opt ? mappingFor(opt, item.course_code) : null;
    const usedId = used ? String(used.term_section_id) : null;
    const out = [];
    for (const pin of pinsOf(item)) {
      const id = String(pin.term_section_id);
      if (id === usedId) continue;
      const section = findSection(id);
      if (!section) continue;
      for (const time of (section.meetings || []).map(timeOf).filter(Boolean)) {
        out.push({ ...time, code: shownCode(item.course_code), key: d.code, section: String(section.section || pinLabel(pin)).trim() });
      }
    }
    return out;
  }
  const altSignature = (opt, list) => `${opt ? opt.name : ''}|${list.map((m) => `${m.key}:${m.section}:${m.day}:${m.st}:${m.en}`).join(',')}`;
  // The week is drawn again only when what the open panel adds to it changed.
  function syncAlt() {
    if (!state.ctx) return;
    const opt = currentOption();
    if (altSignature(opt, altMeetings(opt)) !== state.altShown) renderWeek();
  }
  // A class as plan-week.js draws it, with the mark that says what the timetable does to its course.
  const drawn = (m, kind) => ({
    code: m.code, key: m.key, name: courseName(m.key, m.name), section: m.section,
    day: m.day, start: hhmm(m.st), end: hhmm(m.en), online: m.online, hue: hueOf(m.key), kind,
    planned: m.planned,
  });
  // A planned class opens its course's panel; a registered one is no button.
  const pressOf = (item) => (item.planned ? {
    label: `${item.code}${item.name ? ` ${item.name}` : ''}, ${T.detailsWord}`,
    'data-act': 'week-open', 'aria-controls': 'plbPop',
  } : null);
  // The registered week and every option start together: choosing a tab moves no hour.
  const weeksOpen = (registered) => window.PlanWeek.opens(
    [...registered, ...(state.build ? state.build.options.flatMap(optionMeetings) : [])].map((m) => drawn(m)),
  );
  // A week in `host` with its notes under it: this page's one way to plan-week.js.
  function drawWeek(host, classes, notes, { press, opens } = {}) {
    if (!classes.length) { host.replaceChildren(el('p', 'empty-state', T.noClassesAtAll), ...notes); return; }
    const week = el('div');
    host.replaceChildren(week, ...notes);
    window.PlanWeek.render(week, classes, { language: LANG, press, opens });
  }
  const weekNote = (...words) => el('p', 'wk-note plb-note', el('span', '', ...words));
  // The courses the registrar gives no times for. One entry per course (CODE::NAME, never the bare
  // code); a code two courses share is told apart by the name.
  function untimedNote() {
    const rows = [...new Map(registeredCourses().filter((c) => !c.timed).map((c) => [`${c.code}::${c.name}`, c])).values()];
    const shared = new Set(rows.map((c) => c.code).filter((code, i, all) => all.indexOf(code) !== i));
    const said = rows.map((c) => (shared.has(c.code) && c.name ? `${c.code} ${c.name}` : c.code));
    return said.length ? weekNote(...T.untimed(said)) : null;
  }
  function renderWeek() {
    const host = $('plbWeek');
    const registered = registeredMeetings();
    renderTab(weekModel(registered));
    const opt = currentOption();
    const alts = altMeetings(opt);
    state.altShown = altSignature(opt, alts);
    const meetings = opt ? weekMeetings(opt) : registered;
    // Among the classes of an option a registered one that the build kept has a lock. On the
    // Registered tab they are all registered, and none has a mark.
    const kept = opt && state.build.rules.mode === 'keep' ? 'own' : null;
    const classes = [...meetings.map((m) => drawn(m, m.mark || kept)), ...alts.map((m) => drawn(m, 'alt'))];
    $('plbLegend').replaceChildren(...window.PlanWeek.key(T.marks, LANG, classes));
    $('plbKeyBtn').hidden = !$('plbLegend').childElementCount;
    const name = $('plbWeekName');
    if (opt) {
      const said = optionNames().get(opt.name);
      name.replaceChildren(...T.optionName(opt.name), ...(said ? [' · ', said] : []));
    } else name.textContent = T.registered;
    $('plbWeekPanel').setAttribute('aria-labelledby', opt ? tabId(opt.name) : 'plbTabRegistered');
    renderGlance();
    if (!state.ctx) { host.replaceChildren(); return; }
    const showRegistered = !opt || state.build.rules.mode === 'keep';
    const partial = showRegistered ? fallbackRows() : 0;
    const clashes = meetings.filter((m) => m.kind === 'new' && m.clash).length;
    const notes = [
      showRegistered ? untimedNote() : null,
      partial ? weekNote(T.mappingPartial(partial)) : null,
      clashes ? weekNote(T.clashNote(clashes)) : null,
    ].filter(Boolean);
    drawWeek(host, classes, notes, { press: opt ? pressOf : null, opens: weeksOpen(registered) });
    markOpenBlocks();
  }
  // While a course's panel is open its blocks in the week are marked.
  function markOpenBlocks() {
    const open = state.detail ? state.detail.code : null;
    for (const block of document.querySelectorAll('#plbWeek [data-act="week-open"]')) {
      const on = String(open !== null && norm(block.dataset.code) === open);
      block.dataset.open = on;
      block.setAttribute('aria-expanded', on);
    }
  }

  /* ── The options: tabs, their facts and the selected option ────────────── */
  const tabId = (name) => `plbTab_${String(name).replace(/[^A-Za-z0-9_-]/g, '_')}`;
  function currentOption() {
    if (!state.build || state.selected === null) return null;
    return state.build.options.find((o) => o.name === state.selected) || null;
  }
  // The mapping an option chose for a course of the plan, or null.
  function mappingFor(opt, code) {
    const want = norm(code);
    return (opt.mappings || []).find((m) => courseKeyOf(m) === want || norm(m.course_code) === want) || null;
  }
  // The plan's courses (as built) this option could not place.
  function unplacedFor(opt) {
    return state.build.shortlist.filter((item) => !mappingFor(opt, item.course_code));
  }
  function optionCredits(opt) {
    const added = (opt.mappings || []).reduce((sum, m) => {
      const item = state.build.shortlist.find((c) => norm(c.course_code) === courseKeyOf(m) || norm(c.course_code) === norm(m.course_code));
      return sum + (item ? Number(item.credits) || 0 : 0);
    }, 0);
    const held = (state.build.loadOnly || []).reduce((sum, r) => sum + (finitePositive(r.credits) || 0), 0);
    return added + (state.build.rules.mode === 'keep' ? registeredCredits() || 0 : held);
  }
  // WHAT AN OPTION CHANGES AGAINST THE REGISTRATION (a build of an edited plan), course by course,
  // by section id: the same section says nothing; another one "CS205 M1 › M3"; a registered
  // course the adviser removed "GS311 dropped"; one still Required-off in the plan that the build
  // left out "not placed"; a course the student does not hold "+IS482" (one they hold, added back
  // from Available, is not "+"). A load-only course is "dropped" only when it was removed. Each
  // change has the course's `key` and, where it has a place, the option's `m`. null when there is
  // nothing to compare with (a Keep build, or no registered course).
  function changesOf(opt) {
    const build = state.build;
    if (!build || build.rules.mode !== 'ignore' || !build.registered || !build.registered.length) return null;
    const out = [];
    const regKeys = new Set();
    for (const c of build.registered) {
      const key = norm(c.key);
      const code = shownCode(c.code || c.key);
      regKeys.add(key);
      if (!c.complete) {
        if (!(build.loadOnly || []).some((r) => norm(r.key) === key)) out.push({ kind: 'dropped', key, code });
        continue;
      }
      const m = mappingFor(opt, key);
      if (m) {
        if (String(m.term_section_id) !== String(c.tsid)) out.push({ kind: 'moved', key, code, m, from: c.section || '?', to: String(m.section || '').trim() || '?' });
      } else if (build.shortlist.some((it) => norm(it.course_code) === key)) out.push({ kind: 'notPlaced', key, code });
      else out.push({ kind: 'dropped', key, code });
    }
    for (const m of opt.mappings || []) {
      const key = courseKeyOf(m) || norm(m.course_code);
      if (!regKeys.has(key)) out.push({ kind: 'added', key, code: shownCode(key), m });
    }
    return out;
  }
  function changesNodes(list) {
    if (!list.length) return [T.chgNone];
    return list.flatMap((c, i) => [...(i ? [' · '] : []), ...T.chg[c.kind](c)]);
  }
  function optionIds(opt) {
    return (opt.mappings || []).map((m) => m.term_section_id).filter(Boolean);
  }
  // Different build methods often arrive at the same timetable: on real data six options were two.
  // One tab per distinct timetable (the same sections, the same courses left out). The first
  // option stands for the others and remembers them, so nothing the reply said is lost.
  function distinctOptions(options) {
    const seen = new Map();
    const out = [];
    // The key names everything that makes two options the same to an adviser: each course's
    // section (by id AND label, so a reply without ids cannot collide) at its times, and each
    // course left out WITH its reason, so no reason is ever dropped by a merge.
    const placed = (m) => `${courseKeyOf(m) || String(m.course_code || '')}#${m.term_section_id || ''}#${String(m.section || '').trim()}`
      + `@${(m.meetings || []).map((mm) => `${mm.day} ${mm.start_time}-${mm.end_time}`).sort().join('/')}`;
    const left = (u) => `${String(u.course_code || '')}:${String(u.reason_code || u.reason || '')}`;
    for (const opt of options) {
      const key = `${(opt.mappings || []).map(placed).sort().join(',')}|${(opt.unscheduled || []).map(left).sort().join(',')}`;
      // An option with nothing to save is a placeholder for a failure: never folded into another.
      const mergeable = optionIds(opt).length > 0;
      const first = mergeable ? seen.get(key) : null;
      if (first) { first.aliases.push({ name: String(opt.name), method: opt.method }); continue; }
      const kept = { ...opt, aliases: [], replyIndex: out.length };
      if (mergeable) seen.set(key, kept);
      out.push(kept);
    }
    return out;
  }
  // The fewest seats left in any section the option uses, when that is a warning; else null.
  function fewestSeats(opt) {
    let least = null;
    for (const mapping of opt.mappings || []) {
      const section = findSection(mapping.term_section_id);
      if (!section) continue;
      const cap = sectionCapacity(section);
      if (fewSeats(cap) && (least === null || cap.remaining < least)) least = cap.remaining;
    }
    return least;
  }
  const modelKey = (model) => JSON.stringify([model.campusDays, model.freeDays, model.lastEnd, model.longestGap]);
  const sectionKey = (m) => `${courseKeyOf(m) || norm(m.course_code)}|${String(m.section || '').trim()}`;
  // The sections an option does not share with every other option: "STAT301 F17".
  function sectionsApart(opt, options) {
    const others = options.filter((o) => o !== opt && (o.mappings || []).length).map((o) => new Set(o.mappings.map(sectionKey)));
    return (opt.mappings || []).filter((m) => others.some((set) => !set.has(sectionKey(m))))
      .map((m) => `${courseKeyOf(m) || norm(m.course_code)} ${String(m.section || '').trim()}`.trim());
  }
  // A few words for an option without a name: the first of these that is true of no other option,
  // its free day or when its last class ends; else how many of its sections are its own.
  function apartWords(opt, options) {
    const mine = modelOfOption(opt);
    const others = options.filter((o) => o !== opt).map(modelOfOption);
    const day = mine.campusDays ? mine.freeDays.find((d) => others.every((o) => !o.freeDays.includes(d))) : null;
    if (day) return [T.freeOne(DAY_FULL[day])];
    if (mine.campusDays && others.every((o) => o.lastEnd !== mine.lastEnd)) return [`${T.ends} `, bdi(hhmm(mine.lastEnd))];
    const own = sectionsApart(opt, options).length;
    return own ? [T.sectionsApart(own)] : null;
  }
  // A tab shows the option's name, or a few words that set it apart, and a sign where it leaves a
  // course out or a section is nearly full. What it comes to is in the panel beside the week, its
  // own sections are its tooltip, and a screen reader hears both here.
  function optionTab(opt, alike, ctx) {
    const facts = factsOf(weekModel(weekMeetings(opt)));
    const said = ctx.names.get(opt.name);
    const unplaced = unplacedFor(opt).length;
    const terms = termsNode(forecastFor(opt.name));
    const seats = fewestSeats(opt);
    const flags = [unplaced ? T.notScheduled(unplaced) : null, seats === null ? null : T.seatsLeft(seats)].filter(Boolean);
    const changes = changesOf(opt);
    const selected = state.selected === opt.name;
    const apart = said ? null : apartWords(opt, state.build.options);
    const own = sectionsApart(opt, state.build.options);
    // An option that stands for identical ones carries their names too: "A1 | B2 | C2".
    const also = (opt.aliases || []).map((a) => el('span', 'plb-tab-aka visually-hidden', ' | ', bdi(a.name)));
    const tab = el('button', `ux-tab plb-tab${selected ? ' active' : ''}`,
      el('span', 'plb-tab-n', bdi(opt.name), ...also, ...(said ? [' ', el('span', 'plb-tab-nm', said)] : []),
        ...(apart ? [' ', el('span', 'plb-tab-apart', ...apart)] : []),
        ...(ctx.showCredits ? [' ', el('span', 'plb-tab-cr visually-hidden', T.credits(optionCredits(opt)))] : [])),
      el('span', 'plb-tab-x visually-hidden', ...present(terms, terms ? ' · ' : null, facts.first)),
      ctx.suggested === opt.name
        ? el('span', 'plb-tab-x visually-hidden', el('span', '', ...facts.second), ' ', el('span', 'plb-sg', T.suggested))
        : el('span', 'plb-tab-x visually-hidden', ...facts.second),
      alike && own.length
        ? el('span', 'plb-tab-x plb-tab-diff visually-hidden', bdi(own.slice(0, 2).join(T.comma)), own.length > 2 ? ` +${own.length - 2}` : null) : null,
      flags.length ? el('span', 'plb-tab-warn', svg(ICONS.warn, 14), el('span', 'plb-tab-said', flags.join(' · '))) : null,
      changes ? el('span', 'plb-tab-x plb-tab-chg visually-hidden', T.chgLead, ...changesNodes(changes)) : null);
    tab.title = [own.join(T.comma), ...flags].filter(Boolean).join(' · ');
    tab.type = 'button';
    tab.id = tabId(opt.name);
    tab.dataset.opt = opt.name;
    tab.setAttribute('role', 'tab');
    tab.setAttribute('aria-selected', String(selected));
    tab.setAttribute('aria-controls', 'plbWeekPanel');
    tab.tabIndex = selected ? 0 : -1;
    return tab;
  }
  function moreNode(hidden, ctx) {
    const wrap = el('div', 'plb-more');
    wrap.id = 'plbMore';
    const button = el('button', 'btn btn-ghost plb-more-btn', T.moreOptions(hidden.length), svg(ICONS.chev, 14));
    button.type = 'button';
    button.id = 'plbMoreBtn';
    button.setAttribute('aria-expanded', String(state.moreOpen));
    button.setAttribute('aria-controls', 'plbMoreList');
    const list = el('div', 'ux-menu plb-more-list');
    list.id = 'plbMoreList';
    list.dataset.align = 'end';
    list.setAttribute('role', 'group');
    list.setAttribute('aria-label', T.moreLabel);
    list.hidden = !state.moreOpen;
    for (const opt of hidden) {
      const facts = factsOf(weekModel(weekMeetings(opt)));
      const terms = termsNode(forecastFor(opt.name));
      const said = ctx.names.get(opt.name);
      const item = el('button', 'ux-menu-item plb-more-item',
        el('span', '', bdi(opt.name), ...(said ? [' ', said] : []),
          ctx.suggested === opt.name ? ' · ' : null, ctx.suggested === opt.name ? el('b', 'plb-sg', T.suggested) : null),
        ' ',
        el('span', 'plb-more-x', ...present(
          ctx.showCredits ? `${T.credits(optionCredits(opt))} · ` : null, terms, terms ? ' · ' : null, facts.first,
        )));
      item.type = 'button';
      item.dataset.more = opt.name;
      list.append(item);
    }
    wrap.append(button, list);
    return wrap;
  }
  // The tabs stand in one line. The first three options are tabs, and so is one chosen from "More";
  // where the line has no room for all of them the last ones wait under "More", never the open one.
  function renderStrip() {
    const options = state.build ? state.build.options : [];
    const open = options.find((o) => o.name === state.selected);
    let shown = options.filter((o, i) => i < 3 || o === open);
    drawStrip(options, shown);
    const line = $('plbTabs');
    const over = () => line.scrollWidth > line.clientWidth + 1;
    // What a tab warns of stands there in words where there is room for them, else as its sign.
    line.classList.remove('plb-tight');
    line.classList.add('plb-signs');
    while (over() && shown.some((o) => o !== open)) {
      const last = shown.filter((o) => o !== open).pop();
      shown = shown.filter((o) => o !== last);
      drawStrip(options, shown);
    }
    // The one on screen has no room for its words in one line: a narrow phone gives it two.
    const tight = over();
    line.classList.toggle('plb-tight', tight);
    line.classList.remove('plb-signs');
    if (tight || over()) line.classList.add('plb-signs');
  }
  function drawStrip(options, shown) {
    const tabs = $('plbTabs');
    const strip = $('plbStrip');
    tabs.querySelectorAll('[data-opt]').forEach((n) => n.remove());
    strip.querySelectorAll('#plbMore').forEach((n) => n.remove());
    const registered = $('plbTabRegistered');
    registered.classList.toggle('active', state.selected === null);
    registered.setAttribute('aria-selected', String(state.selected === null));
    registered.tabIndex = state.selected === null ? 0 : -1;
    const hidden = options.filter((o) => !shown.includes(o));
    // Tabs whose facts are the same each say what sets them apart.
    const keys = shown.map((opt) => modelKey(weekModel(weekMeetings(opt))));
    const ctx = state.build
      ? { names: optionNames(), showCredits: creditsDiffer(), suggested: suggestedName() }
      : null;
    tabs.append(...shown.map((opt, i) => optionTab(opt, keys.filter((k) => k === keys[i]).length > 1, ctx)));
    if (state.build && state.build.stale) strip.dataset.stale = state.build.stale;
    else delete strip.dataset.stale;
    // "More" is a disclosure, not a tab: it sits beside the tab list, never inside it.
    if (hidden.length) tabs.after(moreNode(hidden, ctx));
    else state.moreOpen = false;
  }
  function selectTab(name, focus) {
    state.selected = name;
    state.moreOpen = false;
    renderStrip();
    renderWeek();
    renderCourses();
    renderActions();
    if (focus) {
      const tab = name === null ? $('plbTabRegistered') : $(tabId(name));
      if (tab) tab.focus();
    }
  }

  /* ── One order for the options, their names and the guidance ───────────── */
  const NEVER = Number.POSITIVE_INFINITY;
  const AFTERNOON_FROM = 13 * 60;       // a class that ends after 13:00 makes its day an afternoon
  const modelOfOption = (opt) => weekModel(weekMeetings(opt));
  // What the order looks at. A week with no timed class is the worst on every week key.
  function rankKeys(opt) {
    const model = modelOfOption(opt);
    const timed = model.meetings.length > 0;
    return {
      model,
      unplaced: unplacedFor(opt).length,
      days: timed ? model.campusDays : NEVER,
      // Nothing to come to campus for ends before any class does.
      end: timed ? model.lastEnd || 0 : NEVER,
      gap: timed ? model.longestGap : NEVER,
    };
  }
  // The keys of the order, in order: fewer courses left unscheduled; fewer projected terms; fewer
  // days on campus; an earlier last class; a shorter longest gap. Then the reply's own order.
  const ORDER_KEYS = ['unplaced', 'terms', 'days', 'end', 'gap'];
  // Every option's keys. The terms key takes part only when EVERY option has a complete forecast
  // (otherwise it is null for all of them): used for some pairs and skipped for others it would
  // not be an order at all (A before C on terms, B before A and C before B on days), and the
  // suggested option would depend on the order the reply happened to list them in.
  function orderKeys(options, withTerms) {
    const rows = withTerms ? options.map((opt) => forecastFor(opt.name)) : [];
    const byTerms = rows.length > 0 && rows.every(isComplete);
    return new Map(options.map((opt, i) => [opt, {
      ...rankKeys(opt),
      terms: byTerms ? rows[i].terms_including_planning_term : null,
    }]));
  }
  function rankOptions(options, withTerms) {
    const keys = orderKeys(options, withTerms);
    const before = (a, b) => {
      const ka = keys.get(a);
      const kb = keys.get(b);
      for (const key of ORDER_KEYS) if (ka[key] !== kb[key]) return ka[key] < kb[key];
      return a.replyIndex < b.replyIndex;
    };
    const out = [];
    for (const opt of options) {
      let at = out.length;
      while (at > 0 && before(opt, out[at - 1])) at -= 1;
      out.splice(at, 0, opt);
    }
    return out;
  }
  // The order as it stands now (with the forecast, once it is there). The tabs do not follow it.
  const rankedNow = () => (state.build ? rankOptions(state.build.options, projectionOf() !== null) : []);
  const suggestedName = () => (rankedNow()[0] || { name: null }).name;

  // A short name from the option's own week, in the order the tabs were laid out in. Several
  // options that read the same: the one with the most days on campus is renamed for its days, and
  // any that still collide, the later ones in the order, go without a name. A week with no class on
  // campus has none.
  function optionNames() {
    const names = new Map();
    const build = state.build;
    if (!build) return names;
    const rows = build.options.map((opt) => {
      const model = modelOfOption(opt);
      const afternoons = new Set(model.campus.filter((m) => m.en > AFTERNOON_FROM).map((m) => m.day)).size;
      let said = null;
      if (model.campusDays) said = afternoons ? T.optAfternoons(afternoons) : T.optMornings;
      return { opt, said, days: model.campusDays };
    });
    const groups = new Map();
    for (const row of rows) {
      if (row.said === null) continue;
      if (!groups.has(row.said)) groups.set(row.said, []);
      groups.get(row.said).push(row);
    }
    for (const group of groups.values()) {
      if (group.length < 2) continue;
      // "Lighter days" is true only of the one week that spreads the same kind of days over more
      // of them than any other in its group. Weeks with as many days each are not lighter than
      // one another: they keep the shared name, and the later ones lose it below.
      const most = Math.max(...group.map((row) => row.days));
      const widest = group.filter((row) => row.days === most);
      if (widest.length === 1) widest[0].said = T.optLighter(most);
    }
    const used = new Set();
    for (const row of rows) {
      if (row.said !== null && used.has(row.said)) row.said = null;
      if (row.said !== null) used.add(row.said);
      names.set(row.opt.name, row.said);
    }
    return names;
  }
  // Credits are said on a tab only when the options differ in them.
  function creditsDiffer() {
    return new Set(state.build.options.map(optionCredits)).size > 1;
  }

  // The sections an option uses that have 1 to SEAT_WARNING seats left, fewest first.
  function flaggedSections(opt) {
    const found = [];
    for (const mapping of opt.mappings || []) {
      const section = findSection(mapping.term_section_id);
      if (!section) continue;
      const cap = sectionCapacity(section);
      if (!fewSeats(cap)) continue;
      const label = `${courseKeyOf(mapping) || norm(mapping.course_code)} ${String(mapping.section || '').trim() || '?'}`;
      found.push({ label, remaining: cap.remaining });
    }
    return found.sort((a, b) => a.remaining - b.remaining);
  }

  // One sentence saying why the first option of the order is suggested. It is the order itself put
  // into words: what the first option and the next one have in common, then the key that decided
  // between them, with both values. So it can never claim more than the order does.
  function whySuggested(first, ranked) {
    const next = ranked[1];
    if (!next) return [T.whyOnly];
    const keys = orderKeys(ranked, projectionOf() !== null);
    const mine = keys.get(first);
    const theirs = keys.get(next);
    if (mine.unplaced === 0 && ranked.slice(1).every((opt) => keys.get(opt).unplaced > 0)) return [T.whyAllCourses];
    const used = ORDER_KEYS.filter((key) => mine[key] !== null);
    const decider = used.find((key) => mine[key] !== theirs[key]);
    if (!decider) return T.whyLevel(next.name);
    // A week with no timed class has no days, finish or gap to quote.
    if (mine[decider] === NEVER || theirs[decider] === NEVER) return T.whyTimed(next.name);
    const said = {
      unplaced: (n) => [String(n)],
      terms: (n) => [String(n)],
      days: (n) => [String(n)],
      end: (mins) => [bdi(hhmm(mins))],
      gap: (mins) => (mins > 0 ? [nb(durationText(mins))] : [T.whyNoGap]),
    }[decider];
    // What the two share is worth saying only for what an adviser weighs: terms, days, finish.
    const shared = used.slice(0, used.indexOf(decider)).filter((key) => key !== 'unplaced');
    return T.whyDecided(next.name, shared, decider, said(mine[decider]), said(theirs[decider]));
  }
  // "A1 is the fallback: 4 terms, Thu free, ends 14:15."
  function fallbackLine(opt) {
    const model = modelOfOption(opt);
    const row = forecastFor(opt.name);
    const left = unplacedFor(opt).length;
    const facts = [];
    if (isComplete(row)) facts.push([T.gradTermCount(row.terms_including_planning_term)]);
    if (model.meetings.length) {
      if (!model.freeDays.length) facts.push([T.noFreeDay]);
      else if (model.freeDays.length === 1) facts.push([T.freeOne(DAY_SHORT[model.freeDays[0]])]);
      else facts.push([T.freeDays(model.freeDays.length)]);
      if (model.lastEnd !== null) facts.push([`${T.ends} `, bdi(hhmm(model.lastEnd))]);
    }
    if (left) facts.push([T.notScheduled(left)]);
    return T.fallbackLine(opt.name, facts.flatMap((parts, i) => (i ? [T.comma, ...parts] : parts)));
  }
  function viewButton(name, id) {
    const button = el('button', 'plb-open plb-view', ...T.viewOption(name));
    button.type = 'button';
    button.id = id;
    button.dataset.view = name;
    return button;
  }
  // What the option on screen says about itself: its courses and its clashes. The registered
  // timetable has nothing to say that the facts do not.
  function statusRow() {
    const opt = currentOption();
    if (!opt) return null;
    const total = state.build.shortlist.length;
    const left = unplacedFor(opt).length;
    const clashes = weekMeetings(opt).filter((m) => m.kind === 'new' && m.clash).length;
    if (!total) return { kind: 'ok', parts: [T.statusNone] };
    // Which ones are left out, and why, stands in "Changes".
    const parts = [T.statusScheduled(total - left, total)];
    if (clashes) parts.push(' · ', T.statusClash(clashes));
    else if (!left) parts.push(' · ', T.statusClean);
    return { kind: left || clashes ? 'warn' : 'ok', parts };
  }
  function renderGuide() {
    const guide = $('plbGuide');
    const build = state.build;
    const show = !!(build && build.options.length);
    guide.hidden = !show;
    if (!show) {
      guide.replaceChildren();
      delete guide.dataset.stale;
      return;
    }
    if (build.stale) guide.dataset.stale = build.stale; else delete guide.dataset.stale;
    const ranked = rankedNow();
    const first = ranked[0];
    const names = optionNames();
    const nameOf = (opt) => names.get(opt.name);
    const row = (kind, label, body) => el('div', `plb-fr${kind ? ` plb-fr--${kind}` : ''}`, el('dt', '', label), el('dd', '', ...body));

    const said = nameOf(first);
    const rows = [row('', T.suggested, [
      el('b', 'plb-gt', bdi(first.name), ...(said ? [' ', said] : [])),
      el('p', 'plb-gx', ...whySuggested(first, ranked)),
      state.selected === first.name ? null : viewButton(first.name, 'plbGuideView'),
    ])];

    const flagged = flaggedSections(first);
    if (flagged.length) {
      const fallback = ranked.find((opt) => opt !== first && fewestSeats(opt) === null);
      rows.push(row('watch', T.gWatch, [
        ...flagged.map((f) => el('p', 'plb-wb', ...T.seatLine(f.label, f.remaining))),
        el('p', 'plb-gx', ...(fallback ? fallbackLine(fallback) : [T.allNearlyFull])),
        fallback && state.selected !== fallback.name ? viewButton(fallback.name, 'plbGuideFallback') : null,
      ]));
    }

    const depends = dependsOn();
    if (depends.length) {
      rows.push(row('depends', T.gDepends, depends.map((entry) => {
        const line = el('p', 'plb-gx plb-dep', bdi(entry.code), ' · ', entry.effect.text.replace(/^[A-Z]/, (c) => c.toLowerCase()));
        line.dataset.code = entry.code;
        return line;
      })));
    }

    const status = statusRow();
    if (status) {
      const line = el('p', 'plb-okl', ...status.parts);
      line.dataset.kind = status.kind;
      rows.push(row('', T.gStatus, [line]));
    }
    guide.replaceChildren(el('dl', 'plb-fx', ...rows));
  }

  /* ── Beside the week: what the timetable on screen changes, and what it comes to ──────────── */
  function dayLabel(day, full) {
    return full ? DAY_FULL[day] : DAY_SHORT[day];
  }
  // The same model the tab facts read (weekModel of the week's meetings): one source of truth.
  function glanceFacts(opt) {
    const model = weekModel(opt ? weekMeetings(opt) : registeredMeetings());
    const credits = opt ? optionCredits(opt) : registeredCredits();
    const cap = opt && state.build && state.build.rules ? state.build.rules.maxCredits : state.rules.maxCredits;
    const timed = model.meetings.length > 0;
    let load = T.unknown;
    if (credits !== null) load = cap === null || cap === undefined ? String(credits) : T.nOf(credits, cap);
    let free = T.unknown;
    if (timed) {
      if (!model.freeDays.length) free = T.fNone;
      else if (model.freeDays.length === 1) free = dayLabel(model.freeDays[0], true);
      else free = model.freeDays.map((d) => dayLabel(d, false)).join(T.comma);
    }
    let campus = T.unknown;
    if (timed) campus = model.campusDays ? String(model.campusDays) : T.onlineOnly;
    return {
      load, free, campus,
      last: model.lastEnd === null ? T.unknown : bdi(hhmm(model.lastEnd)),
      gap: model.longestGap > 0 ? nb(durationText(model.longestGap)) : (model.campusDays ? T.fNone : T.unknown),
    };
  }
  // What the option on screen does to the student's courses, one change each. A Keep build only
  // adds; a course of the plan that no section was found for is a change that did not happen.
  function changeList(opt) {
    const list = changesOf(opt) || (opt.mappings || []).map((m) => {
      const key = courseKeyOf(m) || norm(m.course_code);
      return { kind: 'added', key, code: shownCode(key), m };
    });
    for (const item of unplacedFor(opt)) {
      const key = norm(item.course_code);
      if (!list.some((c) => c.key === key)) list.push({ kind: 'notPlaced', key, code: shownCode(item.course_code) });
    }
    return list;
  }
  // "Change  CS323 M3 › M1", and under it when the section meets and the few seats it has left;
  // for a course that was not placed, why.
  function changeRow(opt, c) {
    const to = c.m ? String(c.m.section || '').trim() : '';
    const course = el('p', 'plb-sr-c', el('b', 'plb-code', bdi(c.code)));
    if (c.kind === 'moved') course.append(' ', el('s', '', bdi(c.from)), IS_AR ? ' ‹ ' : ' › ', bdi(c.to));
    else if (to) course.append(' ', bdi(to));
    const under = [];
    if (c.m) {
      const when = whenNodes(c.m.meetings);
      if (when.length) under.push(el('p', 'plb-sr-w', ...when));
      const section = findSection(c.m.term_section_id);
      const cap = section ? sectionCapacity(section) : null;
      if (cap && fewSeats(cap)) under.push(el('p', 'plb-few', T.seatsLeft(cap.remaining)));
    } else if (c.kind === 'notPlaced') under.push(el('p', 'plb-sr-w', reasonFor(opt, c.key)));
    const row = el('li', 'plb-sr', el('span', 'plb-kind', T.kind[c.kind]), el('div', '', course, ...under));
    row.dataset.code = c.key;
    row.dataset.kind = c.kind;
    return row;
  }
  function renderChanges(opt) {
    $('plbChanges').hidden = !opt;
    const list = opt ? changeList(opt) : [];
    $('plbChangesCount').textContent = list.length ? String(list.length) : '';
    $('plbSecs').replaceChildren(...(opt && !list.length ? [el('li', 'quiet', T.chgNone)] : list.map((c) => changeRow(opt, c))));
  }
  function renderGlance() {
    const box = $('plbGlance');
    box.hidden = !state.ctx;
    if (!state.ctx) return;
    const opt = currentOption();
    renderChanges(opt);
    const f = glanceFacts(opt);
    const fact = (id, label, value) => {
      $(id).replaceChildren(el('dt', '', label), el('dd', 'plb-fv', value));
    };
    fact('plbFactLoad', T.fLoad, f.load);
    fact('plbFactCampus', T.fCampus, f.campus);
    fact('plbFactFree', T.fFree, f.free);
    fact('plbFactLast', T.fLast, f.last);
    fact('plbFactGap', T.fGap, f.gap);
  }

  /* ── Courses ───────────────────────────────────────────────────────────── */
  // This term's registered hours, counted from the timetable on screen. The reply's
  // `registered_credits` is the registrar's running total (144 for a senior): beside a limit of 18
  // it reads as a mistake, and it is not what this screen is about.
  function registeredCredits() {
    const list = registeredCourses();
    const known = list.filter((c) => c.credits !== null);
    return known.length ? known.reduce((sum, c) => sum + c.credits, 0) : null;
  }
  const inShortlist = (code) => state.shortlist.some((c) => norm(c.course_code) === norm(code));

  /* ── The registered courses as rows of Your plan (S7) ──────────────────── */
  // The registered courses Your plan lists. An elective slot the plan names (AI1) with 0 credits is
  // how the plan names a course already counted (its mapped elective), not a registration: no row.
  function planRegistered() {
    return registeredCourses().filter((c) => !(c.fallback && c.credits === 0));
  }
  // The registered courses once each: a course held at two sections is one course to the build
  // (the server reads it so), so it becomes one row, pinned to the first section listed.
  function heldOnce() {
    const seen = new Set();
    return planRegistered().filter((c) => {
      const key = norm(c.key);
      if (seen.has(key)) return false;
      seen.add(key);
      return true;
    });
  }
  // What the student holds, as one comparable string (course and section, in any order).
  const holdingsSig = (regs) => regs.map((c) => `${norm(c.key)}|${String(c.tsid)}`).sort().join(',');
  const regWord = (c) => (c && c.registrar ? T.regTag : T.expTag);
  // A CODE::NAME key is shown by its code; the key stays the course's identity everywhere else.
  const shownCode = (code) => String(code || '').split('::')[0];
  const isKeptRow = (code) => state.rules.mode === 'keep' && planRegistered().some((c) => norm(c.key) === norm(code));
  const isLoadOnly = (code) => state.loadOnly.some((r) => norm(r.key) === norm(code));
  const loadOnlyCredits = () => state.loadOnly.reduce((sum, r) => sum + (finitePositive(r.credits) || 0), 0);
  // Every row Your plan lists, by course key: planned, registered (Keep) and load only (Ignore).
  function planRowCodes() {
    return [
      ...state.shortlist.map((c) => norm(c.course_code)),
      ...(state.rules.mode === 'keep' ? planRegistered().map((c) => norm(c.key)) : state.loadOnly.map((r) => norm(r.key))),
    ];
  }
  // A registered course as a row of the plan: Required, pinned to the section the student holds.
  // Its credits are the registered figure; when no source knows them they are said to be unknown
  // (the build counts the registered figure itself, server-side).
  function itemFromRegistered(c) {
    const credits = finitePositive(c.credits);
    return {
      course_code: norm(c.key), course_name: c.name, credits: credits || 0, priority: 'Med', status: 'Eligible',
      missing_prerequisites: [], must_take: true, score: 0,
      pinned_sections: [{ term_section_id: Number(c.tsid), section: c.section }],
      origin: 'registered',
      registered_section: { term_section_id: Number(c.tsid), section: c.section },
      ...(credits === null ? { credits_unknown: true } : {}),
    };
  }
  // THE ONE ENTRY POINT: every control of a registered row in Keep calls this first (the section
  // control, Required, ×, ‹ with registered rows ticked, «), and so does the switch to Ignore. Each
  // registered course becomes a row of its kind: a section with usable meetings a Required row
  // pinned to it; one without (no section, or no usable meetings) a load-only row. Then the mode is
  // Ignore (builds go out of date, the catalogue reloads with the registered sections in it). The
  // caller applies its own change, redraws once and says what happened (convLead puts "Registered
  // courses are now editable" in front of it). A tick alone only selects: it never converts.
  function convertRegistered() {
    if (!state.ctx || state.rules.mode !== 'keep') return false;
    const regs = heldOnce();
    if (!regs.length) {
      // Nothing registered: Ignore is only the rule.
      commitRules({ ...state.rules, mode: 'ignore' }, true);
      return true;
    }
    const items = [];
    const loadOnly = [];
    for (const c of regs) {
      if (inShortlist(c.key)) continue;
      if (c.complete) items.push(itemFromRegistered(c));
      else loadOnly.push({ key: norm(c.key), code: c.code, name: c.name, credits: c.credits, section: c.section, tsid: c.tsid, registrar: c.registrar });
    }
    // `madeRequired`: the courses a swap made Required (useSwap); Back to Keep takes that back too.
    state.converted = { regs: regs.map((c) => ({ ...c })), madeRequired: new Set() };
    state.shortlist = [...state.shortlist, ...items];
    state.loadOnly = loadOnly;
    convLead = true;
    commitRules({ ...state.rules, mode: 'ignore' }, true);
    return true;
  }
  // How many registered courses the edited plan no longer holds as they were registered: dropped,
  // another section or any section, no longer Required.
  function changesCount() {
    if (!state.converted) return 0;
    let n = 0;
    for (const c of state.converted.regs) {
      const key = norm(c.key);
      if (!c.complete) {
        if (!isLoadOnly(key)) n += 1;
        continue;
      }
      const item = state.shortlist.find((it) => norm(it.course_code) === key);
      const pins = pinsOf(item).map((p) => String(p.term_section_id));
      if (!item || item.origin !== 'registered' || !item.must_take || pins.length !== 1 || pins[0] !== String(c.tsid)) n += 1;
    }
    return n;
  }
  // Courses the adviser added (from Available): every planned row that is not a registered one.
  const addedItems = () => state.shortlist.filter((it) => it.origin !== 'registered');
  // What a reload would lose: courses added, or a registered row changed.
  const isDirty = () => addedItems().length > 0 || changesCount() > 0;
  // BACK TO KEEP: the registered courses are kept as registered again. The converted and load-only
  // rows go (and a registered course added back from Available: Keep holds it already); the courses
  // added from Available stay; ticks and the popover close; builds go out of date; the keyboard goes
  // to the Keep switch, or to the button of the rules while their panel is closed.
  function backToKeep(focusSwitch) {
    const regKeys = new Set(planRegistered().map((c) => norm(c.key)));
    state.shortlist = state.shortlist.filter((it) => it.origin !== 'registered' && !regKeys.has(norm(it.course_code)));
    if (state.converted) for (const item of state.shortlist) if (state.converted.madeRequired.has(norm(item.course_code))) item.must_take = false;
    state.loadOnly = [];
    state.converted = null;
    state.pick.planTicked.clear();
    state.detail = null;
    closeConvAsk(false);
    commitRules({ ...state.rules, mode: 'keep' }, true);
    renderCourses();
    renderActions();
    setStatus('ok', T.backDone);
    if (focusSwitch) ($('plbRulesBox').open ? $('plbRegKeep') : $('plbRulesBox').querySelector('summary')).focus();
  }
  // Back to Keep from the switch, the notice bar or Reset: it asks first when a registered row was
  // changed (the switch in the rules zone, the bar in the bar itself).
  function requestBackToKeep(from) {
    if (!state.converted) { commitRules({ ...state.rules, mode: 'keep' }); return; }
    if (!changesCount()) { backToKeep(true); return; }
    if (from === 'bar') { openConvAsk(); return; }
    renderRules();               // the switch shows the rule in force while it asks
    openEligConfirm('mode', null, false);
  }
  // The notice above the plan, while the registered courses are rows: its words are a live
  // region of their own (always in the page, empty in Keep, so a change of words is announced).
  function renderConvBar() {
    const on = !!(state.ctx && state.converted);
    $('plbConvBar').dataset.on = String(on);
    const text = on ? T.convBar : '';
    if ($('plbConvText').textContent !== text) $('plbConvText').textContent = text;
    const back = $('plbBackKeep');
    back.hidden = !on;
    const n = on ? changesCount() : 0;
    const label = n ? T.backToKeepDrops(n) : T.backToKeep;
    if (back.textContent !== label) back.textContent = label;
    if (!on) closeConvAsk(false);
    else if (!$('plbConvAsk').hidden) $('plbConvAskText').textContent = T.askMode(n);
  }
  function convAskEscape(event) {
    if (event.key !== 'Escape' || event.defaultPrevented) return;
    event.preventDefault();
    closeConvAsk(true);
  }
  function openConvAsk() {
    // One question at a time: the rules zone's confirm closes.
    closeEligConfirm(false);
    $('plbConvAskText').textContent = T.askMode(changesCount());
    $('plbConvGo').textContent = T.askModeGo;
    $('plbConvKeep').textContent = T.askModeKeep;
    $('plbConvAsk').hidden = false;
    document.addEventListener('keydown', convAskEscape);
    $('plbConvGo').focus();
  }
  function closeConvAsk(focusBack) {
    const ask = $('plbConvAsk');
    if (ask.hidden) return;
    ask.hidden = true;
    document.removeEventListener('keydown', convAskEscape);
    if (focusBack && !$('plbBackKeep').hidden) $('plbBackKeep').focus();
  }
  function planPool() {
    if (!state.planCourses) return [];
    // Kept registered courses are fixed; when they are ignored they can be planned again.
    const includeStudying = state.rules.mode === 'ignore';
    const registeredKeys = new Set(includeStudying ? [] : registeredCourses().map((c) => c.key));
    return state.planCourses
      .filter((c) => !inShortlist(c.code) && !registeredKeys.has(c.code))
      .filter((c) => (c.status === 'not_taken' && c.canRegister) || (includeStudying && c.status === 'studying'))
      .sort((a, b) => b.importance - a.importance);
  }
  // A recommended course as the build takes it: the recommender's priority and score ride along.
  function itemFromRec(r) {
    return {
      course_code: String(r.course_code || ''), course_name: String(r.course_name || ''),
      credits: Number(r.credits) || 0, priority: r.priority || 'Med', status: 'Eligible',
      missing_prerequisites: [], must_take: false, score: Number(r.score) || 0,
    };
  }
  const eligibleRec = (code) => state.recs.find((r) => norm(r.course_code) === norm(code) && String(r.status) === 'Eligible') || null;
  function itemFromPlan(course) {
    return {
      course_code: course.code, course_name: course.name, credits: course.credits,
      priority: 'Med', status: 'Eligible', missing_prerequisites: [], must_take: false,
      score: Math.round(course.importance * 20),
    };
  }
  function planCredits() {
    return state.shortlist.reduce((sum, c) => sum + (Number(c.credits) || 0), 0);
  }
  // The section list of a course as the picker and the popover read it: the catalogue the rules
  // asked for, else the whole-term catalogue (the "All programs" source) when it has it.
  function catalogSections(code) {
    const own = state.catalog ? state.catalog.get(code) : null;
    if (own && own.length) return own;
    const all = state.allCatalog ? state.allCatalog.get(code) : null;
    return all || own || [];
  }
  // Whether the section list speaks for a course: its request named it. A course that came into the
  // lists after that request (the registered courses made rows, a reload still on its way) is not
  // known yet, so it is never called sectionless.
  const sectionsKnown = (code) => state.catalog !== null && state.catalogAsked.has(norm(code));
  function iconButton(icon, label, act, code, extra) {
    const button = el('button', `plb-ib ${extra || ''}`.trim(), svg(ICONS[icon]));
    button.type = 'button';
    button.setAttribute('aria-label', label);
    button.title = label;
    button.dataset.act = act;
    button.dataset.code = norm(code);
    return button;
  }
  function blockedReason(rec) {
    const missing = (rec.missing_prerequisites || []).map(String).filter(Boolean);
    if (!missing.length) return null;          // the name of the fold says it
    const cell = el('span', 'plb-sc', T.needs);
    missing.forEach((m, i) => { if (i) cell.append(T.comma); cell.append(bdi(m)); });
    if (missing.every((m) => inShortlist(m))) cell.append(` ${T.inThisPlan}`);
    return cell;
  }

  // A row registered under an elective's own code (AI1): the courses it can be this term.
  function canBeNode(code) {
    const row = (state.planCourses || []).find((c) => c.code === norm(code));
    return row && row.canBe && row.canBe.length ? el('span', 'plb-flag plb-flag--elective', ...T.canBe(row.canBe)) : null;
  }
  // An elective of the plan that has no course to offer: nothing is mapped to it this term, or
  // the student has or takes every course that is.
  const noCourseReason = (...why) => el('span', 'plb-sc', `${T.electiveChip}: `, ...why);

  /* ── Courses: the picker ───────────────────────────────────────────────── */
  const AVAIL_CAP = 40;
  const SOURCES = ['recommended', 'plan', 'eligible', 'all'];
  const newPick = () => ({
    src: 'recommended', find: '', ticked: new Set(), secs: new Map(), opened: new Set(),
    planTicked: new Set(), blockedOpen: false, nosecOpen: false, showAll: false,
  });
  // What the search box compares: Arabic-Indic digits read as digits, no case, no spaces.
  const fold = (text) => String(text || '')
    .replace(/[\u0660-\u0669]/g, (d) => String(d.charCodeAt(0) - 0x0660))
    .replace(/[\u06f0-\u06f9]/g, (d) => String(d.charCodeAt(0) - 0x06f0))
    .toLowerCase().replace(/\s+/g, '');
  // Keep: the registered courses; Ignore: the load-only rows (the edited rows are in the shortlist).
  const takenKeys = () => new Set(state.rules.mode === 'keep' ? registeredCourses().map((c) => c.key) : state.loadOnly.map((r) => norm(r.key)));
  // A course the picker can offer: {code, name, credits|null, rec, plan (the plan's row), sections}.
  function sourceLists(src) {
    const kept = takenKeys();
    const free = (code) => !!code && !inShortlist(code) && !kept.has(code);
    const recCodes = new Set(state.recs.map((r) => norm(r.course_code)));
    const poolBy = new Map(planPool().map((c) => [c.code, c]));
    const planBy = new Map((state.planCourses || []).map((c) => [c.code, c]));
    const fromRec = (r) => {
      const code = norm(r.course_code);
      return { code, name: String(r.course_name || ''), credits: Number(r.credits) || 0, rec: true, plan: poolBy.get(code) || null, recRow: r };
    };
    const fromPlan = (c) => ({ code: c.code, name: c.name, credits: c.credits, rec: recCodes.has(c.code), plan: c, recRow: null });
    const out = { avail: [], blocked: [], nosec: [] };
    const seen = new Set();
    const push = (list, entry) => { if (!seen.has(entry.code)) { seen.add(entry.code); list.push(entry); } };
    if (src === 'recommended') {
      for (const r of state.recs) {
        const code = norm(r.course_code);
        if (!free(code)) continue;
        if (String(r.status) === 'Eligible') push(out.avail, fromRec(r));
        else push(out.blocked, { ...fromRec(r), reason: blockedReason(r) });
      }
    } else if (src === 'plan') {
      const ignoring = state.rules.mode === 'ignore';
      for (const c of state.planCourses || []) {
        if (!free(c.code)) continue;
        if (!(c.status === 'not_taken' || (ignoring && c.status === 'studying'))) continue;
        const filled = c.noCourse ? filledNow(c.code) : null;
        if (c.canRegister) push(out.avail, fromPlan(c));
        else if (filled) push(out.blocked, { ...fromPlan(c), reason: noCourseReason(...T.filledBy(filled.course_code)) });
        else push(out.blocked, { ...fromPlan(c), reason: c.noCourse ? noCourseReason(c.noCourse) : blockedReason({ missing_prerequisites: c.missing || [] }) });
      }
    } else if (src === 'eligible') {
      for (const c of planPool()) push(out.avail, fromPlan(c));
      for (const r of state.recs) {
        const code = norm(r.course_code);
        if (String(r.status) === 'Eligible' && free(code)) push(out.avail, fromRec(r));
      }
    } else if (state.allCatalog) {
      const mine = String((state.student && state.student.program) || '').trim().toLowerCase();
      const codes = [...state.allCatalog.keys()].sort();
      for (const code of codes) {
        if (!free(code)) continue;
        const sections = state.allCatalog.get(code);
        const named = sections.find((s) => String(s.course_name || '').trim());
        const hours = sections.map((s) => Number(s.credit_hours)).find((n) => Number.isFinite(n) && n > 0);
        const entry = {
          code, name: named ? String(named.course_name).trim() : (planBy.has(code) ? planBy.get(code).name : ''),
          credits: hours === undefined ? null : hours, rec: recCodes.has(code), plan: poolBy.get(code) || null, recRow: null,
          compareOnly: !sections.some((s) => programmesOf(s).some((p) => p.toLowerCase() === mine)),
        };
        push(out.avail, entry);
      }
    }
    // A course the section list was asked for and has no section this term folds away like the
    // blocked ones: a build has nothing to place it in. (Source 4 lists only courses that have
    // sections.)
    if (src !== 'all') {
      const none = (e) => sectionsKnown(e.code) && !catalogSections(e.code).length;
      out.nosec = out.avail.filter(none);
      out.avail = out.avail.filter((e) => !none(e));
    }
    return out;
  }
  const listsFor = (src) => {
    const lists = sourceLists(src);
    const needle = fold(state.pick.find);
    if (!needle) return lists;
    const keep = (e) => fold(e.code).includes(needle) || fold(e.name).includes(needle)
      || fold(courseName(e.code, e.name)).includes(needle);
    return { avail: lists.avail.filter(keep), blocked: lists.blocked.filter(keep), nosec: lists.nosec.filter(keep) };
  };
  const entrySections = (entry, src) => (src === 'all' && state.allCatalog ? state.allCatalog.get(entry.code) || [] : catalogSections(entry.code));
  const sortSections = (list) => list.slice().sort((a, b) => String(a.section || '').localeCompare(String(b.section || ''), 'en', { numeric: true }));
  // What a course moved into Your plan is, whichever source it came from: the recommendation when
  // the course is recommended (the build orders by the recommender's priority and score, as it did
  // when Fetch used to fill the plan with them), else the plan's row, else one built from the
  // whole-term catalogue.
  function makeItem(entry) {
    const rec = entry.recRow && String(entry.recRow.status) === 'Eligible' ? entry.recRow : eligibleRec(entry.code);
    if (rec) return itemFromRec(rec);
    if (entry.plan) return itemFromPlan(entry.plan);
    return {
      course_code: entry.code, course_name: entry.name, credits: entry.credits || 0, priority: 'Med',
      status: 'Eligible', missing_prerequisites: [], must_take: false, score: 0,
    };
  }
  function pinsFor(entry, src) {
    const ids = state.pick.secs.get(entry.code);
    if (!ids || !ids.size) return [];
    return sortSections(entrySections(entry, src))
      .filter((s) => ids.has(String(s.term_section_id)))
      .slice(0, MAX_ONLY)
      .map((s) => ({ term_section_id: Number(s.term_section_id), section: String(s.section || '').trim() }));
  }
  // Credits unknown: the course cannot be added (its credits would be a guess).
  const addable = (entry) => entry.credits !== null;

  function renderSource() {
    const select = $('plbSource');
    select.disabled = !state.ctx;
    const counts = {};
    for (const src of SOURCES) {
      if (src === 'all' && !state.allCatalog) { counts[src] = null; continue; }
      const l = sourceLists(src);
      counts[src] = l.avail.length + l.blocked.length + l.nosec.length;
    }
    if (!select.options.length) {
      for (const src of SOURCES) { const o = document.createElement('option'); o.value = src; select.append(o); }
    }
    // How many each of the others holds; the chosen one's number is in the head of its list.
    for (const o of select.options) {
      const count = counts[o.value];
      o.textContent = o.value === state.pick.src || count === null ? T.source[o.value] : `${T.source[o.value]} ${count}`;
    }
    select.value = state.pick.src;
  }
  // The context reply's elective rows filled by a registered course (the forecast's policy,
  // elective_row_filling): the map by row code, and each recommendation's own `filled_by`.
  // `taken_now` marks a course of the running term while the page plans another one.
  function filledRows(data) {
    const out = {};
    const take = (code, filled) => {
      if (code && isObj(filled) && String(filled.course_code || '').trim()) out[norm(code)] = { course_code: String(filled.course_code).trim(), basis: String(filled.basis || ''), now: filled.taken_now === true };
    };
    if (isObj(data.elective_rows_filled)) for (const [code, filled] of Object.entries(data.elective_rows_filled)) take(code, filled);
    for (const rec of Array.isArray(data.recommendations) ? data.recommendations : []) take(rec.course_code, rec.filled_by);
    return out;
  }
  const filledByOf = (code) => state.filledBy[norm(code)] || null;
  // While that course still stands: a row of Your plan (in either mode: removed, it counts for
  // nothing), or a course of the running term, which is no row of another term's plan.
  function filledNow(code) {
    const filled = filledByOf(code);
    return filled && (filled.now || planRowCodes().some((key) => shownCode(key) === norm(filled.course_code))) ? filled : null;
  }
  // A few words about a course, on the line under its name.
  function tagNode(text, kind, title) {
    const node = el('span', `plb-flag${kind ? ` plb-flag--${kind}` : ''}`, text);
    if (title) node.title = title;
    return node;
  }
  // The hours of a course as its row says them: the number, and the unit for a screen reader.
  const creditsNode = (n) => el('span', 'plb-cr', n === null ? '?' : String(n),
    el('span', 'visually-hidden', ` ${n === null ? T.creditsUnknown : T.creditUnit(n)}`));
  // Seats nobody has the numbers of are said once for the course, under its sections; where others of
  // its sections have them, at the section itself.
  const seatNumbers = (sections) => sections.some((section) => sectionCapacity(section).known);
  function sectionRowNode(entry, section, numbers) {
    const model = sectionModel(section);
    const ids = state.pick.secs.get(entry.code) || new Set();
    const ticked = ids.has(model.id);
    const input = el('input', 'plb-tick');
    input.type = 'checkbox';
    input.checked = ticked;
    input.disabled = !ticked && (model.reasons.length > 0 || ids.size >= MAX_ONLY);
    if (!addable(entry)) { input.disabled = true; input.title = T.creditsUnknownWhy; }
    input.dataset.act = 'sectick';
    input.dataset.code = entry.code;
    input.dataset.tsid = model.id;
    input.setAttribute('aria-label', T.tickSection(entry.code, model.label || '?'));
    const instructors = [...new Set((section.meetings || []).map((m) => String(m.instructor || '').trim()).filter(Boolean))];
    const meets = el('span', 'plb-sec-meets', ...present(
      ...(model.when.length ? model.when : [T.unknown]),
      instructors.length ? ' · ' : null, instructors.length ? isolate(instructors.join('، ')) : null,
      model.clash ? ' ' : null, model.clash ? tagNode(T.clashFlag, 'bad') : null));
    const seats = el('span', 'plb-sec-seats');
    if (!model.cap.known) seats.append(...(numbers ? [T.unknown, el('span', 'visually-hidden', ` ${T.seatsUnknown}`)] : []));
    else if (model.cap.full) seats.append(T.seatsFull);
    else seats.append(T.leftTag(model.cap.remaining));
    if (model.cap.full || fewSeats(model.cap)) seats.classList.add('plb-few');
    const row = el('label', 'plb-sec', input, el('span', 'plb-sec-n', bdi(model.label || '?')), meets, seats);
    row.dataset.tsid = model.id;
    if (input.disabled) row.dataset.off = 'true';
    return row;
  }
  function availRowNode(entry, src) {
    const code = entry.code;
    const sections = entrySections(entry, src);
    const open = state.pick.opened.has(code);
    const ticked = state.pick.ticked.has(code);
    const secsId = `plbSecs_${code.replace(/[^A-Za-z0-9_-]/g, '_')}`;
    const known = src === 'all' || sections.length > 0 || sectionsKnown(code);
    const count = !known ? T.sections : (sections.length ? T.sectionWord(sections.length) : T.noSections);
    const chev = el('button', 'plb-open plb-secsbtn', svg(ICONS.next, 12), count);
    chev.type = 'button';
    chev.dataset.act = 'open';
    chev.dataset.code = code;
    chev.setAttribute('aria-expanded', String(open));
    chev.setAttribute('aria-controls', secsId);
    chev.setAttribute('aria-label', T.sectionsOfPlanned(code, count));
    const box = el('input', 'plb-tick');
    box.type = 'checkbox';
    box.checked = ticked;
    box.disabled = !addable(entry);
    box.dataset.act = 'tick';
    box.dataset.code = code;
    box.setAttribute('aria-label', T.tickCourse(code));
    if (box.disabled) box.title = T.creditsUnknownWhy;
    const caps = sections.map(sectionCapacity);
    const openCaps = caps.filter((c) => c.known && !c.full);
    const tags = [];
    if (entry.rec && src !== 'recommended') tags.push(tagNode(T.tagRecommended, ''));
    const canBe = canBeNode(code);
    if (canBe) tags.push(canBe);
    if (entry.plan && entry.plan.slots) tags.push(el('span', 'plb-flag plb-flag--elective', ...T.electiveOf(entry.plan.slots)));
    // An open elective row a registered course outside the plan likely counts for says so. It
    // stays addable (an assumption; the adviser may know better).
    // A course mapped to electives says so when each of them has its course already.
    const rows = entry.plan && entry.plan.slots ? entry.plan.slots : [code];
    const filled = rows.every(filledByOf) ? filledNow(rows[0]) : null;
    if (filled) {
      const tag = el('span', 'plb-flag plb-flag--filled', ...T.filledBy(filled.course_code));
      tag.dataset.filledBy = norm(filled.course_code);
      tags.push(tag);
    }
    if (src === 'all' && entry.compareOnly) tags.push(tagNode(T.tagCompare, '', T.compareWhy));
    if (known && sections.length && caps.every((c) => c.known && c.full)) tags.push(tagNode(T.allFull, 'bad'));
    else if (openCaps.length && openCaps.every(fewSeats)) tags.push(tagNode(T.tagFewSeats, 'warn'));
    // On an option's tab: when adding the course changes graduation.
    const effect = currentOption() ? effectNode(code, 'could') : null;
    if (effect) tags.push(effect);
    // Phones have no ticks: every row has its own "+" (only the ticked sections when some are).
    const plus = el('button', 'plb-addbtn', svg(ICONS.plus, 20));
    plus.type = 'button';
    plus.dataset.act = 'add';
    plus.dataset.code = code;
    plus.disabled = !addable(entry);
    plus.setAttribute('aria-label', T.addCourse(code, pinsFor(entry, src).map((p) => p.section)));
    const main = el('div', 'plb-ar-main', box,
      el('div', 'plb-amain', el('p', 'plb-who', el('b', 'plb-code', bdi(code)), ' ', nameNode('plb-nm', code, entry.name)),
        tags.length ? el('p', 'plb-meta', ...tags.flatMap((t, i) => (i ? [' ', t] : [t]))) : null),
      chev, creditsNode(entry.credits), plus);
    if (entry.compareOnly && src === 'all') main.title = T.compareWhy;
    if (!addable(entry)) main.title = T.creditsUnknownWhy;
    const body = el('div', 'plb-secs');
    body.id = secsId;
    body.hidden = !open;
    if (open) {
      if (!sections.length) body.append(el('p', 'plb-empty', known ? T.noSections : (state.catState === 'loading' ? T.loadingSections : T.noCatalog)));
      else {
        const numbers = seatNumbers(sections);
        for (const section of sortSections(sections)) body.append(sectionRowNode(entry, section, numbers));
        if (!numbers) body.append(el('p', 'plb-empty', T.noSeatNumbers));
        const n = addable(entry) ? (state.pick.secs.get(code) || new Set()).size : 0;
        if (n) {
          const only = el('button', 'btn btn-sm btn-neutral plb-only', T.addOnly(n));
          only.type = 'button';
          only.dataset.act = 'only';
          only.dataset.code = code;
          body.append(el('div', 'plb-only-row', only));
        }
      }
    }
    const row = el('div', 'plb-arow', main, body);
    row.dataset.code = code;
    if (ticked) row.dataset.ticked = 'true';
    return row;
  }
  // Why a source shows nothing. "Recommended" says which truth it is: nothing was recommended, or
  // every recommended course is already in the plan (moved there, or registered and kept).
  function emptyText(src) {
    if (state.pick.find.trim()) return T.noMatch;
    if (src !== 'recommended') return T.nothingHere;
    return state.recs.length ? T.recsAllPlanned : T.noRecs;
  }
  // "Available 24": the name and how many.
  const paneHead = (node, title, count) => node.replaceChildren(`${title} `, el('span', 'n', String(count)));
  // A fold of courses that cannot be added, closed until asked for. Its rows are words only: no
  // tick, no "+", and a double-click does nothing (the picker's handler skips `.plb-blocked`).
  function foldNode({ id, listId, act, open, label, entries, reasonOf }) {
    const button = el('button', 'plb-open plb-fold', svg(ICONS.next, 14), label);
    button.type = 'button';
    button.dataset.act = act;
    button.id = id;
    button.setAttribute('aria-expanded', String(open));
    button.setAttribute('aria-controls', listId);
    const list = el('div', 'plb-blocked');
    list.id = listId;
    list.hidden = !open;
    if (open) {
      for (const entry of entries) {
        const row = el('div', 'plb-arow plb-arow--off', el('div', 'plb-ar-main plb-ar-main--off',
          el('div', 'plb-amain', el('p', 'plb-who', el('b', 'plb-code', bdi(entry.code)), ' ', nameNode('plb-nm', entry.code, entry.name)), reasonOf(entry)),
          Number(entry.credits) > 0 ? creditsNode(Number(entry.credits)) : null));
        row.dataset.code = entry.code;
        list.append(row);
      }
    }
    return el('div', 'plb-foldrow', button, list);
  }
  function renderAvailable() {
    const host = $('plbAvailList');
    const src = state.pick.src;
    const ready = !!state.ctx;
    const lists = ready ? listsFor(src) : { avail: [], blocked: [], nosec: [] };
    const nodes = [];
    if (!ready) { /* the page shows no list before a student is loaded */ }
    else if (src === 'all' && state.allState === 'loading') nodes.push(el('p', 'plb-empty plb-pad', T.allLoading));
    else if (src === 'all' && state.allState === 'error') nodes.push(el('p', 'plb-empty plb-pad', T.allFailed));
    else if ((src === 'plan' || src === 'eligible') && state.planState === 'loading' && !lists.avail.length) nodes.push(el('p', 'plb-empty plb-pad', T.loadingPlan));
    else if (!lists.avail.length && !lists.blocked.length && !lists.nosec.length) nodes.push(el('p', 'plb-empty plb-pad', emptyText(src)));
    // A long source shows its first rows and a button for the rest.
    const shown = state.pick.showAll ? lists.avail : lists.avail.slice(0, AVAIL_CAP);
    for (const entry of shown) nodes.push(availRowNode(entry, src));
    if (shown.length < lists.avail.length) {
      const more = el('button', 'btn btn-sm btn-neutral plb-showall', T.showAll(lists.avail.length));
      more.type = 'button';
      more.dataset.act = 'showall';
      nodes.push(el('div', 'plb-showall-row', more));
    }
    if (lists.blocked.length) {
      nodes.push(foldNode({
        id: 'plbFold', listId: 'plbBlocked', act: 'fold', open: state.pick.blockedOpen,
        label: T.blockedFold(lists.blocked.length), entries: lists.blocked, reasonOf: (entry) => entry.reason,
      }));
    }
    if (lists.nosec.length) {
      nodes.push(foldNode({
        id: 'plbFoldNoSec', listId: 'plbNoSec', act: 'foldnosec', open: state.pick.nosecOpen,
        label: T.noSectionFold(lists.nosec.length), entries: lists.nosec, reasonOf: () => null,
      }));
    }
    host.replaceChildren(...nodes);
    const tickedEntries = lists.avail.filter((e) => state.pick.ticked.has(e.code));
    const tickedCr = tickedEntries.reduce((sum, e) => sum + (e.credits || 0), 0);
    paneHead($('plbAvailCount'), T.available, lists.avail.length);
    $('plbAvailTicked').textContent = tickedEntries.length ? T.tickedLine(tickedEntries.length, tickedCr) : '';
    return lists;
  }
  /* A row of the plan: its tick with the course's colour, the code and the name, a line under them
     when there is something to say, the section, Required, and its hours, whose place the "remove"
     button takes while the row is in use. */
  function tickNode(key, code) {
    const box = el('input', 'plb-tick');
    box.type = 'checkbox';
    box.checked = state.pick.planTicked.has(key);
    box.dataset.act = 'ptick';
    box.dataset.code = key;
    box.setAttribute('aria-label', T.tickPlanned(code));
    return el('label', 'plb-lead', box, swatch(key));
  }
  function sectionButton(key, text, said, limited, open) {
    const button = el('button', 'btn btn-sm btn-neutral plb-secbtn', el('span', 'plb-secbtn-t', text), svg(ICONS.chev, 12));
    button.type = 'button';
    button.dataset.act = 'detail';
    button.dataset.code = key;
    if (limited) button.dataset.limited = 'true';
    button.setAttribute('aria-haspopup', 'dialog');
    button.setAttribute('aria-expanded', String(open));
    button.setAttribute('aria-controls', 'plbPop');
    button.setAttribute('aria-label', said);
    return button;
  }
  function requiredButton(key, code, on) {
    const label = on ? T.requiredOn(code) : T.makeRequired(code);
    const button = el('button', 'plb-req', svg(ICONS.pin, 14));
    button.type = 'button';
    button.dataset.act = 'must';
    button.dataset.code = key;
    button.setAttribute('aria-pressed', String(on));
    button.setAttribute('aria-label', label);
    button.title = label;
    return button;
  }
  const rowName = (key, code, name, ...tags) => el('p', 'plb-who', el('b', 'plb-code', bdi(code)), ' ',
    nameNode('plb-nm', key, name), ...tags.flatMap((tag) => [' ', tag]));
  // The line under the name: what there is to say, parted by a space, or no line at all.
  const rowLine = (...list) => {
    const said = present(...list);
    return said.length ? el('p', 'plb-sl', ...said.flatMap((one, i) => (i ? [' ', one] : [one]))) : null;
  };
  function planRowNode(item) {
    const code = item.course_code;
    const key = norm(code);
    const pins = pinsOf(item);
    const labels = pins.map(pinLabel);
    const opt = currentOption();
    const chosen = opt ? mappingFor(opt, code) : null;
    const fixed = item.origin === 'registered';
    // On an option's tab the button says the section the option gave the course; otherwise which
    // sections the build may use. Its name says both.
    const place = chosen ? String(chosen.section || '').trim() || '?' : '';
    const rule = labels.length ? T.sectionsBtn(labels) : T.anySection;
    const said = place && !(labels.length === 1 && labels[0] === place) ? `${place}${T.comma}${rule}` : rule;
    let text = T.any;
    if (place) text = bdi(place);
    else if (labels.length > 2) text = T.sectionWord(labels.length);
    else if (labels.length) text = bdi(labels.join(T.comma));
    // What the option did with the course, where the button does not say it.
    const parts = [];
    let miss = false;
    if (chosen) {
      const used = String(chosen.term_section_id);
      if (pins.length > 1 && pins.some((p) => String(p.term_section_id) === used)) {
        parts.push(el('span', 'plb-or', ...T.orOthers(pins.filter((p) => String(p.term_section_id) !== used).map(pinLabel))));
      }
    } else if (opt && !state.build.shortlist.some((c) => norm(c.course_code) === key)) parts.push(T.notInBuild);
    else if (opt) { miss = true; parts.push(T.notScheduledHere); }
    // A registered course that can be edited says which section it is registered in, where the
    // button no longer does.
    const held = fixed && state.converted ? state.converted.regs.find((c) => norm(c.key) === key) : null;
    const heldIn = (item.registered_section && item.registered_section.section) || '';
    const same = labels.length === 1 && labels[0] === heldIn && (!place || place === heldIn);
    const regTag = fixed ? el('span', `plb-flag plb-reg-tag${same ? ' visually-hidden' : ''}`, ...T.regTagSec(regWord(held), heldIn)) : null;
    const open = !!state.detail && state.detail.code === key;
    const row = el('div', 'plb-prow', tickNode(key, code),
      el('div', 'plb-pmain',
        rowName(code, shownCode(code), item.course_name, ...(fixed ? [] : [el('span', 'plb-new', T.newTag)]),
          ...(item.must_take && !fixed ? [el('span', 'plb-new plb-must', T.required)] : [])),
        rowLine(regTag, canBeNode(code),
          parts.length ? el('span', `plb-sc${miss ? ' plb-sc--miss' : ''}`, ...parts) : null,
          opt ? effectNode(code, 'new') : null)),
      sectionButton(key, text, T.sectionsOfPlanned(code, said), labels.length > 0, open),
      requiredButton(key, code, !!item.must_take),
      creditsNode(item.credits_unknown ? null : Number(item.credits) || 0),
      iconButton('x', T.removeCourse(code), 'remove', code));
    row.dataset.code = key;
    if (fixed) row.dataset.reg = 'edit';
    if (open) row.dataset.open = 'true';
    return row;
  }
  // The hours of a registered course as its row says them: unknown for a section no source gives
  // hours to, never 0.
  const regCredits = (c) => (c.credits === null || (!c.fallback && !c.credits) ? null : c.credits);
  // A registered course in Keep (`keep`): a row like a planned one (tick, section, Required, ×)
  // that the build keeps exactly as registered. Using any of its controls but the tick makes the
  // registered courses editable (convertRegistered). One with no usable section is load only:
  // counted, never placed, so it has no section control and no Required. In Ignore the same row
  // stands for a load-only course of the edited plan.
  function registeredRowNode(held, keep) {
    const key = norm(held.key);
    const code = shownCode(held.code || held.key);
    const loadOnly = !keep || !held.complete;
    // "Registered" is what every row without a tag is; only a forecast says what it is.
    const tag = el('span', `plb-flag plb-reg-tag${held.registrar ? ' visually-hidden' : ''}`, regWord(held));
    const row = el('div', `plb-prow${keep ? ' plb-prow--kept' : ''}${loadOnly ? ' plb-prow--load' : ''}`,
      tickNode(key, code),
      el('div', 'plb-pmain', rowName(key, code, held.name),
        rowLine(tag, canBeNode(code), loadOnly ? el('span', 'plb-sc plb-load-note', T.loadOnlyNote) : null)),
      ...(loadOnly ? [] : [
        sectionButton(key, bdi(held.section || '?'), T.sectionsOfPlanned(code, T.regSection(held.section || '?', regWord(held))), false, false),
        requiredButton(key, code, true),
      ]),
      creditsNode(regCredits(held)),
      iconButton('x', T.removeCourse(code), 'remove', key));
    row.dataset.code = key;
    row.dataset.reg = keep ? 'keep' : 'load';
    return row;
  }
  function renderPlanPane() {
    const host = $('plbPlanList');
    const ready = !!state.ctx;
    const nodes = [];
    // The popover follows its row in DOM order, so Tab goes from the button into it and back.
    const pop = $('plbPop');
    const hadFocus = pop.contains(document.activeElement) ? document.activeElement : null;
    const open = state.detail ? state.detail.code : null;
    let popPlaced = false;
    const plan = (item) => {
      nodes.push(planRowNode(item));
      if (open && norm(item.course_code) === open) { nodes.push(pop); popPlaced = true; }
    };
    // What the student is registered in, kept or edited, then what the adviser added.
    const keep = state.rules.mode === 'keep';
    const fixed = (item) => item.origin === 'registered';
    if (ready && keep) for (const course of planRegistered()) nodes.push(registeredRowNode(course, true));
    state.shortlist.filter(fixed).forEach(plan);
    if (ready && !keep) for (const held of state.loadOnly) nodes.push(registeredRowNode(held, false));
    state.shortlist.filter((item) => !fixed(item)).forEach(plan);
    const count = nodes.length - (popPlaced ? 1 : 0);
    if (ready && !count && !registeredCourses().length) nodes.push(el('p', 'plb-empty', T.noRegistered));
    if (!popPlaced) nodes.push(pop);
    host.replaceChildren(...nodes);
    if (hadFocus) hadFocus.focus({ preventScroll: true });
    paneHead($('plbPlanCount'), T.plan, count);
    renderCreditsHeader();
  }
  // The last row of the plan in sight: where a course that was just added stands.
  function showPlanEnd() {
    const list = $('plbPlanList');
    list.scrollTop = list.scrollHeight;
  }
  function renderXfer(lists) {
    const ready = !!state.ctx;
    const shown = lists ? lists.avail : [];
    const rows = planRowCodes();
    const ticked = [...state.pick.planTicked].filter((k) => rows.includes(k));
    $('plbXAdd').disabled = !(ready && shown.some((e) => state.pick.ticked.has(e.code) && addable(e)));
    $('plbXAddAll').disabled = !(ready && shown.some(addable));
    $('plbXRem').disabled = !ready || !ticked.length;
    $('plbXRem').hidden = !ticked.length;
    $('plbXRemAll').disabled = !ready || !rows.length;
    $('plbXRemAll').hidden = !rows.length;
  }
  // Phones: the two-tab switch above the panels. The choice is kept across every redraw.
  function renderPickTabs(lists) {
    const ready = !!state.ctx;
    $('plbZoneCourses').dataset.tab = state.pickTab;
    const set = (id, name, text, count) => {
      const tab = $(id);
      tab.replaceChildren(text, ' ', el('span', 'ux-tab-count', String(count)));
      tab.classList.toggle('active', state.pickTab === name);
      tab.setAttribute('aria-selected', String(state.pickTab === name));
      tab.tabIndex = state.pickTab === name ? 0 : -1;
    };
    set('plbPickTabAvail', 'avail', T.available, ready && lists ? lists.avail.length : 0);
    // Every row the plan lists (the registered ones are rows too, S7).
    set('plbPickTabPlan', 'plan', T.plan, ready ? planRowCodes().length : 0);
  }
  function setPickTab(name) {
    state.pickTab = name;
    renderCourses();
  }
  function renderCreditsHeader() {
    const load = $('plbPlanLoad');
    const line = $('plbMeterLine');
    const meter = $('plbMeter');
    delete load.dataset.over;                  // "over" is only ever said against a known cap
    delete line.dataset.over;
    const phoneSum = $('plbPhoneSum');
    delete phoneSum.dataset.over;
    if (!state.ctx) { load.textContent = ''; line.textContent = ''; meter.hidden = true; phoneSum.textContent = ''; return; }
    const keep = state.rules.mode === 'keep';
    // Keep: the registered load and the planned courses. Ignore, the registered courses being rows:
    // the registered rows (and load-only hours) the plan still holds, and the courses added.
    const regKeys = new Set(state.converted ? state.converted.regs.map((c) => norm(c.key)) : []);
    const itemCredits = (list) => list.reduce((sum, c) => sum + (Number(c.credits) || 0), 0);
    const reg = keep ? registeredCredits() || 0
      : itemCredits(state.shortlist.filter((c) => regKeys.has(norm(c.course_code)))) + loadOnlyCredits();
    const planned = keep ? planCredits() : itemCredits(state.shortlist.filter((c) => !regKeys.has(norm(c.course_code))));
    const used = reg + planned;
    const cap = state.rules.maxCredits;
    load.textContent = cap === null ? T.credits(used) : T.loadOf(used, cap);
    const parts = [T.plannedN(planned)];
    if (keep || state.converted) parts.push(T.registeredN(reg));
    let text = parts.join(' + ');
    let over = false;
    let overBy = 0;
    let plain = true;      // nothing but what the head and the meter say: for a screen reader
    if (cap !== null) {
      // The limit is the build's. Keep: what the registered courses leave of it is the room for the
      // planned ones (the build's `credit_room`); registered courses that use the whole limit leave
      // no room, and above it they are said to be over it, with what still fits: a swap for a course
      // of the same credits (a change to a registered row makes them editable). Ignore: the limit
      // is never below the load the student holds (the build raises it to that), so the edited plan
      // may hold as much as is registered.
      const held = keep ? reg : (state.converted ? registeredCredits() || 0 : 0);
      const limit = keep ? cap : Math.max(cap, held);
      const room = keep ? Math.max(0, cap - reg) : limit;
      const free = room - (keep ? planned : used);
      const raised = !keep && limit > cap;
      if (free < 0) { over = true; overBy = -free; text += ` · ${T.overLimitN(-free)}`; }
      if (keep && reg > cap) { over = true; text += ` · ${T.regOver(reg - cap)}`; }
      else if (raised) text += `${free > 0 ? ` · ${T.credits(free)} ${T.free2}` : ''} · ${T.capRaised(limit)}`;
      else if (free >= 0 && room === 0) text += ` · ${T.noRoomLeft}`;
      else if (free >= 0) text += ` · ${T.credits(free)} ${T.free2}`;
      plain = !over && !raised && room > 0;
      load.dataset.over = over ? 'true' : 'false';
      line.dataset.over = over ? 'true' : 'false';
      const total = Math.max(limit, used) || 1;
      meter.hidden = false;
      meter.firstChild.style.width = `${(planned / total) * 100}%`;
      meter.lastChild.style.width = `${(reg / total) * 100}%`;
      meter.dataset.over = over ? 'true' : 'false';
    } else meter.hidden = true;
    line.textContent = text;
    line.classList.toggle('visually-hidden', plain);
    const by = overBy || (keep && cap !== null && reg > cap ? reg - cap : 0);
    phoneSum.replaceChildren(...present(el('b', '', load.textContent), by ? ' ' : null, by ? el('span', '', T.overLimitN(by)) : null));
    if (cap !== null) phoneSum.dataset.over = over ? 'true' : 'false';
  }
  // The courses zone, drawn again from the state. Keyboard focus is found again by its action,
  // course and section; where that control has gone it falls to the search box.
  // Ticked sections that the catalogue no longer lists (a rule or a reload changed it) are dropped;
  // a course left with none of its ticked sections is no longer ticked. Only against a loaded list.
  function pruneTicks() {
    const all = state.pick.src === 'all';
    const loaded = all ? state.allCatalog : state.catalog;
    if (!loaded) return;
    for (const [code, ids] of [...state.pick.secs]) {
      const listed = new Set((all ? loaded.get(code) || [] : catalogSections(code)).map((x) => String(x.term_section_id)));
      for (const id of [...ids]) if (!listed.has(id)) ids.delete(id);
      if (!ids.size) { state.pick.secs.delete(code); state.pick.ticked.delete(code); }
    }
    // A course the section list says has no section folds away, words only: its tick goes too, or
    // it would come back ticked when a later list gives it sections.
    if (!all) for (const code of [...state.pick.ticked]) if (sectionsKnown(code) && !catalogSections(code).length) state.pick.ticked.delete(code);
  }
  function renderCourses() {
    const pick = $('plbPick');
    const was = document.activeElement;
    const inPick = was && pick.contains(was) && !was.closest('#plbPop');
    const mark = inPick ? { act: was.dataset.act, code: was.dataset.code, tsid: was.dataset.tsid, id: was.id } : null;
    const ready = !!state.ctx;
    $('plbFind').disabled = !ready;
    if (!ready) { state.focus = null; state.detail = null; state.pick = newPick(); }
    if (ready) pruneTicks();
    const lists = renderAvailable();
    renderSource();
    renderPlanPane();
    renderXfer(ready ? lists : null);
    renderPickTabs(ready ? lists : null);
    renderConvBar();
    renderDetail();
    renderBuildGate();
    restoreFocus(mark);
  }
  function restoreFocus(mark) {
    const want = state.focus;
    state.focus = null;
    let target = null;
    const q = (a, c, t) => document.querySelector(`#plbPick [data-act="${CSS.escape(a)}"][data-code="${CSS.escape(c)}"]${t ? `[data-tsid="${CSS.escape(t)}"]` : ''}`);
    if (want && want.kind !== 'find') target = q(want.kind, norm(want.code));
    else if (!want && mark) {
      if (mark.act && mark.code) target = q(mark.act, mark.code, mark.tsid);
      else if (mark.id) target = document.getElementById(mark.id);
    }
    if (target && !target.disabled && !target.hidden) { target.focus({ preventScroll: true }); return; }
    if ((want || mark) && !$('plbFind').disabled) $('plbFind').focus({ preventScroll: true });
  }
  function addEntries(list, how) {
    const added = [];
    const unknown = [];
    for (const { entry, pins } of list) {
      if (inShortlist(entry.code)) continue;      // already planned: nothing to move
      if (!addable(entry)) { unknown.push(entry.code); continue; }
      const item = makeItem(entry);
      if (pins && pins.length) item.pinned_sections = pins;
      state.shortlist.push(item);
      added.push(item);
      state.pick.ticked.delete(entry.code);
      state.pick.secs.delete(entry.code);
    }
    if (!added.length) {
      if (unknown.length) setStatus('warn', ...T.skippedUnknown(unknown));
      return;
    }
    planChanged();
    setStatus('ok', ...(added.length === 1 ? T.added(added[0].course_code) : [T.addedMany(added.length)]));
    state.focus = how === 'row' ? { kind: 'remove', code: added[0].course_code } : null;
    renderCourses();
    showPlanEnd();
    if (unknown.length) setStatus('warn', ...T.skippedUnknown(unknown, added.length));
    if (how !== 'row' && (document.activeElement === document.body || document.activeElement.disabled)) $('plbFind').focus({ preventScroll: true });
  }
  function removeCoursesFromPlan(codes, how) {
    // A registered row in Keep: the registered courses become editable rows first.
    if (codes.some((code) => isKeptRow(code))) convertRegistered();
    const gone = [];
    for (const code of codes) {
      const at = state.shortlist.findIndex((c) => norm(c.course_code) === norm(code));
      const held = state.loadOnly.findIndex((r) => norm(r.key) === norm(code));
      if (at >= 0) gone.push(...state.shortlist.splice(at, 1));
      else if (held >= 0) gone.push(...state.loadOnly.splice(held, 1).map((r) => ({ course_code: r.key })));
      else continue;
      state.pick.planTicked.delete(norm(code));
      // "Only these" with nothing ticked belonged to the course that has just gone, not to the panel.
      if (state.detail && state.detail.code === norm(code)) delete state.detail.only;
    }
    if (!gone.length) return;
    planChanged();
    const emptied = how === 'all' && !planRowCodes().length && state.converted;
    setStatus('ok', ...(emptied ? [T.convCleared]
      : (gone.length === 1 ? T.removed(shownCode(gone[0].course_code)) : [T.removedMany(gone.length)])));
    state.focus = how === 'row' ? { kind: 'tick', code: gone[0].course_code } : null;
    if (state.build) renderWeek();
    renderCourses();
    if (how !== 'row' && (document.activeElement === document.body || document.activeElement.disabled)) $('plbFind').focus({ preventScroll: true });
  }
  const shownEntries = () => listsFor(state.pick.src).avail;
  function moveTicked() {
    const list = shownEntries().filter((e) => state.pick.ticked.has(e.code)).map((entry) => ({ entry, pins: pinsFor(entry, state.pick.src) }));
    addEntries(list, '');
  }
  function moveAll() {
    addEntries(shownEntries().map((entry) => ({ entry, pins: [] })), '');
  }
  function moveOne(code, onlyPins, how) {
    const entry = shownEntries().find((e) => e.code === code);
    if (!entry) return;
    addEntries([{ entry, pins: pinsFor(entry, state.pick.src) }], onlyPins ? '' : (how || 'row'));
  }
  function setSource(src) {
    if (!SOURCES.includes(src) || src === state.pick.src) return;
    state.pick.src = src;
    state.pick.ticked.clear();
    state.pick.secs.clear();
    state.pick.opened.clear();
    state.pick.blockedOpen = false;
    state.pick.nosecOpen = false;
    state.pick.showAll = false;
    if (src === 'all' && state.allState !== 'ready' && state.allState !== 'loading') loadAllCatalog(state.gen);
    renderCourses();
  }
  function tickCourse(code, on) {
    if (on) state.pick.ticked.add(code);
    else { state.pick.ticked.delete(code); state.pick.secs.delete(code); }
    renderCourses();
  }
  function tickSection(code, tsid, on) {
    const ids = state.pick.secs.get(code) || new Set();
    if (on) { if (ids.size >= MAX_ONLY) { renderCourses(); return; } ids.add(tsid); state.pick.ticked.add(code); }
    else ids.delete(tsid);
    if (ids.size) state.pick.secs.set(code, ids); else state.pick.secs.delete(code);
    renderCourses();
  }
  function planTick(code, on) {
    if (on) state.pick.planTicked.add(code); else state.pick.planTicked.delete(code);
    renderXfer(listsFor(state.pick.src));
  }
  function toggleRequired(code) {
    // A registered row in Keep is shown Required: pressing it makes the registered courses
    // editable, then takes Required off that one.
    const converted = isKeptRow(code) && convertRegistered();
    const item = state.shortlist.find((c) => norm(c.course_code) === code);
    if (!item) return;
    item.must_take = !item.must_take;
    if (state.converted) state.converted.madeRequired.delete(code);   // the adviser's own word from here on
    if (state.build || state.inflight) planChanged();
    state.focus = { kind: 'must', code };
    renderCourses();
    if (converted) {
      renderActions();
      setStatus('ok', ...T.convNotRequired(shownCode(code)));
    }
  }

  /* ── Data: plan and section catalogue ──────────────────────────────────── */
  async function postJson(url, body) {
    const response = await fetch(url, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', 'X-CSRFToken': getCsrfToken() },
      body: JSON.stringify(body),
    });
    let data = null;
    try { data = await response.json(); } catch (err) { data = null; }
    return { response, data };
  }
  async function loadPlan(run) {
    state.planState = 'loading';
    state.planCourses = null;
    state.planCredits = null;
    renderStudent();
    renderCourses();
    try {
      const url = `/report/student-plan/?student_id=${encodeURIComponent(state.ctx.studentId)}`
        + `&eligibility_mode=${encodeURIComponent(state.rules.eligibility)}`
        + `&year=${encodeURIComponent(state.ctx.year)}&term=${encodeURIComponent(state.ctx.term)}`;
      const response = await fetch(url);
      const data = await response.json();
      if (run !== state.gen) return;
      if (!response.ok || !data || data.error) throw new Error('plan');
      const courses = [];
      const electives = [];
      let creditsDone = 0;
      let creditsAll = 0;
      for (const term of data.terms || []) {
        for (const c of term.courses || []) {
          // Every row of the plan counts toward the total; the rows the student has passed toward the first number.
          const hours = Number(c.credit_hours) || 0;
          creditsAll += hours;
          if (String(c.status || '') === 'passed') creditsDone += hours;
          const code = norm(c.course_code);
          if (!code) continue;
          const row = {
            code, name: String(c.course_name || c.description || ''),
            credits: Number(c.credit_hours) || 0, importance: Number(c.importance_score) || 0,
            status: String(c.status || ''), canRegister: !!c.can_register,
          };
          const mapped = Array.isArray(c.electives) ? c.electives : null;
          if (!mapped) courses.push(row);
          // Registered under the elective's own code: nothing says which of the courses it is.
          else if (row.status === 'studying' && !mapped.some((e) => e.status === 'studying')) courses.push({ ...row, canBe: mapped.map((e) => norm(e.course_code)) });
          else if (!mapped.length) courses.push({ ...row, canRegister: false, noCourse: c.electives_used ? T.electiveUsed : T.electiveUnnamed });
          // While one of them is being taken for it, the others stay on offer, and say so.
          else electives.push([row, row.canRegister ? [...mapped, ...(c.other_electives || [])] : mapped]);
        }
      }
      // An elective of the plan (AI1) is no course: the courses mapped to it this term are listed
      // in its place, each once however many electives it can be.
      const byCode = new Map(courses.map((c) => [c.code, c]));
      for (const [slot, mapped] of electives) {
        for (const e of mapped) {
          const code = norm(e.course_code);
          const open = slot.canRegister && !!e.can_register;
          const known = byCode.get(code);
          if (known) {
            if (known.slots) { known.slots.push(slot.code); known.canRegister = known.canRegister || open; }
            continue;
          }
          const course = {
            code, name: String(e.course_name || ''), credits: Number(e.credit_hours) || slot.credits,
            importance: slot.importance, status: String(e.status || ''), canRegister: open,
            slots: [slot.code], missing: Array.isArray(e.missing_prereqs) ? e.missing_prereqs : [],
          };
          byCode.set(code, course);
          courses.push(course);
        }
      }
      state.planCourses = courses;
      state.planCredits = { done: creditsDone, total: creditsAll };
      state.planState = 'ready';
    } catch (err) {
      if (run !== state.gen) return;
      state.planCourses = [];
      state.planCredits = null;
      state.planState = 'error';
      setStatus('warn', T.planFailed);
    }
    renderStudent();
    renderCourses();
    renderWeek();                                   // its classes bear the plan's names of the courses
    loadCatalog(run);
    // A build that was forecast before these rows were known is asked once more, now naming them.
    // The question is settled here: a later reload of the plan never asks. Only a forecast that
    // offers a retry is left open, so that the retry names the rows.
    const build = state.build;
    if (build && build.token && !build.addCodes && build.projection) {
      const live = ['loading', 'ready'].includes(build.projection.state);
      if (state.planState === 'ready' && live && planPool().length) loadProjection(build, true);
      else if (state.planState !== 'ready' || live) build.addCodes = [];
    }
  }
  async function loadCatalog(run) {
    if (!state.ctx) return;
    const mine = ++state.catGen;
    const codes = [...new Set([
      ...planPool().map((c) => c.code), ...state.shortlist.map((c) => norm(c.course_code)),
      ...state.recs.map((r) => norm(r.course_code)).filter(Boolean),
    ])];
    if (!codes.length) { state.catalog = new Map(); state.catalogAsked = new Set(); state.catState = 'ready'; renderCourses(); return; }
    state.catState = 'loading';
    let result = null;
    try {
      const body = {
        student_id: state.ctx.studentId, academic_year: state.ctx.year, term: state.ctx.term,
        course_codes: codes, program_sections_only: state.rules.programOnly,
      };
      // The registered courses as rows: their sections are listed whatever the programme filter
      // says (the server reads which they are).
      if (state.converted) body.include_registered = true;
      result = await postJson('/ops/planner/sections-catalog/', body);
    } catch (err) { result = null; }
    if (run !== state.gen || mine !== state.catGen) return;
    state.catState = result && result.response.ok ? 'ready' : 'error';
    if (!result || !result.response.ok || !result.data || !Array.isArray(result.data.sections)) {
      state.catalog = null;
      state.catalogAsked = new Set();
      state.catState = 'error';
      setStatus('warn', T.sectionsFailed);
    } else {
      const map = new Map();
      for (const section of result.data.sections) {
        const key = courseKeyOf(section);
        if (!map.has(key)) map.set(key, []);
        map.get(key).push(section);
      }
      state.catalog = map;
      state.catalogAsked = new Set(codes);
    }
    renderCourses();
    // The glance's names: the plan (asked just before) brings the curriculum's, the sections the
    // registrar's.
    renderGlance();
    if (state.build) keepingFocus(() => { renderStrip(); renderGuide(); });
  }

  // Source 4 of the picker: every course offered this term, all programmes. One request, made the
  // first time the source is chosen (and again for another student), grouped by course key.
  async function loadAllCatalog(run) {
    if (!state.ctx) return;
    const mine = ++state.allGen;
    state.allState = 'loading';
    state.allCatalog = null;
    renderCourses();
    let result = null;
    try {
      result = await postJson('/ops/planner/sections-catalog/', {
        student_id: state.ctx.studentId, academic_year: state.ctx.year, term: state.ctx.term,
        program_sections_only: false,
      });
    } catch (err) { result = null; }
    if (run !== state.gen || mine !== state.allGen) return;
    if (!result || !result.response.ok || !result.data || !Array.isArray(result.data.sections)) {
      state.allState = 'error';
      setStatus('warn', T.allFailed);
    } else {
      const map = new Map();
      for (const section of result.data.sections) {
        const key = courseKeyOf(section);
        if (!key) continue;
        if (!map.has(key)) map.set(key, []);
        map.get(key).push(section);
      }
      state.allCatalog = map;
      state.allState = 'ready';
    }
    renderCourses();
  }

  /* ── Loading a student ─────────────────────────────────────────────────── */
  // Disabling the button that has the keyboard drops the keyboard on the page: it comes back to
  // Fetch when the load ends, unless the user has moved on meanwhile.
  function releaseFetch() {
    const button = $('plbFetch');
    button.disabled = false;
    const lost = !document.activeElement || document.activeElement === document.body;
    if (state.fetchKeyboard && lost) button.focus();
    state.fetchKeyboard = false;
  }
  async function loadStudent(options) {
    const reuse = !!(options && options.reuse && state.ctx);
    // After an apply in Ignore the board stays as it was built (decision 3): the plan comes back.
    const restore = reuse && options.restore ? options.restore : null;
    const studentId = reuse ? state.ctx.studentId : $('plbStudentId').value.trim();
    const year = reuse ? state.ctx.year : $('plbYear').value.trim();
    const term = reuse ? state.ctx.term : $('plbTerm').value;
    if (!/^\d+$/.test(studentId)) { setStatus('error', T.enterStudent); return; }
    if (!/^\d{4}$/.test(year)) { setStatus('error', T.enterYear); setTermPop(true); return; }

    // Another term has its own usual rule: the page moves to it unless the adviser chose one.
    const chosen = reuse || state.rules.eligibility !== state.defaults.eligibility;
    const eligibility = chosen ? state.rules.eligibility : usualEligibility(year, term);
    const mine = ++state.ctxGen;
    const failed = (line) => {
      releaseFetch();
      $('plbRoot').removeAttribute('aria-busy');
      setStatus('error', line);
      // The page still shows what the last accepted reply brought, so the rule goes back to
      // match it. This also covers a rules reload that a newer, failing fetch overtook.
      if (state.ctx && state.shownElig && state.rules.eligibility !== state.shownElig) {
        state.rules.eligibility = state.shownElig;
        renderRules();
      }
    };
    $('plbRoot').setAttribute('aria-busy', 'true');
    if (document.activeElement === $('plbFetch')) state.fetchKeyboard = true;
    $('plbFetch').disabled = true;             // one load at a time; the newest request frees it
    setStatus('loading', T.loading);
    let result;
    try {
      result = await postJson('/ops/planner/context/', {
        student_id: studentId, academic_year: year, term, eligibility_mode: eligibility,
      });
    } catch (err) {
      if (mine === state.ctxGen) failed(T.failed);  // otherwise a newer request owns the page
      return;
    }
    if (mine !== state.ctxGen) return;         // everything below writes page state
    const { response, data } = result;
    if (!response.ok || !data || data.error || !data.student) {
      const code = data && data.error && data.error.code;
      // A limited role is refused alike for another's student and for a number nobody has.
      const notTheirs = response.status === 403
        && String((data && data.reason_code) || '').startsWith('STUDENT_SCOPE_');
      if (notTheirs) failed(T.notYours);
      else failed(response.status === 404 || code === 'STUDENT_NOT_FOUND' ? T.notFound : T.failed);
      return;
    }
    $('plbRoot').removeAttribute('aria-busy');
    releaseFetch();
    closeEligConfirm(false);
    // Only an accepted student retires the plan and section requests of the one on screen. A
    // fetch that failed above leaves them alive, or their groups would say "loading" for good.
    const run = ++state.gen;
    const previousId = state.student ? String(state.student.student_id) : null;
    // Course colours belong to the student: the same student reloaded keeps them, so a kept
    // (out-of-date) build is still drawn in the colours it was shown in.
    if (previousId !== String(data.student.student_id)) state.hues = {};
    const previousCtx = state.ctx ? { ...state.ctx } : null;
    // Options belong to the student they were built for. The same student reloaded (a rule that
    // reloads the suggestions) keeps them, marked out of date; another student removes them.
    if (reuse && previousId === String(data.student.student_id)) planChanged();
    else {
      // What was said of the last student's build or save goes with them.
      if (!state.inflight) setBuildLine('');
      dropBuild(true);
      state.detail = null;
    }

    state.ctx = { studentId: String(data.student.student_id || studentId), year: String(data.year || year), term: String(data.term || term) };
    state.student = data.student;
    state.baseline = Array.isArray(data.baseline) ? data.baseline : [];
    state.recs = Array.isArray(data.recommendations) ? data.recommendations : [];
    state.filledBy = filledRows(data);
    if (data.eligibility_mode === 'strict' || data.eligibility_mode === 'relaxed') {
      state.rules.eligibility = data.eligibility_mode;
    }
    state.shownElig = state.rules.eligibility;
    state.defaults.eligibility = usualEligibility(state.ctx.year, state.ctx.term);
    // Max credits starts at the student's cap, and is kept while the same student is reloaded
    // (an eligibility change reloads the student and must not undo the number just chosen).
    const cap = finitePositive(data.student.credit_cap);
    state.defaults.maxCredits = cap;
    if (previousId !== String(data.student.student_id)) state.rules.maxCredits = cap;
    // FETCH ADDS NO COURSE (owner, 2026-11-28). Your plan starts as the registered courses (the
    // kept rows) and nothing planned, for every student and in both modes; the recommendations
    // wait in Available ("Recommended for this student"). The recommender proposes a term's worth
    // as if this term's registrations were already done, so prefilling it put 8 credits on top of
    // a full 18-credit registration. A reload (a rule, a save) clears the plan the same way.
    state.shortlist = [];
    // Every load starts in Keep: the registered courses as registered, nothing of an edit kept.
    state.rules.mode = 'keep';
    state.converted = null;
    state.loadOnly = [];
    // After a save in Ignore the plan comes back as built, while the student still holds what it
    // was edited against (a save never changes the registrar's timetable). A student with only a
    // forecast now holds the saved sections themselves: the board reads them back in Keep, where
    // the rows are the plan as saved and nothing is a change against an old forecast.
    if (restore && holdingsSig(heldOnce()) === holdingsSig(restore.converted.regs)) {
      state.rules.mode = 'ignore';
      state.shortlist = restore.shortlist;
      state.loadOnly = restore.loadOnly;
      state.converted = restore.converted;
    }
    closeConvAsk(false);
    state.planCourses = null;
    state.planCredits = null;
    state.catalog = null;
    state.catalogAsked = new Set();
    state.catState = 'idle';
    // The picker starts again on the same source; the whole-term list belongs to this student and term.
    state.pick = { ...newPick(), src: state.pick ? state.pick.src : 'recommended', find: state.pick ? state.pick.find : '' };
    // The whole-term list is kept for the same student and term (an eligibility switch reloads
    // the student, not the term); another student or term fetches it again.
    const sameTerm = !!previousCtx && previousCtx.studentId === state.ctx.studentId
      && previousCtx.year === state.ctx.year && previousCtx.term === state.ctx.term;
    if (!sameTerm) {
      state.allCatalog = null;
      state.allState = 'idle';
      state.allGen += 1;
    }
    $('plbRoot').dataset.loaded = 'true';
    setTermPop(false, $('plbTermPop').contains(document.activeElement));
    $('plbYear').value = state.ctx.year;
    if ([...$('plbTerm').options].some((o) => o.value === state.ctx.term)) $('plbTerm').value = state.ctx.term;
    renderTermBtn();
    setStatus('');
    renderContextChip();
    renderStudent();
    renderRules();
    renderWeek();
    renderCourses();
    renderActions();
    loadPlan(run);
    // A request still on its way belonged to the retired run: ask again; a loaded list stays.
    if (state.pick.src === 'all' && state.allState !== 'ready') loadAllCatalog(run);
    return true;
  }

  /* ── Build, rebuild and apply ──────────────────────────────────────────── */
  function setBuildLine(kind, ...parts) {
    sayIn($('plbBuildLine'), kind, parts);
  }
  // The server's own words for a refusal: {error: {message}} or {error: "text"}; else a fixed line.
  function errorText(data) {
    const e = data && data.error;
    if (e && typeof e === 'object' && e.message) return String(e.message);
    if (typeof e === 'string' && e) return e;
    return T.requestFailed;
  }
  // The session is gone on a redirect to sign-in, a 401, or a 403 that is not one of the app's own
  // refusals (the CSRF failure page). A 403 that carries the server's reason (role, student scope)
  // is a refusal like any other and is shown in the server's words.
  const sessionGone = (response, data) => response.redirected || response.status === 401
    || (response.status === 403 && !(data && typeof data === 'object' && (data.error || data.reason_code)));

  // The options are gone: the plan, the rules or the student they were built from changed. Any
  // reply still in flight is no longer believed. `say` puts the plain line where the options were.
  function dropBuild(say) {
    state.buildGen += 1;
    if (!state.build) return;
    // A review left open lists options that no longer exist: close it and say why. A save that is
    // already on its way is left to finish and report.
    const reviewing = $('plbApplyDialog').open && !state.applying;
    if (reviewing) closeApply();
    state.build = null;
    state.selected = null;
    state.moreOpen = false;
    state.gradWhy = false;
    if (say) setBuildLine('warn', T.planChanged);
    else setBuildLine('');
    renderStrip();
    renderWeek();
    renderCourses();
    renderActions();
    // The button that opened the review is disabled now: put the keyboard on the next step.
    if (reviewing) focusNextStep();
  }

  // The plan or a rule changed: a build in flight was made for the old plan and is not believed;
  // a build on screen stays, marked out of date, and can no longer be applied.
  function planChanged() {
    state.buildGen += 1;
    setStale('changed');
  }
  const staleWords = (kind) => (kind === 'old' ? T.staleOld : T.stale);
  function setStale(kind) {
    const build = state.build;
    if (!build || build.stale === 'changed' || build.stale === kind) return;
    build.stale = kind;
    // A review left open lists a build that can no longer be applied: close it and say why.
    const reviewing = $('plbApplyDialog').open && !state.applying;
    if (reviewing) closeApply();
    setBuildLine('warn', staleWords(kind));
    keepingFocus(() => {
      renderStrip();
      renderWeek();
      renderCourses();
      renderActions();
    });
    if (reviewing) focusNextStep();
  }
  // A redraw replaces the nodes it draws. When the page redraws by itself (the age check runs on
  // a timer, a forecast lands when the server answers) the keyboard must stay where it was: the same
  // control is found again by its id, by its action and course in the table, by the option it
  // stands for in "More options", or by its place among its course's blocks in the week.
  const weekBlocksOf = (code) => [...document.querySelectorAll(`#plbWeek [data-act="week-open"][data-code="${CSS.escape(code)}"]`)];
  function keepingFocus(redraw) {
    const was = document.activeElement;
    const id = was && was.id ? was.id : '';
    const act = was && was.dataset ? was.dataset.act : '';
    const code = was && was.dataset ? was.dataset.code : '';
    const more = was && was.dataset ? was.dataset.more : '';
    const inWeek = act === 'week-open' && code ? weekBlocksOf(code).indexOf(was) : -1;
    redraw();
    if (document.activeElement && document.activeElement !== document.body) return;
    let again = id ? document.getElementById(id) : null;
    if (!again && act && code) {
      again = document.querySelector(`#plbPick [data-act="${CSS.escape(act)}"][data-code="${CSS.escape(code)}"]`);
    }
    if (!again && more) again = document.querySelector(`#plbMoreList [data-more="${CSS.escape(more)}"]`);
    if (!again && inWeek >= 0) again = weekBlocksOf(code)[inWeek] || weekBlocksOf(code)[0] || null;
    if (again && !again.disabled) again.focus({ preventScroll: true });  // a redraw never scrolls the page
  }
  // A build older than 30 minutes is out of date. Checked when Review and apply is pressed, when
  // the page becomes visible again, and once a minute: there is no other timer.
  function checkAge() {
    const build = state.build;
    if (!build || build.stale || Date.now() - build.madeAt < STALE_AFTER_MS) return false;
    setStale('old');
    return true;
  }

  // Why a course was not scheduled. DID_NOT_FIT names the limit and, in keep mode, how much of it the
  // registered courses use (the reply's details since #287); a reply without them reads as before.
  function whyNotScheduled(u) {
    const code = String(u.reason_code || '');
    const detail = Array.isArray(u.details) && isObj(u.details[0]) ? u.details[0] : {};
    const limit = Number(detail.credit_limit);
    if (code === 'DID_NOT_FIT' && Number.isFinite(limit) && limit > 0) {
      const credits = Number(detail.course_credits);
      const kept = Number(detail.registered_credits);
      if (Number.isFinite(credits) && credits > limit) return T.overLimit(credits, limit);
      if (Number.isFinite(kept) && kept > 0) {
        const room = Math.max(0, limit - kept);
        if (room === 0) return T.noRoom(limit, kept);
        if (Number.isFinite(credits) && credits > room) return T.aboveRoom(credits, room, limit, kept);
        return T.besideOthers(limit, kept);
      }
      return T.withinLimit(limit);
    }
    return T.reason[code] || String(u.reason || '') || T.noReason;
  }
  // Why an option has no place for a course of the plan.
  function reasonFor(opt, key) {
    const u = [...(opt.unscheduled || []), ...state.build.unscheduled].find((row) => norm(row.course_code) === key);
    return u ? whyNotScheduled(u) : T.noReason;
  }
  function reasonLines(build) {
    const lines = [];
    // With no room left at all, the lead and the courses' own line say it, with the numbers.
    const noRoom = build.constraints.credit_room === 0;
    for (const f of build.failures) {
      if (noRoom && f.kind === 'max_credits') continue;
      const code = String(f.course_code || '');
      let reason;
      if (IS_AR) reason = f.kind === 'must_take' ? T.failMust : (f.kind === 'pinned_section' ? T.failPinned : T.failCredits);
      else reason = String(f.reason || T.noFeasible);
      lines.push([...(code ? [bdi(code), ': '] : []), reason]);
    }
    const groups = new Map();
    for (const u of build.unscheduled) {
      const why = whyNotScheduled(u);
      if (!groups.has(why)) groups.set(why, []);
      if (u.course_code) groups.get(why).push(String(u.course_code));
    }
    for (const [why, codes] of groups) lines.push(codes.length ? [...T.notScheduledList(codes), ' — ', why] : [why]);
    if (!lines.length && !noRoom) lines.push([T.noFeasible]);
    // An edited plan whose Required rows cannot all be placed: name them, and say what to change.
    const musts = [...new Set(build.failures.filter((f) => f.kind === 'must_take' && f.course_code).map((f) => shownCode(String(f.course_code))))];
    if (build.rules.mode === 'ignore' && musts.length && !build.options.length) lines.push(T.unrequire(musts));
    return lines;
  }
  function applicability() {
    const opt = currentOption();
    const build = state.build;
    if (build && build.stale) return { ok: false, why: null };       // the status line says why
    if (build && build.options.length && !build.rules.programOnly) return { ok: false, why: T.comparisonOnly };
    if (!opt) return { ok: false, why: null };
    if (!optionIds(opt).length) return { ok: false, why: T.nothingToSave };
    return { ok: true, why: null };
  }
  // One filled button at a time. No build, or one out of date: Build. A build that can be applied:
  // Review and apply, with Rebuild beside it as an ordinary button. Anything else (comparison
  // only, nothing to save, the Registered tab): neither.
  function setMain(button, on) {
    button.classList.toggle('btn-primary', on);
    button.classList.toggle('btn-neutral', !on);
  }
  // A build places the courses of the plan (Keep keeps the registered courses as they are; Ignore
  // holds the edited ones as planned rows): with none there it has nothing to place.
  const nothingToBuild = () => !!state.ctx && !state.shortlist.length;
  // Build and the lines about it, read from the plan and the build on screen. The picker redraws
  // this too: moving the first course in (or the last one out) turns Build on or off even when no
  // build is on screen, which is when nothing else redraws the actions.
  function renderBuildGate() {
    const build = $('plbBuild');
    const empty = nothingToBuild();
    const had = document.activeElement === build;
    build.disabled = !state.ctx || empty || state.inflight > 0 || state.applying;
    // The plan emptied under the keyboard (another student, a save, a reload by a rule): the next
    // step is to choose a course, so the keyboard goes to the course search, not nowhere.
    if (had && empty && !$('plbFind').disabled) $('plbFind').focus({ preventScroll: true });
    // Off for want of a course, the button says why (its description while it is off). A status
    // region that stays in the accessibility tree (empty, it takes no room), so the reason is
    // announced when it appears; only a change of words is written.
    const why = $('plbBuildWhy');
    const reason = empty ? T.buildWhy : '';
    if (why.textContent !== reason) why.textContent = reason;
    if (empty) build.setAttribute('aria-describedby', 'plbBuildWhy');
    else if (!state.ctx) build.setAttribute('aria-describedby', 'plbAsk');
    else build.removeAttribute('aria-describedby');
    // A build out of date has a line over the week, but not over an empty plan: there the line
    // above says what to do, and "rebuild" would stand beside a button that cannot.
    const line = $('plbBuildLine');
    const late = state.build && state.build.stale ? staleWords(state.build.stale) : '';
    if (late && empty && line.textContent === late) setBuildLine('');
    else if (late && !empty && !line.textContent) setBuildLine('warn', late);
    // That the options match the courses and rules, for a screen reader: nothing before a build, nor
    // while one runs (a new build retires the last one at once), nor over an empty plan, nor over a
    // build that found no option. Only a change of words is written: a redraw that says the same is
    // not announced again.
    const bstate = $('plbBuildState');
    const current = !!state.build && !state.build.stale && !empty && state.build.options.length > 0;
    const said = current ? T.optionsCurrent : '';
    if (bstate.textContent !== said) bstate.textContent = said;
    if (state.build && state.build.stale) $('plbZoneOptions').dataset.stale = state.build.stale;
    else delete $('plbZoneOptions').dataset.stale;
  }
  // Where the keyboard goes when the button it was on went away (a review closed, a save reloaded
  // the student): Build when it can run, else, with the plan empty, the course search.
  function focusNextStep() {
    const build = $('plbBuild');
    if (!build.disabled) build.focus();
    else if (nothingToBuild() && !$('plbFind').disabled) $('plbFind').focus();
  }
  function renderActions() {
    const building = state.inflight > 0;
    const build = $('plbBuild');
    build.textContent = state.build ? T.rebuild : T.buildFirst;
    renderBuildGate();
    if (building) build.setAttribute('aria-busy', 'true'); else build.removeAttribute('aria-busy');
    const verdict = applicability();
    setMain(build, !state.build || !!state.build.stale);
    setMain($('plbReview'), verdict.ok);
    $('plbReview').disabled = !verdict.ok || building || state.applying;
    const why = $('plbApplyWhy');
    why.textContent = verdict.why || '';
    why.hidden = !verdict.why;
    const stale = !!(state.build && state.build.stale);
    $('plbActs').dataset.stale = stale ? state.build.stale : '';
    if (stale) $('plbReview').setAttribute('aria-describedby', 'plbBuildLine');
    else $('plbReview').removeAttribute('aria-describedby');
    renderWhy();
    renderGuide();
    renderGrad();
    const last = $('plbLastBuild');
    if (state.build) last.replaceChildren(`${T.lastBuild} `, bdi(state.build.at));
    else last.replaceChildren();
    last.hidden = !state.build;
    const note = $('plbBuildNote');
    if (state.build && !state.build.options.length) {
      note.replaceChildren(
        el('p', 'plb-buildnote-lead', state.build.constraints.credit_room === 0 ? T.noRoomUnderLimit : T.noOption),
        el('ul', 'plb-buildnote-list', ...reasonLines(state.build).map((parts) => el('li', '', ...parts))));
      note.hidden = false;
    } else {
      note.replaceChildren();
      note.hidden = true;
    }
    renderSwaps();
  }

  /* ── Suggested swaps ───────────────────────────────────────────────────── */
  // Each course the option on screen leaves out, and which one or two registered sections could
  // change so that it fits, if need be instead of others that the option has
  // (core/services/planner_swaps.py finds them; every option has its own). A build with no option at
  // all has its own list, about what kept it from having one.
  const SWAPS_SHOWN = 3;        // courses with a swap; the rest wait behind a line
  const NOTICED_MINUTES = 30;   // a smaller difference in waiting is none (section_swaps.CLEAR_WAITING)
  const NO_SWAPS = [];
  let swapsDrawn = { list: null, stale: null };
  function swapsNow() {
    const build = state.build;
    if (!build || !state.rules.swap) return NO_SWAPS;
    if (!build.options.length) return build.swaps;
    const opt = currentOption();
    return (opt && opt.swap_suggestions) || NO_SWAPS;
  }
  const boldCode = (code) => el('b', '', bdi(shownCode(code)));
  const swapTo = (row) => T.swapSection(row.section, row.same_times.map((other) => other.section));
  const swapWhen = (row) => {
    const when = whenNodes(row.meetings);
    return when.length ? [' (', ...when, ')'] : [];
  };
  // What comes with it: where the course goes, planned courses that go to another section, and what
  // it does to the week.
  function swapFacts(way) {
    // Where one of several courses goes for it, each leaves another week, and the server says none.
    const days = way.now ? way.after.days_on_campus - way.now.days_on_campus : 0;
    const waiting = way.now ? way.after.idle_minutes - way.now.idle_minutes : 0;
    return [
      ...way.places.map((row) => T.swapPlace(bdi(shownCode(row.course_code)), swapTo(row), swapWhen(row))),
      ...way.moved.map((row) => T.swapAside(bdi(shownCode(row.course_code)), swapTo(row), swapWhen(row))),
      ...(days ? [[T.swapDays(days)]] : []),
      ...(Math.abs(waiting) >= NOTICED_MINUTES ? [T.swapWaiting(waiting)] : []),
      ...(way.also.length ? [T.swapAlso(way.also.map((code) => [bdi(shownCode(code))]))] : []),
    ].flatMap((fact, i) => (i ? ['\u00a0· ', ...fact] : fact));   // no line starts with the dot
  }
  function swapNode(suggestion, way, id, first) {
    const gone = way.instead_of.map((codes) => codes.map((code) => [bdi(shownCode(code))]));
    const lead = first || gone.length > 0;   // a way that costs a course says so wherever it stands
    const moves = T.andList(way.changes.map((row, i) => (
      T.swapMove(bdi(shownCode(row.course_code)), bdi(row.from_section), swapTo(row), swapWhen(row), i === 0, lead))));
    const line = el('p', 'plb-sw-l', ...(lead ? T.swapLead(suggestion.course_codes.map((code) => [boldCode(code)]), gone) : []), ...moves, '.');
    line.id = id;
    const use = el('button', 'btn btn-sm btn-neutral', T.swapUse);
    use.type = 'button';
    use.disabled = !!state.build.stale;
    use.setAttribute('aria-describedby', id);
    use.addEventListener('click', () => useSwap(suggestion, way));
    const facts = swapFacts(way);
    return el('div', 'plb-sw-way', el('div', 'plb-sw-t', line, facts.length ? el('p', 'plb-sw-x', ...facts) : null), use);
  }
  function swapFold(words, ...inside) {
    return el('details', 'plb-sw-more', el('summary', 'plb-open', svg(ICONS.next, 14), words), ...inside);
  }
  function renderSwaps() {
    const list = swapsNow();
    const stale = state.build ? state.build.stale : null;
    // Redrawn only for another list: the forecast that lands later must not close what was opened
    // here, or take the keyboard away.
    if (swapsDrawn.list === list && swapsDrawn.stale === stale) return;
    swapsDrawn = { list, stale };
    const rows = list.filter((suggestion) => suggestion.ways.length).map((suggestion, i) => {
      const [best, ...others] = suggestion.ways.map((way, k) => swapNode(suggestion, way, `plbSw${i}-${k}`, k === 0));
      return el('li', 'plb-sw', best, others.length ? swapFold(T.swapOthers(others.length), ...others) : null);
    });
    const rest = rows.splice(SWAPS_SHOWN);
    if (rest.length) rows.push(el('li', 'plb-sw', swapFold(T.swapsMore(rest.length), el('ul', 'plb-sw-list', ...rest))));
    $('plbSwapsList').replaceChildren(...rows);
    // Said only where everything was looked at: a search that stopped has not found that nothing helps.
    const none = list.filter((suggestion) => suggestion.complete && !suggestion.ways.length)
      .map((suggestion) => T.andList(suggestion.course_codes.map((code) => [bdi(shownCode(code))])));
    $('plbSwapsNone').replaceChildren(...(none.length ? T.swapsNone(none) : []));
    $('plbSwapsSeats').hidden = !rows.length;
    const box = $('plbSwaps');
    box.hidden = !rows.length && !none.length;
    // Beside the week, under the changes of the option, so that the week stays where it is while
    // the tabs are compared. With no option at all, right under the line that says so.
    const above = $(state.build && state.build.options.length ? 'plbSecs' : 'plbBuildNote');
    if (above.nextElementSibling !== box) above.after(box);
  }
  // "Use this swap" is what the adviser would do by hand: the registered courses become rows of the
  // plan, the ones that change take their new section, the course it is for becomes Required, and
  // the options are built again. Back to Keep takes it back, like any change to a registered course.
  function useSwap(suggestion, way) {
    if (!state.build || state.build.stale || state.inflight || state.applying) return;
    convertRegistered();
    const rowOf = (code) => state.shortlist.find((item) => norm(item.course_code) === norm(code));
    for (const change of way.changes) {
      const item = rowOf(change.course_code);
      if (item) item.pinned_sections = [{ term_section_id: Number(change.term_section_id), section: change.section }];
    }
    for (const code of suggestion.course_codes) {
      const item = rowOf(code);
      if (item && !item.must_take) { item.must_take = true; state.converted.madeRequired.add(norm(code)); }
    }
    planChanged();
    setStatus('ok', ...T.swapUsed(
      way.changes.map((change) => [bdi(shownCode(change.course_code)), bdi(change.section)]),
      suggestion.course_codes.map((code) => [bdi(shownCode(code))])));
    renderCourses();
    runBuild(true);
  }

  const methodOf = (opt) => String(opt.method || opt.name || '').charAt(0).toUpperCase();
  // "Why these options": what each method tries to do, how many options it gave, and what was left out.
  function renderWhy() {
    const build = state.build;
    const button = $('plbWhyBtn');
    const panel = $('plbWhy');
    if (!build) state.whyOpen = false;
    $('plbWhyBox').hidden = !build;
    button.hidden = !build;
    button.setAttribute('aria-expanded', String(state.whyOpen));
    panel.hidden = !build || !state.whyOpen;
    if (panel.hidden) { panel.replaceChildren(); return; }
    const lines = [];
    const reasonOf = whyNotScheduled;
    // What the build as a whole left out is said once, below: not again under every option.
    const everywhere = new Set(build.unscheduled.map((u) => `${String(u.course_code || '')}|${reasonOf(u)}`));
    for (const opt of build.options) {
      const groups = new Map();
      for (const u of opt.unscheduled || []) {
        const why = reasonOf(u);
        if (everywhere.has(`${String(u.course_code || '')}|${why}`)) continue;
        if (!groups.has(why)) groups.set(why, []);
        if (u.course_code) groups.get(why).push(String(u.course_code));
      }
      for (const [why, codes] of groups) lines.push([bdi(opt.name), ': ', ...(codes.length ? [...T.notScheduledList(codes), ' — '] : []), why]);
    }
    if (build.failures.length || build.unscheduled.length) lines.push(...reasonLines(build));
    const allPlaced = !lines.length && build.options.length && build.options.every((o) => !unplacedFor(o).length);
    // Each method reads: "Method B (3 options). Looks for a compact week ...".
    panel.replaceChildren(...present(
      el('ul', 'plb-why-list', ...['A', 'B', 'C'].map((letter) => el('li', '',
        el('b', '', ...T.whyMethodName(letter)), ' ',
        el('span', 'plb-why-n', `(${T.whyCount(build.options.flatMap((o) => [o, ...(o.aliases || [])]).filter((o) => methodOf(o) === letter).length)}).`),
        ' ', T.whyMethod[letter]))),
      lines.length ? el('p', 'plb-why-h', T.whyUnscheduled) : null,
      lines.length ? el('ul', 'plb-why-list', ...lines.map((parts) => el('li', '', ...parts))) : null,
      allPlaced ? el('p', 'plb-why-p', T.whyAllPlaced) : null));
  }
  function setWhy(open, focus) {
    state.whyOpen = open;
    renderWhy();
    if (focus) $('plbWhyBtn').focus();
  }

  /* ── Projected graduation ──────────────────────────────────────────────── */
  const isObj = (value) => !!value && typeof value === 'object' && !Array.isArray(value);
  const termLabel = (pos) => `${pos.academic_year}/${pos.term}`;
  // The reply of the projection endpoint, once it is believed; null before, and for any other state.
  function projectionOf() {
    const projection = state.build && state.build.projection;
    return projection && projection.state === 'ready' ? projection : null;
  }
  // What the forecast says about one option: its row, "unavailable" when the reply has none, null when
  // there is no projection to read.
  function forecastFor(name) {
    const projection = projectionOf();
    if (!projection) return null;
    const row = projection.options[name];
    return isObj(row) ? row : { status: 'unavailable' };
  }
  const isComplete = (row) => !!row && row.status === 'complete'
    && Number.isInteger(row.terms_including_planning_term) && row.terms_including_planning_term > 0;
  // "4 terms" in bold, to open the first facts line of a tab or an item; null when the forecast is not complete.
  function termsNode(row) {
    return isComplete(row) ? el('b', 'plb-tab-terms', T.gradTermCount(row.terms_including_planning_term)) : null;
  }
  // What one course does to the SELECTED option's forecast, from the projection's `course_effects`.
  // group 'new' reads what postponing a planned course costs; 'could' what adding one would do.
  // null for anything the reply has no usable effect for (also on Registered, while loading, unavailable).
  function effectFor(code, group) {
    const opt = currentOption();
    const row = opt ? forecastFor(opt.name) : null;
    if (!isComplete(row) || !isObj(row.course_effects)) return null;
    const map = row.course_effects[group === 'new' ? 'postponed' : 'added'];
    const effect = isObj(map) ? map[norm(code)] : null;
    if (!isComplete(effect) || !Number.isInteger(effect.delta_terms)) return null;
    const delta = effect.delta_terms;
    // A course that leaves the graduation term where it is says nothing.
    if (delta === 0) return null;
    if (group === 'new') {
      return delta > 0 ? { text: T.ifPostponed(delta), tone: 'strong', delta } : null;
    }
    return { text: T.gradTiming(delta), tone: delta < 0 ? 'brand' : 'muted', delta };
  }
  function effectNode(code, group) {
    const effect = effectFor(code, group);
    if (!effect) return null;
    const node = el('span', `plb-fxt plb-fxt--${effect.tone} plb-flag`, effect.text);
    node.dataset.fx = group;
    if (state.build && state.build.stale) node.dataset.stale = state.build.stale;
    return node;
  }
  // The planned courses whose postponement costs the most terms (at most two): "AI331 · if postponed: 5 terms".
  function dependsOn() {
    return state.shortlist
      .map((item) => ({ code: norm(item.course_code), effect: effectFor(item.course_code, 'new') }))
      .filter((entry) => entry.effect && entry.effect.delta > 0)
      .sort((a, b) => b.effect.delta - a.effect.delta || (a.code < b.code ? -1 : 1))
      .slice(0, 2);
  }
  const creditList = (row) => (Array.isArray(row.credits_by_term) ? row.credits_by_term.filter(isObj) : []);
  const completionParts = (row) => (row.completion_academic_year && row.completion_term
    ? T.gradTerm(row.completion_academic_year, row.completion_term) : []);
  function resultOf(delta) {
    if (!Number.isInteger(delta)) return null;
    if (delta === 0) return { kind: 'same', text: T.gradSame };
    return { kind: delta < 0 ? 'sooner' : 'later', text: T.gradTiming(delta) };
  }

  /* The sentences behind "Course-level reasons": every code the server can send, in the current page's words. */
  const gradPos = (pos) => (isObj(pos) && pos.academic_year && pos.term ? T.gradTerm(pos.academic_year, pos.term) : []);
  const joinCodes = (codes) => codes.flatMap((code, i) => (i ? [T.comma, bdi(code)] : [bdi(code)]));
  function gradReason(reason) {
    if (!isObj(reason)) return null;
    const course = reason.course_code ? bdi(reason.course_code) : '';
    const related = reason.related_course_code ? bdi(reason.related_course_code) : '';
    const before = gradPos(reason.before);
    const after = gradPos(reason.after);
    switch (reason.code) {
      case 'same_course_set':
        return [IS_AR ? 'يتضمن الخيار المقررات نفسها في التسجيل الحالي.' : 'This option includes the same courses as current registration.'];
      case 'course_moved_earlier':
      case 'course_moved_later':
        return IS_AR ? ['انتقل ', course, ' من ', ...before, ' إلى ', ...after, '.'] : [course, ' moves from ', ...before, ' to ', ...after, '.'];
      case 'prerequisite_moved_earlier':
      case 'prerequisite_moved_later': {
        const earlier = reason.code === 'prerequisite_moved_earlier';
        if (IS_AR) {
          return ['انتقل المتطلب السابق ', course, ' من ', ...before, ' إلى ', ...after, '، وانتقل المقرر ', related,
            earlier ? ' أيضًا إلى فصل أبكر.' : ' أيضًا إلى فصل لاحق.'];
        }
        return ['Prerequisite ', course, ' moves from ', ...before, ' to ', ...after, '. Its dependent course ', related,
          earlier ? ' also moves earlier.' : ' also moves later.'];
      }
      case 'requirement_resolved':
        return IS_AR ? ['أمكن إدراج ', course, ' في التوقع.'] : [course, ' can now be placed in the projection.'];
      case 'requirement_unresolved':
        return IS_AR ? ['تعذّر إدراج ', course, ' في التوقع.'] : [course, ' could not be placed in the projection.'];
      case 'course_added':
        return IS_AR ? ['يتضمن هذا الخيار ', course, ' في فصل التخطيط.'] : ['This option includes ', course, ' in the planning term.'];
      case 'course_removed':
        return IS_AR ? ['يخلو هذا الخيار من ', course, ' في فصل التخطيط.'] : ['This option omits ', course, ' from the planning term.'];
      case 'academic_plan_unavailable':
        return [IS_AR ? 'الخطة الدراسية غير متاحة.' : 'The academic plan is unavailable.'];
      case 'no_registered_timetable':
        return [IS_AR ? 'يلزم وجود جدول مسجّل رسميًا لمقارنة موعد التخرّج.' : 'A registrar timetable is needed to compare graduation dates.'];
      case 'unsupported_planning_term':
        return [IS_AR ? 'يشمل توقع التخرّج الفصلين الدراسيين الأول والثاني فقط.' : 'Graduation forecasts are available for regular terms 1 and 2.'];
      case 'unmet_course_prerequisites': {
        const missing = joinCodes(Array.isArray(reason.missing_prerequisites) ? reason.missing_prerequisites : []);
        return IS_AR
          ? ['لم تكتمل متطلبات ', course, ' قبل فصل التخطيط: ', ...missing, '.']
          : [course, ' requires ', ...missing, ' before the planning term.'];
      }
      case 'section_metadata_unavailable':
        return [IS_AR ? 'بيانات إحدى الشعب غير كافية لحساب التوقع.' : 'Section data is incomplete for this projection.'];
      default:
        return null;
    }
  }
  function gradBlocked(requirement) {
    const code = bdi(requirement.code);
    const prerequisites = Array.isArray(requirement.missing_course_prerequisites) ? requirement.missing_course_prerequisites : [];
    const gates = [];
    if (prerequisites.length) gates.push([IS_AR ? 'المتطلبات السابقة المتبقية ' : 'missing prerequisites ', ...joinCodes(prerequisites)]);
    const hours = requirement.credit_hour_gate ? Number(requirement.credit_hour_gate.remaining) : 0;
    if (hours > 0) gates.push([IS_AR ? `الساعات الإضافية المطلوبة ${hours}` : `${hours} more hours required`]);
    if (requirement.project_sequence_gate) gates.push([IS_AR ? 'قيد تسلسل مقررات المشروع' : 'project sequence requirement']);
    if (!gates.length) return IS_AR ? ['تعذّر إدراج ', code, ' في التوقع.'] : [code, ' could not be placed in the projection.'];
    return [code, ' · ', ...gates.flatMap((gate, i) => (i ? [T.comma, ...gate] : gate))];
  }
  // An option's reasons, then the requirements it cannot place. A "could not be placed" reason is
  // skipped when the same course is listed as a blocked requirement (the current page's rule).
  function gradWhyItems(row) {
    // A requirement with no course code names nothing: it is not listed.
    const blocking = (Array.isArray(row.unresolved_requirements) ? row.unresolved_requirements : [])
      .filter((r) => isObj(r) && r.code);
    const detailed = new Set(blocking.map((r) => r.code));
    const items = (Array.isArray(row.reasons) ? row.reasons : [])
      .filter((r) => !(isObj(r) && r.code === 'requirement_unresolved' && detailed.has(r.course_code)))
      .map(gradReason).filter(Boolean);
    items.push(...blocking.map(gradBlocked));
    return items;
  }

  /* The hours of each term to the last one: the option beside the registration. */
  function gradNote(kind, row) {
    if (kind === 'reg' && row && row.reason_code === 'no_registered_timetable') return T.gradNoReg;
    return row && row.status === 'unresolved' ? T.gradUnresolved : T.gradUnavailable;
  }
  const regForecast = (projection) => (isObj(projection.baseline) ? projection.baseline : { status: 'unavailable' });
  function gradTable(projection) {
    const opt = currentOption();
    const lines = [
      ...(opt ? [{ kind: 'opt', name: bdi(opt.name), row: forecastFor(opt.name) }] : []),
      { kind: 'reg', name: opt ? T.registered : T.fLoad, row: regForecast(projection) },
    ].filter((line) => isComplete(line.row));
    if (!lines.length) return [];
    const lists = lines.map((line) => creditList(line.row));
    const longest = lists.reduce((best, list) => (list.length > best.length ? list : best), []);
    const cell = (tag, kind, ...kids) => {
      const node = el(tag, '', ...kids);
      node.dataset.line = kind;
      if (tag === 'th') node.scope = 'col';
      return node;
    };
    const head = (name) => {
      const node = el('th', '', name);
      node.scope = 'row';
      return node;
    };
    let waits = false;
    const hours = (entry) => {
      if (!entry) return '';
      if (!entry.waiting) return String(Number(entry.credits) || 0);
      waits = true;
      return '–';
    };
    const table = el('table', '',
      el('thead', '', el('tr', '', el('th', '', T.gradTermHead), ...lines.map((line) => cell('th', line.kind, line.name)))),
      el('tbody', '', ...longest.map((entry, i) => el('tr', '', head(bdi(termLabel(entry))),
        ...lines.map((line, k) => cell('td', line.kind, hours(lists[k][i])))))),
      el('tfoot', '',
        el('tr', '', head(T.gradTerms), ...lines.map((line) => cell('td', line.kind, String(line.row.terms_including_planning_term)))),
        el('tr', '', head(T.gradEnds), ...lines.map((line) => cell('td', line.kind, line.row.completion_academic_year
          ? bdi(`${line.row.completion_academic_year}/${line.row.completion_term}`) : T.unknown)))));
    return [table, ...(waits ? [el('p', 'quiet', `– ${T.gradWaiting}`)] : [])];
  }

  // The head of the section: the term the timetable on screen graduates in, and under it how that
  // compares with the registration, or why one of the two cannot be said.
  function renderGradHead(ready) {
    const opt = currentOption();
    const regRow = ready ? regForecast(ready) : null;
    const row = ready && opt ? forecastFor(opt.name) : regRow;
    const done = isComplete(row);
    $('plbGradTop').hidden = !done;
    $('plbGradMic').replaceChildren(...(done ? (opt ? T.gradWith(opt.name) : [T.gradAsRegistered]) : []));
    $('plbGradTerm').replaceChildren(...(done ? completionParts(row) : []));
    const pill = $('plbGradPill');
    const result = opt && done && isComplete(regRow) ? resultOf(row.delta_terms) : null;
    let words = [];
    if (result) words = [result.text];
    else if (ready && !done) words = [gradNote(opt ? 'opt' : 'reg', row)];
    else if (ready && opt && !isComplete(regRow)) words = [`${T.gradAsRegistered}: `, gradNote('reg', regRow)];
    pill.hidden = !words.length;
    pill.replaceChildren(...words);
    if (result) pill.dataset.result = result.kind;
    else delete pill.dataset.result;
  }
  function renderGrad() {
    const grad = $('plbGrad');
    const hadFocus = grad.contains(document.activeElement);
    const line = $('plbGradLine');
    const retry = $('plbGradRetry');
    const whyBtn = $('plbGradWhyBtn');
    const why = $('plbGradWhy');
    const build = state.build;
    const projection = build && build.projection ? build.projection : null;
    const kind = projection ? projection.state : 'none';
    const sayings = {
      none: T.gradNone, loading: T.gradLoading, expired: T.gradExpired, unavailable: T.gradUnavailable,
      busy: T.gradBusy, signedout: T.sessionExpired, ready: '',
    };
    grad.dataset.state = kind;
    if (build && build.stale) grad.dataset.stale = build.stale; else delete grad.dataset.stale;
    line.textContent = sayings[kind] || '';
    line.hidden = kind === 'ready';
    const canRetry = kind === 'unavailable' || kind === 'busy';
    retry.hidden = !canRetry;
    retry.textContent = canRetry ? T.gradRetry : '';

    // What follows the line: the hours of each term, what they assume, and the reasons.
    const ready = kind === 'ready' ? projection : null;
    const table = ready ? gradTable(ready) : [];
    $('plbGradRunway').replaceChildren(...table);
    $('plbGradTerms').hidden = !table.length;
    const asm = $('plbGradAsm');
    const kept = $('plbGradRetained');
    kept.hidden = true;
    asm.replaceChildren();
    kept.replaceChildren();
    let items = [];
    let disclosure = false;
    if (ready) {
      const opt = currentOption();
      const row = opt ? forecastFor(opt.name) : null;
      // The assumptions explain a forecast: without one there is nothing for them to explain.
      const drawn = table.length > 0;
      const cap = Number.isFinite(Number(ready.cap)) && Number(ready.cap) > 0 ? Number(ready.cap) : 18;
      const planning = isObj(ready.planning) && ready.planning.academic_year && ready.planning.term
        ? termLabel(ready.planning)
        : (state.ctx ? `${state.ctx.year}/${state.ctx.term}` : '');
      asm.hidden = !drawn;
      if (drawn) asm.replaceChildren(...T.gradAssumes(planning, cap));
      const keptText = drawn
        ? { expected_plan: T.gradRetainedExpected, working_timetable: T.gradRetainedWorking }[ready.retainedKind]
        : '';
      kept.hidden = !keptText;
      kept.textContent = keptText || '';
      if (opt) {
        items = gradWhyItems(row);
        // A complete forecast keeps its reasons behind the button; one that failed lists them at once.
        disclosure = isComplete(row) && items.length > 0;
      }
    }
    whyBtn.hidden = !disclosure;
    whyBtn.setAttribute('aria-expanded', String(state.gradWhy));
    whyBtn.replaceChildren(svg(ICONS.next, 14), T.gradReasons);
    const open = items.length > 0 && (disclosure ? state.gradWhy : true);
    why.hidden = !open;
    why.replaceChildren(...(open ? items.map((parts) => el('li', '', ...parts)) : []));
    renderGradHead(ready);

    // A control that was just hidden took the keyboard with it: keep it in the section.
    if (hadFocus) {
      const here = document.activeElement;
      if (!here || !grad.contains(here) || here.closest('[hidden]')) {
        const next = [retry, whyBtn, line].find((node) => !node.closest('[hidden]')) || grad;
        next.focus();
      }
    }
  }
  function setGradWhy(open, focus) {
    state.gradWhy = open;
    renderGrad();
    if (focus && !$('plbGradWhyBtn').hidden) $('plbGradWhyBtn').focus();
  }

  // One request per build: the options kept on screen are forecast from the build's own signed token.
  // A reply is believed only if its build is still on screen and it answers the newest request for
  // it. It is NOT tied to buildGen: a plan or rule change only marks the build out of date, and the
  // forecast of the options still shown must still arrive.
  // `quiet` is the second request of a build first forecast before its "Could be added" rows were
  // known: a forecast already on screen stays there and is replaced only by a good reply.
  async function loadProjection(build, quiet) {
    const run = (build.projRun += 1);
    const kept = quiet && build.projection && build.projection.state === 'ready' ? build.projection : null;
    if (!kept) {
      build.projection = { state: 'loading' };
      renderGrad();
    }
    // "What if" the first six "Could be added" rows, in the table's order, were added. Fixed when the
    // build is first forecast: a later change to the list does not re-ask, a retry asks the same.
    // While the plan is still loading there are no rows to name: loadPlan() asks again once it has them.
    if (!build.addCodes && state.planState !== 'loading') build.addCodes = planPool().slice(0, 6).map((c) => c.code);
    const body = { token: build.token };
    if (build.addCodes && build.addCodes.length) body.add = build.addCodes;
    let result = null;
    try { result = await postJson('/ops/planner/graduation-projection/', body); } catch (err) { result = null; }
    if (state.build !== build || run !== build.projRun) return;
    let next = { state: 'unavailable' };
    if (result) {
      const { response, data } = result;
      if (sessionGone(response, data)) next = { state: 'signedout' };
      else if (response.status === 409) next = { state: 'expired' };
      else if (response.status === 429) next = { state: 'busy' };
      else if (response.ok && isObj(data) && data.ok && isObj(data.baseline) && isObj(data.options)) {
        next = {
          state: 'ready',
          baseline: data.baseline,
          options: data.options,
          retainedKind: data.retained_baseline_kind || null,
          cap: data.future_max_credits_per_term,
          planning: data.planning_term,
        };
      }
    }
    // The forecast on screen stays unless a good reply replaces it, or the session has gone.
    if (kept && next.state !== 'ready' && next.state !== 'signedout') return;
    build.projection = next;
    keepingFocus(() => {
      renderStrip();
      renderTab(weekModel(registeredMeetings()));
      renderCourses();
      renderActions();
    });
  }

  // Exactly the body the current page posts for the same choices (page-planner.js, runBuilderRequest).
  function buildBody() {
    return {
      student_id: state.ctx.studentId,
      academic_year: state.ctx.year,
      term: state.ctx.term,
      mode: state.rules.mode,
      eligibility_mode: state.rules.eligibility,
      swap: true,                 // always asked for: the rule shows them (commitRules)
      program_sections_only: state.rules.programOnly,
      allow_full_sections: state.rules.allowFull,
      max_credits: Number(state.rules.maxCredits || 0),
      shortlist: state.shortlist,
      baseline: state.baseline,
      // Ignore: the registered courses held as load only (the server checks each one is).
      ...(state.rules.mode === 'ignore' ? { registered_load_only: state.loadOnly.filter((r) => finitePositive(r.credits)).map((r) => r.key) } : {}),
    };
  }
  // `toOption`: the keyboard was on something this build takes away, and goes to the option it makes.
  async function runBuild(toOption) {
    if (!state.ctx || state.inflight > 0 || state.applying || nothingToBuild()) return;
    const button = $('plbBuild');
    const hadFocus = document.activeElement === button;
    state.inflight += 1;
    // A new build retires the last one; the Registered week is what shows meanwhile.
    state.build = null;
    state.selected = null;
    state.moreOpen = false;
    state.whyOpen = false;
    state.gradWhy = false;
    const gen = ++state.buildGen;
    const rules = { mode: state.rules.mode, programOnly: state.rules.programOnly, maxCredits: state.rules.maxCredits };
    const shortlist = JSON.parse(JSON.stringify(state.shortlist));
    // What the options are compared with (Changes against the registration): the registered
    // courses and the load-only rows as they were when this build was asked for.
    const registered = state.converted ? JSON.parse(JSON.stringify(state.converted.regs)) : [];
    const loadOnly = JSON.parse(JSON.stringify(state.loadOnly));
    const body = buildBody();
    setBuildLine('busy', T.building);
    renderStrip();
    renderWeek();
    renderCourses();
    renderActions();
    let result = null;
    try { result = await postJson('/ops/planner/build/', body); } catch (err) { result = null; }
    state.inflight -= 1;
    try {
      if (gen !== state.buildGen) {
        // The plan, the rules or the student changed while this ran: its answer is not for this page.
        if (state.inflight === 0) setBuildLine('warn', T.planChanged);
        return;
      }
      if (!result) { setBuildLine('error', T.buildFailed); return; }
      const { response, data } = result;
      if (sessionGone(response, data)) { setBuildLine('error', T.sessionExpired); return; }
      if (response.status === 429) { setBuildLine('error', T.tooMany); return; }
      if (!data || typeof data !== 'object') { setBuildLine('error', T.buildFailed); return; }
      if (data.error) { setBuildLine('error', errorText(data)); return; }
      if (!response.ok) { setBuildLine('error', T.buildFailed); return; }
      const summary = data.summary || {};
      const options = Array.isArray(data.options) ? data.options : [];
      const feasible = Boolean(summary.best_feasible && options.length);
      const now = new Date();
      const distinct = feasible ? distinctOptions(options) : [];
      state.build = {
        options: distinct,
        shortlist,
        rules,
        registered,
        loadOnly,
        madeAt: now.getTime(),
        stale: null,
        at: `${String(now.getHours()).padStart(2, '0')}:${String(now.getMinutes()).padStart(2, '0')}`,
        failures: Array.isArray(summary.hard_constraint_failures) ? summary.hard_constraint_failures : [],
        unscheduled: Array.isArray(data.unscheduled) ? data.unscheduled : [],
        swaps: Array.isArray(data.swap_suggestions) ? data.swap_suggestions : [],
        constraints: isObj(data.constraints) ? data.constraints : {},
        token: typeof data.graduation_projection_token === 'string' ? data.graduation_projection_token : '',
        projection: null,
        projRun: 0,
      };
      // The tabs are laid out now, in the order WITHOUT the terms key (no forecast yet), and keep
      // that layout for the build: the forecast moves only the Suggested label and the guidance.
      state.build.options = rankOptions(distinct, false);
      state.selected = state.build.options.length ? String(state.build.options[0].name) : null;
      setBuildLine('');
      renderStrip();
      renderWeek();
      renderCourses();
      // The forecast of what the page kept; no options or no token: no request.
      if (state.build.options.length && state.build.token) loadProjection(state.build);
    } finally {
      renderActions();
      if (!state.inflight && (hadFocus || document.activeElement === document.body) && !button.disabled) {
        const tab = toOption && state.selected !== null ? $(tabId(state.selected)) : null;
        if (tab) tab.focus({ preventScroll: true }); else button.focus();
      }
    }
  }

  function openApply() {
    if (checkAge()) return;
    const opt = currentOption();
    if (!opt || !applicability().ok || state.applying) return;
    const build = state.build;
    $('plbApplyTitle').replaceChildren(...(IS_AR ? ['مراجعة وتطبيق الخيار ', bdi(opt.name)] : ['Review and apply option ', bdi(opt.name)]));
    $('plbApplySub').replaceChildren(bdi(`${state.ctx.studentId} · ${state.ctx.year}/${state.ctx.term}`));
    $('plbApplyList').replaceChildren(...(opt.mappings || []).filter((m) => m.term_section_id).map((m) => {
      const key = courseKeyOf(m) || String(m.course_code || '');
      const item = build.shortlist.find((c) => norm(c.course_code) === key);
      return el('li', 'plb-apply-row',
        el('span', '', el('b', 'plb-code', bdi(key)), ...(m.section ? [' ', bdi(String(m.section).trim())] : []), ' ', nameNode('', key, item && item.course_name)),
        el('span', 'plb-apply-when', ...whenNodes(m.meetings)));
    }));
    const registered = registeredCourses();
    const changes = changesOf(opt);
    let said = T.droppedRegistered;
    if (build.rules.mode === 'keep') {
      said = el('span', '', T.keptRegistered(registered.length), ' ',
        ...registered.flatMap((c, i) => (i ? [' · ', bdi(c.code)] : [bdi(c.code)])));
    } else if (changes) said = el('span', '', T.applyConverted, ' ', T.chgLead, ...changesNodes(changes));
    $('plbApplyReg').replaceChildren(said);
    $('plbApplyWarn').textContent = T.replaceWarn;
    const err = $('plbApplyErr');
    err.textContent = '';
    err.hidden = true;
    renderApplyButtons();
    const dialog = $('plbApplyDialog');
    if (typeof dialog.showModal === 'function') dialog.showModal();
    else dialog.setAttribute('open', '');
    $('plbApplyCancel').focus();
  }
  function closeApply() {
    const dialog = $('plbApplyDialog');
    if (typeof dialog.close === 'function') { if (dialog.open) dialog.close(); } else dialog.removeAttribute('open');
  }
  function renderApplyButtons() {
    $('plbApplyGo').disabled = state.applying;
    $('plbApplyGo').textContent = state.applying ? T.saving : T.apply;
    if (state.applying) $('plbApplyGo').setAttribute('aria-busy', 'true'); else $('plbApplyGo').removeAttribute('aria-busy');
    $('plbApplyCancel').disabled = state.applying;
  }
  async function runApply() {
    if (state.applying) return;                     // a second click cannot post twice
    checkAge();
    const opt = currentOption();
    if (!opt || !applicability().ok) {
      // Nothing applicable is left to save (the options went, or went out of date, while this
      // was open): never go quiet. A stale build already says why in the status line.
      closeApply();
      if (!(state.build && state.build.stale)) setBuildLine('warn', T.planChanged);
      return;
    }
    const savedIds = optionIds(opt);
    const ctx = { ...state.ctx };
    state.applying = true;
    renderApplyButtons();
    renderActions();
    // Exactly the body the current page posts (page-planner.js, the applyOption handler).
    const body = {
      student_id: ctx.studentId,
      academic_year: ctx.year,
      term: ctx.term,
      term_section_ids: optionIds(opt),
      confirm_replace: true,
    };
    // An edited plan says so, and which registered courses the adviser took out of it: the clash
    // check sets their registrar rows aside (and those of the courses this option places).
    const built = state.build;
    const edited = built.rules.mode === 'ignore';
    const changes = changesOf(opt);
    if (edited) {
      body.mode = 'ignore';
      body.dropped_registered = (built.registered || []).map((c) => norm(c.key)).filter((key) => (
        !built.shortlist.some((it) => norm(it.course_code) === key) && !(built.loadOnly || []).some((r) => norm(r.key) === key)));
    }
    // After the save the board stays as built (decision 3): the plan comes back after the reload.
    const restore = edited && state.converted ? {
      shortlist: JSON.parse(JSON.stringify(state.shortlist)),
      loadOnly: JSON.parse(JSON.stringify(state.loadOnly)),
      converted: JSON.parse(JSON.stringify(state.converted)),
    } : null;
    const refuse = (line) => {
      state.applying = false;
      const err = $('plbApplyErr');
      err.textContent = line;
      err.hidden = false;
      renderApplyButtons();
      renderActions();
    };
    let result = null;
    try { result = await postJson('/ops/planner/save-student-sections/', body); } catch (err) { result = null; }
    if (!result) { refuse(T.saveFailed); return; }
    const { response, data } = result;
    if (sessionGone(response, data)) { refuse(T.sessionExpired); return; }
    if (!data || typeof data !== 'object') { refuse(T.saveFailed); return; }
    if (data.error) { refuse(errorText(data)); return; }
    if (!response.ok) { refuse(T.saveFailed); return; }

    // Saved. What the write took away and what it clashes with is said, as the current page does.
    const removed = Array.isArray(data.removed) ? data.removed : [];
    const clashes = Array.isArray(data.clashes_with_registered) ? data.clashes_with_registered : [];
    state.applying = false;
    renderApplyButtons();
    closeApply();
    dropBuild(false);
    // Where the plan went: the sections are saved as the student's planned (working) timetable.
    // The registered rows are not touched, and the registrar's rows outrank these when the page
    // reads the student back (Snapshot.EFFECTIVE), so a student with registrations looks unchanged.
    const sentences = [T.savedWhere(savedIds.length, ctx.year, ctx.term)];
    if (removed.length) {
      sentences.push([T.removedPlanned(removed.length), ' (',
        ...removed.flatMap((x, i) => [i ? ', ' : '', bdi(`${x.course_code || ''} ${x.section || ''}`.trim())]), ').']);
    }
    if (clashes.length) {
      sentences.push([T.clashSaved(clashes.length), ' (',
        ...clashes.flatMap((x, i) => [i ? ', ' : '', bdi(`${x.course_code || ''} ${x.section || ''} · ${x.clashes_with || ''}`.trim())]), ').']);
    }
    // The registrar's timetable is unchanged; what the option changes against it is said.
    if (changes) sentences.push([T.chgLead, ...changesNodes(changes), '.']);
    setBuildLine('busy', T.loading);
    const reloaded = state.ctx && state.ctx.studentId === ctx.studentId ? await loadStudent({ reuse: true, restore }) : false;
    if (reloaded) {
      // With no registrar timetable the saved sections are what this page reads back as the week.
      if (state.baseline.some((row) => String(row.source || '') === 'planner')) sentences.splice(1, 0, [T.savedShown]);
      const said = sentences.flatMap((parts, i) => (i ? [' ', ...parts] : parts));
      setBuildLine(removed.length || clashes.length ? 'warn' : 'ok', ...said);
      setStatus('ok', T.saved);
    } else {
      setBuildLine('warn', T.savedNoReload);
    }
    renderActions();
    // The keyboard goes on to the next step (Keep starts again from the registered courses, so a
    // save leaves the plan empty).
    focusNextStep();
  }

  /* ── The course detail panel ───────────────────────────────────────────── */
  function detailInfo() {
    const d = state.detail;
    if (!d) return null;
    const item = state.shortlist.find((c) => norm(c.course_code) === d.code);
    if (item) return { inPlan: true, item, name: courseName(item.course_code, item.course_name), credits: Number(item.credits) || 0 };
    return null;
  }
  function sectionClashes(section) {
    const registered = registeredMeetings();
    return (section.meetings || []).some((mm) => {
      const day = normDay(mm.day);
      const st = toMins(mm.start_time);
      const en = toMins(mm.end_time);
      return !!day && st !== null && en !== null && en > st
        && registered.some((r) => r.day === day && st < r.en && r.st < en);
    });
  }
  // The sections the student holds: their own is never full or unusable for them.
  const ownSections = () => new Set(planRegistered().map((c) => String(c.tsid)).filter((id) => id && id !== 'null'));
  // Ignore: the Required rows pinned to one section that this section would clash with.
  function requiredClashes(section) {
    if (state.rules.mode !== 'ignore') return [];
    const own = courseKeyOf(section);
    const mine = (section.meetings || []).map((mm) => ({ day: normDay(mm.day), st: toMins(mm.start_time), en: toMins(mm.end_time) }))
      .filter((m) => m.day && m.st !== null && m.en !== null && m.en > m.st);
    const out = [];
    for (const item of state.shortlist) {
      const pins = pinsOf(item);
      if (!item.must_take || pins.length !== 1 || norm(item.course_code) === own) continue;
      const other = findSection(pins[0].term_section_id);
      if (!other) continue;
      const hit = (other.meetings || []).some((mm) => {
        const day = normDay(mm.day);
        const st = toMins(mm.start_time);
        const en = toMins(mm.end_time);
        return day && st !== null && en !== null && mine.some((m) => m.day === day && m.st < en && st < m.en);
      });
      if (hit) out.push(`${shownCode(item.course_code)} ${pinLabel(pins[0])}`);
    }
    return out;
  }
  // What the panel says about one section.
  function sectionModel(section) {
    const cap = sectionCapacity(section);
    const own = ownSections().has(String(section.term_section_id));
    const reasons = [];
    if (cap.known && cap.full && !state.rules.allowFull && !own) reasons.push(T.cannotFull);
    const clash = state.rules.mode === 'keep' && sectionClashes(section);
    if (clash) reasons.push(T.cannotClash);
    const taken = finiteNonNegative(section.registered_count);
    const max = finiteNonNegative(section.available_capacity);
    let seats = null;
    // The student's own section is never "full" for them: its seats are said as a count.
    if (cap.known) seats = cap.full && !own ? T.seatsFull : T.seatsTaken(taken, max);
    const options = state.build
      ? state.build.options.filter((o) => (o.mappings || []).some((m) => String(m.term_section_id) === String(section.term_section_id))).map((o) => o.name)
      : [];
    return {
      id: String(section.term_section_id), label: String(section.section || '').trim(), cap, clash, reasons, seats,
      when: whenNodes(section.meetings), programmes: programmesOf(section), options, own,
      requiredClash: requiredClashes(section),
    };
  }
  // The allowed sections of a course: [{term_section_id, section}], at most MAX_ONLY.
  const MAX_ONLY = 6;
  const pinsOf = (item) => (item && Array.isArray(item.pinned_sections) ? item.pinned_sections : []);
  const pinLabel = (pin) => String(pin.section || '').trim() || '?';
  // A course's sections as the panel lists them (and as a request keeps them).
  function sortedSections(code) {
    return catalogSections(code).slice().sort((a, b) => String(a.section || '').localeCompare(String(b.section || ''), 'en', { numeric: true }));
  }
  // `ticked`: this section is one of the allowed ones; `atMax`: six are ticked already.
  function sectionRow(model, ticked, atMax, numbers) {
    const row = el('label', 'plb-dt-sec');
    const usable = !model.reasons.length;
    const input = el('input', 'plb-dt-radio');
    input.type = 'checkbox';
    input.name = 'plbOnly';
    input.value = model.id;
    input.dataset.fk = `sec-${model.id}`;
    input.checked = ticked;
    input.disabled = !ticked && (!usable || atMax);   // a tick that became unusable stays, flagged
    const flags = [];
    // A section that cannot be used says why in a sentence below: a word saying the same is noise.
    if (model.own) flags.push(el('span', 'plb-flag plb-flag--own', T.ownSection));
    if (usable && model.cap.known && model.cap.full && !model.own) flags.push(el('span', 'plb-flag plb-flag--bad', T.seatsFull));
    if (fewSeats(model.cap) && !model.own) flags.push(el('span', 'plb-flag plb-flag--warn', T.seatsLeft(model.cap.remaining)));
    if (usable && model.clash) flags.push(el('span', 'plb-flag plb-flag--bad', T.clashFlag));
    for (const label of model.requiredClash) flags.push(el('span', 'plb-flag plb-flag--warn', ...T.clashRequired(label)));
    if (model.options.length) flags.push(el('span', 'plb-flag', ...T.inOptions(model.options)));
    row.dataset.tsid = model.id;
    if (!usable) row.dataset.unusable = 'true';
    if (model.own) row.dataset.own = 'true';
    const seats = model.seats || (numbers ? T.seatsUnknown : null);
    row.append(input,
      el('span', 'plb-dt-sec-body',
        el('span', 'plb-dt-sec-main', el('b', '', bdi(model.label || '?')), model.when.length ? ' ' : null, ...model.when),
        el('span', 'plb-dt-sec-seats', ...T.forProgrammes(model.programmes), seats ? ` · ${seats}` : null),
        flags.length ? el('span', 'plb-dt-flags', ...flags.flatMap((flag, i) => (i ? [' ', flag] : [flag]))) : null,
        !usable ? el('span', 'plb-dt-why', ticked ? T.tickBroken : null, model.reasons.join(' ')) : null));
    return row;
  }
  // One of the two mode radios: "Any section" and "Only these".
  function modeRow(value, label, hint, checked) {
    const row = el('label', 'plb-dt-sec');
    const input = el('input', 'plb-dt-radio');
    input.type = 'radio';
    input.name = 'plbMode';
    input.value = value;
    input.checked = checked;
    input.dataset.fk = value;
    row.append(input, el('span', 'plb-dt-sec-body', el('b', 'plb-dt-sec-main', label), hint ? el('span', 'plb-dt-sec-seats', hint) : null));
    return row;
  }
  function renderDetail() {
    const aside = $('plbPop');
    const inside = aside.contains(document.activeElement);
    const focusKey = inside ? (document.activeElement.dataset.fk || 'title') : null;
    const info = detailInfo();
    if (!info) {
      state.detail = null;
      aside.hidden = true;
      aside.replaceChildren();
      markPlanRows();
      markOpenBlocks();
      syncAlt();
      // Focus was inside a popover that has gone: put it on the search box.
      if (inside && !$('plbFind').disabled) $('plbFind').focus();
      return;
    }
    const code = state.detail.code;
    const item = info.item || null;
    const pins = pinsOf(item);
    const tickedIds = new Set(pins.map((p) => String(p.term_section_id)));
    const atMax = pins.length >= MAX_ONLY;
    // "Only these" shows once a section is ticked, or once the adviser asked for it in this opening.
    const only = !!item && (pins.length > 0 || state.detail.only === true);
    const title = el('h3', 'plb-dt-title', bdi(shownCode(code)), info.name ? ' ' : null, info.name ? el('span', 'plb-dt-nm', isolate(info.name)) : null);
    title.id = 'plbDetailTitle';
    title.tabIndex = -1;
    title.dataset.fk = 'title';
    const close = el('button', 'plb-ib plb-dt-close', svg(ICONS.x, 16));
    close.type = 'button';
    close.setAttribute('aria-label', T.close);
    close.dataset.act = 'dt-close';
    close.dataset.fk = 'close';
    const parts = [el('div', 'plb-dt-head', title, close)];
    const effect = effectNode(code, 'new');
    if (effect) parts.push(el('p', 'plb-dt-fx', effect));

    const list = (state.catalog || state.allCatalog ? catalogSections(code) : null);
    const group = el('fieldset', 'plb-dt-group');
    group.append(el('legend', 'visually-hidden', T.detailSections));
    group.append(modeRow('any', T.anySectionOpt, T.anySectionHint, !only), modeRow('only', T.onlyOpt, null, only));
    // While the catalogue is on its way (it reloads when the registered courses become rows) the
    // list is loading, never "no sections".
    // A list from before the reload is not shown either: it can lack the registered sections.
    const loading = state.catState === 'loading';
    if (loading) group.append(el('p', 'plb-dt-hint', T.loadingSections));
    else if (list === null) group.append(el('p', 'plb-dt-hint', T.noCatalog));
    else if (!list.length) group.append(el('p', 'plb-dt-hint', T.noSections));
    else {
      const numbers = seatNumbers(list);
      for (const section of sortedSections(code)) {
        group.append(sectionRow(sectionModel(section), tickedIds.has(String(section.term_section_id)), atMax, numbers));
      }
      if (!numbers) group.append(el('p', 'plb-dt-hint', T.noSeatNumbers));
    }
    // A ticked section that is not in the list any more is flagged, never silently dropped (once
    // the list is in: while it loads, nothing is known to be gone).
    const listed = new Set((list || []).map((section) => String(section.term_section_id)));
    for (const pin of loading ? [] : pins) {
      const id = String(pin.term_section_id);
      if (listed.has(id)) continue;
      const gone = el('label', 'plb-dt-sec');
      gone.dataset.unusable = 'true';
      gone.dataset.tsid = id;
      const input = el('input', 'plb-dt-radio');
      input.type = 'checkbox';
      input.name = 'plbOnly';
      input.value = id;
      input.checked = true;
      input.dataset.fk = `sec-${id}`;
      gone.append(input, el('span', 'plb-dt-sec-body',
        el('b', 'plb-dt-sec-main', bdi(pinLabel(pin))), el('span', 'plb-dt-why', T.tickGone)));
      group.append(gone);
    }
    if (info.inPlan && only) {
      // What "Only these" means right now is said with the radio, not only printed under the list.
      const note = el('p', 'plb-dt-hint plb-dt-note', pins.length ? T.onlyPicks : T.onlyNone);
      note.id = 'plbOnlyNote';
      group.append(note);
      const said = [note.id];
      if (atMax) {
        const most = el('p', 'plb-dt-hint plb-dt-note', T.sixMax);
        most.id = 'plbOnlyMax';
        group.append(most);
        said.push(most.id);
      }
      group.querySelector("input[name='plbMode'][value='only']").setAttribute('aria-describedby', said.join(' '));
    }
    parts.push(group);

    aside.replaceChildren(...parts);
    aside.hidden = false;
    placePop();
    markPlanRows();
    markOpenBlocks();
    syncAlt();
    if (focusKey) {
      const nodes = [...aside.querySelectorAll('[data-fk]')];
      let target = nodes.find((n) => n.dataset.fk === focusKey && !n.disabled);
      // A box that became disabled (or went) hands the keyboard to the mode radio.
      if (!target && focusKey.startsWith('sec-')) target = nodes.find((n) => n.dataset.fk === (only ? 'only' : 'any'));
      (target || title).focus();
    }
  }
  // `fromBlock` is the week block that opened the panel, when one did: closing returns there.
  function openDetail(code, fromBlock) {
    const key = norm(code);
    // The section control of a registered row in Keep: the registered courses become editable
    // rows first, then its menu opens (Escape leaves them editable; Back to Keep is one click away).
    const converted = isKeptRow(key) && convertRegistered();
    const item = state.shortlist.find((c) => norm(c.course_code) === key);
    if (!item) return;
    state.detail = {
      code: key,
      name: String(item.course_name || ''),
      credits: Number(item.credits) || 0,
      weekAt: fromBlock ? weekBlocksOf(fromBlock.dataset.code).indexOf(fromBlock) : -1,
      weekCode: fromBlock ? fromBlock.dataset.code : '',
    };
    // From the week the planned row is brought into view first: the popover hangs under its button,
    // in the list that a phone may not be showing.
    if (fromBlock) setPickTab('plan');
    const row = document.querySelector(`#plbPlanList .plb-prow[data-code="${CSS.escape(key)}"]`);
    if (fromBlock && row) row.scrollIntoView({ block: 'nearest' });
    if (converted) {
      renderCourses();
      renderActions();
      setStatus('ok', ...T.convSection(shownCode(key)));
    } else renderDetail();
    $('plbDetailTitle').focus({ preventScroll: true });
  }
  // Closing redraws the popover and the open marks only: a click that closes it by landing elsewhere
  // must find the node it hit still in place.
  function closeDetail(returnFocus) {
    const was = state.detail;
    state.detail = null;
    renderDetail();
    if (!returnFocus || !was) return;
    // Back to where it was opened from: the week block, else the row's button.
    const block = was.weekAt >= 0 ? weekBlocksOf(was.weekCode)[was.weekAt] : null;
    const button = block || document.querySelector(`#plbPlanList [data-act="detail"][data-code="${CSS.escape(was.code)}"]`);
    if (button) button.focus();
  }
  function markPlanRows() {
    const open = state.detail ? state.detail.code : null;
    for (const row of document.querySelectorAll('#plbPlanList .plb-prow[data-code]')) {
      const on = open !== null && row.dataset.code === open;
      if (on) row.dataset.open = 'true'; else delete row.dataset.open;
      const button = row.querySelector('.plb-secbtn');
      if (button) button.setAttribute('aria-expanded', String(on));
    }
  }
  // The popover hangs under its course's section button, or above it when the room below is too small
  // (to the end of the courses column, or of the window where more of the page follows under them);
  // failing both it takes the larger side and scrolls inside. It starts inside the column and may
  // reach over the week.
  function placePop() {
    const pop = $('plbPop');
    const row = state.detail ? document.querySelector(`#plbPlanList .plb-prow[data-code="${CSS.escape(state.detail.code)}"]`) : null;
    const button = row ? row.querySelector('.plb-secbtn') : null;
    if (!button) { pop.style.top = '0px'; return; }
    if (pop.previousElementSibling !== row) row.after(pop);
    // A phone shows it in the flow, directly under its row.
    if (PHONE.matches) { pop.removeAttribute('style'); return; }
    const column = $('plbZoneCourses');
    const zone = column.getBoundingClientRect();
    const list = $('plbPlanList').getBoundingClientRect();
    const at = button.getBoundingClientRect();
    // A button scrolled out of the list: the popover waits at the list's edge.
    const upper = Math.max(list.top, Math.min(at.top, list.bottom));
    const lower = Math.max(list.top, Math.min(at.bottom, list.bottom));
    const gap = 4;
    const edge = 8;
    pop.style.maxHeight = 'none';
    const width = pop.offsetWidth;
    const natural = pop.offsetHeight;
    const rtl = document.documentElement.dir === 'rtl';
    const left = rtl
      ? Math.min(at.left - zone.left, zone.width - edge - width)
      : Math.max(at.right - zone.left - width, edge);
    const end = Math.max(zone.bottom, Math.min($('plbRoot').getBoundingClientRect().bottom, window.innerHeight));
    const below = end - edge - lower - gap;
    const above = upper - zone.top - gap - edge;
    let top;
    let room = natural;
    if (natural <= below) top = lower + gap;
    else if (natural <= above) top = upper - gap - natural;
    else if (below >= above) { room = Math.max(160, below); top = lower + gap; }
    else { room = Math.max(160, above); top = upper - gap - Math.min(natural, room); }
    pop.style.left = `${left - column.clientLeft}px`;
    pop.style.top = `${top - zone.top - column.clientTop}px`;
    pop.style.maxHeight = room < natural ? `${room}px` : '';
  }
  // Write the allowed sections of a course: the shape the build endpoint takes (`pinned_sections`,
  // one to six {term_section_id, section}, in the list's section order). None: the key goes.
  function writeOnly(item, entries) {
    if (entries.length) item.pinned_sections = entries;
    else delete item.pinned_sections;
    planChanged();
    setStatus('ok', ...T.onlyStatus(item.course_code, entries.map(pinLabel)));
    renderCourses();
  }
  function toggleSection(code, id, on) {
    const item = state.shortlist.find((c) => norm(c.course_code) === norm(code));
    if (!item) return;
    const have = new Map(pinsOf(item).map((p) => [String(p.term_section_id), p]));
    if (on) {
      const section = sortedSections(norm(code)).find((x) => String(x.term_section_id) === id);
      // A seventh can never reach the request; a section the list does not have cannot be ticked.
      if (!section || (!have.has(id) && have.size >= MAX_ONLY) || (!have.has(id) && sectionModel(section).reasons.length)) {
        renderCourses();
        return;
      }
      have.set(id, { term_section_id: Number(section.term_section_id), section: String(section.section || '').trim() });
      state.detail.only = true;
    } else have.delete(id);
    const entries = [];
    for (const section of sortedSections(norm(code))) {
      const key = String(section.term_section_id);
      if (have.has(key)) { entries.push(have.get(key)); have.delete(key); }
    }
    entries.push(...have.values());           // ticked, but no longer in the list
    writeOnly(item, entries);
  }
  function chooseAny(code) {
    const item = state.shortlist.find((c) => norm(c.course_code) === norm(code));
    if (!item) return;
    state.detail.only = false;
    if (pinsOf(item).length) writeOnly(item, []);
    else renderCourses();
  }

  /* ── Wiring ────────────────────────────────────────────────────────────── */
  function wire() {
    $('plbLoad').addEventListener('submit', (event) => { event.preventDefault(); loadStudent(); });
    $('plbTermBtn').addEventListener('click', () => setTermPop($('plbTermPop').hidden, false));
    $('plbYear').addEventListener('input', renderTermBtn);
    $('plbTerm').addEventListener('change', renderTermBtn);
    $('plbTermPop').addEventListener('keydown', (event) => {
      if (event.key === 'Escape') { event.preventDefault(); setTermPop(false, true); }
    });
    document.addEventListener('pointerdown', (event) => {
      if (!$('plbTermPop').hidden && !event.target.closest('.plb-termwrap')) setTermPop(false, false);
    });
    // A click anywhere during a load means the user has moved on: Fetch does not take the keyboard back.
    document.addEventListener('pointerdown', () => { state.fetchKeyboard = false; }, true);
    for (const [id, key, value] of [
      ['plbRegKeep', 'mode', 'keep'], ['plbRegIgnore', 'mode', 'ignore'],
      ['plbEligStrict', 'eligibility', 'strict'], ['plbEligRelaxed', 'eligibility', 'relaxed'],
      ['plbProgOnly', 'programOnly', true], ['plbProgAny', 'programOnly', false],
    ]) $(id).addEventListener('change', (event) => { if (event.target.checked) changeRuleInPlace(key, value); });
    $('plbFullIn').addEventListener('change', (event) => changeRuleInPlace('allowFull', event.target.checked));
    $('plbSwapIn').addEventListener('change', (event) => changeRuleInPlace('swap', event.target.checked));
    $('plbRulesReset').addEventListener('click', resetRules);
    $('plbEligGo').addEventListener('click', goEligConfirm);
    $('plbBackKeep').addEventListener('click', () => requestBackToKeep('bar'));
    $('plbConvGo').addEventListener('click', () => backToKeep(true));
    $('plbConvKeep').addEventListener('click', () => closeConvAsk(true));
    $('plbEligKeep').addEventListener('click', () => closeEligConfirm(true));
    // The rules stand in a panel under their button. It closes on a press outside it and on Escape
    // (a question it asks takes the first Escape), and a question or a refused number goes with it.
    const rulesBox = $('plbRulesBox');
    rulesBox.addEventListener('toggle', () => {
      if (rulesBox.open) return;
      closeEligConfirm(false);
      state.maxDirty = false;
      renderRules();
    });
    document.addEventListener('pointerdown', (event) => {
      if (!rulesBox.open || rulesBox.contains(event.target)) return;
      if (state.maxDirty) commitMaxInPlace();
      // A number that was refused stays in sight with its reason.
      if ($('plbMaxIn').getAttribute('aria-invalid') !== 'true') rulesBox.open = false;
    });
    rulesBox.addEventListener('keydown', (event) => {
      if (event.key !== 'Escape' || !rulesBox.open || !$('plbEligConfirm').hidden) return;
      event.preventDefault();
      rulesBox.open = false;
      rulesBox.querySelector('summary').focus();
    });
    $('plbMaxIn').addEventListener('keydown', (event) => {
      if (event.key === 'Enter') { event.preventDefault(); commitMaxInPlace(); }
    });
    // Typed in: a load leaves the field alone until it is committed or left.
    $('plbMaxIn').addEventListener('input', () => { state.maxDirty = true; });
    $('plbMaxIn').addEventListener('blur', () => { commitMaxInPlace(); state.maxDirty = false; });

    // The picker: one delegated listener per kind of event on the whole zone.
    const pick = $('plbPick');
    pick.addEventListener('click', (event) => {
      const target = event.target.closest('[data-act]');
      if (!target || target.tagName !== 'BUTTON') return;
      const code = target.dataset.code;
      const act = target.dataset.act;
      if (act === 'detail') {
        if (state.detail && state.detail.code === code) closeDetail(true);
        else openDetail(code);
      } else if (act === 'dt-close') closeDetail(true);
      else if (act === 'remove') removeCoursesFromPlan([code], 'row');
      else if (act === 'must') toggleRequired(code);
      else if (act === 'open') {
        if (state.pick.opened.has(code)) state.pick.opened.delete(code); else state.pick.opened.add(code);
        renderCourses();
      } else if (act === 'showall') {
        // The button goes away: the keyboard lands on the first row it revealed, not in Find.
        const before = document.querySelectorAll('#plbAvailList .plb-arow').length;
        state.pick.showAll = true;
        renderCourses();
        const next = document.querySelectorAll('#plbAvailList .plb-arow')[before];
        // The tick, or on phones (where the tick is hidden) the row's + button.
        const target = next && [...next.querySelectorAll('[data-act="tick"], [data-act="add"]')]
          .find((n) => !n.disabled && n.getClientRects().length);
        if (target) target.focus();
      }
      else if (act === 'fold') { state.pick.blockedOpen = !state.pick.blockedOpen; renderCourses(); }
      else if (act === 'foldnosec') { state.pick.nosecOpen = !state.pick.nosecOpen; renderCourses(); }
      else if (act === 'only') moveOne(code, true);
      else if (act === 'add') moveOne(code, false, 'plus');
    });
    pick.addEventListener('change', (event) => {
      const target = event.target;
      if (!target || !target.dataset) return;
      if (target.dataset.act === 'tick') tickCourse(target.dataset.code, target.checked);
      else if (target.dataset.act === 'sectick') tickSection(target.dataset.code, target.dataset.tsid, target.checked);
      else if (target.dataset.act === 'ptick') planTick(target.dataset.code, target.checked);
      else if (state.detail) {
        const code = state.detail.code;
        if (target.name === 'plbMode') {
          if (target.value === 'any') chooseAny(code);
          else { state.detail.only = true; renderCourses(); }
        } else if (target.name === 'plbOnly') toggleSection(code, String(target.value), target.checked);
      }
    });
    // Double-click on a row moves it (the same as ticking it and pressing the arrow).
    pick.addEventListener('dblclick', (event) => {
      if (event.target.closest('button, input, label, .plb-secs, .plb-blocked')) return;
      const row = event.target.closest('#plbAvailList .plb-arow:not(.plb-arow--off)');
      if (row) moveOne(row.dataset.code, false);
    });
    for (const button of document.querySelectorAll('[data-xfer]')) {
      button.addEventListener('click', () => {
        const kind = button.dataset.xfer;
        if (kind === 'add') moveTicked();
        else if (kind === 'addall') moveAll();
        else if (kind === 'rem') removeCoursesFromPlan([...state.pick.planTicked], '');
        else if (kind === 'remall') removeCoursesFromPlan(planRowCodes(), 'all');
      });
    }
    window.addEventListener('resize', () => { if (state.detail) placePop(); });
    PHONE.addEventListener('change', () => { if (state.detail) placePop(); });
    $('plbPlanList').addEventListener('scroll', () => { if (state.detail) placePop(); }, { passive: true });
    const ptabs = $('plbPickTabs');
    ptabs.addEventListener('click', (event) => {
      const tab = event.target.closest('[role="tab"]');
      if (tab) setPickTab(tab.id === 'plbPickTabPlan' ? 'plan' : 'avail');
    });
    $('plbSource').addEventListener('change', (event) => setSource(event.target.value));
    $('plbFind').addEventListener('input', (event) => { state.pick.find = event.target.value; renderCourses(); });
    // The popover closes on a click outside it, once that click has done its work: closing on the
    // press could shift the page (the popover can reach below the plan) before the button is released.
    // What was pressed may be out of the page by now: opening a panel can draw the week again.
    document.addEventListener('click', (event) => {
      if (state.detail && !event.target.closest('#plbPop, .plb-secbtn, [data-act="week-open"]')) closeDetail(false);
    });
    $('plbWeek').addEventListener('click', (event) => {
      const block = event.target.closest('[data-act="week-open"]');
      if (block) openDetail(block.dataset.code, block);
    });
    $('plbGuide').addEventListener('click', (event) => {
      const view = event.target.closest('[data-view]');
      if (view) selectTab(view.dataset.view, true);
    });
    $('plbWhyBtn').addEventListener('click', () => setWhy(!state.whyOpen, false));
    $('plbGradWhyBtn').addEventListener('click', () => setGradWhy(!state.gradWhy, false));
    $('plbGradRetry').addEventListener('click', () => {
      const build = state.build;
      if (build && build.token && build.projection && ['unavailable', 'busy'].includes(build.projection.state)) loadProjection(build);
    });
    document.addEventListener('keydown', (event) => {
      if (event.key !== 'Escape' || event.defaultPrevented || document.querySelector('dialog[open]')) return;
      if (state.detail && event.target.closest && event.target.closest('#plbPop, .plb-secbtn')) { event.preventDefault(); closeDetail(true); return; }
      // Only from the disclosure's own corner: Escape in the course search or on a tab is not
      // a request to close this, and must not pull the keyboard away from where it is.
      if (state.whyOpen && event.target.closest && event.target.closest('#plbWhyBtn, #plbWhy')) { event.preventDefault(); setWhy(false, true); }
      // The reasons close on Escape only while their button is on screen: on a tab whose forecast
      // has none (or lists them without a button) there is nothing to close and Escape is left alone.
      if (state.gradWhy && !$('plbGradWhyBtn').hidden && event.target.closest && event.target.closest('#plbGrad')) {
        event.preventDefault();
        setGradWhy(false, true);
      }
    });
    document.addEventListener('visibilitychange', () => { if (document.visibilityState === 'visible') checkAge(); });
    setInterval(checkAge, 60 * 1000);

    // The options: tabs (their keys are the shared controls'), "More", Build and Review and apply.
    $('plbBuild').addEventListener('click', () => runBuild(false));
    $('plbReview').addEventListener('click', openApply);
    $('plbApplyForm').addEventListener('submit', (event) => { event.preventDefault(); runApply(); });
    $('plbApplyCancel').addEventListener('click', () => { if (!state.applying) closeApply(); });
    $('plbApplyDialog').addEventListener('cancel', (event) => { if (state.applying) event.preventDefault(); });
    $('plbApplyDialog').addEventListener('close', () => {
      const review = $('plbReview');
      if (!review.disabled && document.activeElement === document.body) review.focus();
    });
    const strip = $('plbStrip');
    strip.addEventListener('click', (event) => {
      const more = event.target.closest('#plbMoreBtn');
      if (more) {
        state.moreOpen = !state.moreOpen;
        more.setAttribute('aria-expanded', String(state.moreOpen));
        $('plbMoreList').hidden = !state.moreOpen;
        return;
      }
      const item = event.target.closest('[data-more]');
      if (item) { selectTab(item.dataset.more, true); return; }
      // The strip is redrawn on every choice, so focus is put back on the chosen tab: without that
      // Enter or Space on a tab would drop the keyboard user at the top of the page.
      const tab = event.target.closest('[role="tab"]');
      if (tab) selectTab(tab.dataset.opt === undefined ? null : tab.dataset.opt, true);
    });
    let width = 0;
    new ResizeObserver(([entry]) => {
      const now = Math.round(entry.contentRect.width);
      if (now === width) return;
      width = now;
      if (state.build) keepingFocus(renderStrip);
    }).observe(strip);
    strip.addEventListener('keydown', (event) => {
      if (event.key === 'Escape' && state.moreOpen) {
        state.moreOpen = false;
        renderStrip();
        $('plbMoreBtn').focus();
      }
    });
    document.addEventListener('click', (event) => {
      if (state.moreOpen && !event.target.closest('#plbMore')) { state.moreOpen = false; renderStrip(); }
    });
  }

  function init() {
    const root = $('plbRoot');
    if (!root) return;
    const term = root.dataset.defaultTerm;
    if ([...$('plbTerm').options].some((o) => o.value === term)) $('plbTerm').value = term;
    wire();
    renderTermBtn();
    state.pick = newPick();
    renderRules();
    renderStudent();
    renderWeek();
    renderCourses();
    renderActions();
    $('plbAsk').hidden = false;
    // /planner/?student=123456&year=1448&term=1 opens a student, as the current page does.
    const params = new URLSearchParams(window.location.search);
    const student = params.get('student') || params.get('student_id') || params.get('sid');
    if (student) {
      $('plbStudentId').value = student;
      const year = params.get('year') || params.get('academic_year');
      const paramTerm = params.get('term');
      if (year) $('plbYear').value = year;
      if (paramTerm && [...$('plbTerm').options].some((o) => o.value === paramTerm)) $('plbTerm').value = paramTerm;
      renderTermBtn();
      loadStudent();
    } else if (document.activeElement === document.body || !document.activeElement) {
      // An empty screen starts where the work starts. Once, here: nothing takes it back later.
      $('plbStudentId').focus();
    }
  }
  init();
})();
