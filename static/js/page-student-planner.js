/* page-student-planner.js: "Build a timetable".
 *
 * One step is on screen at a time. 1 Courses: what the student holds is there already. They add
 * courses, may ask to drop one, and answer one question for all of them: keep my sections, try
 * other sections too, or choose the sections course by course. 2 Timetables: a card for each week
 * that fits, named by what sets it apart, and the chosen one read against what they hold. 3 The
 * one they want can be sent to their advisor, who makes the changes in the university portal
 * (core/student_timetable_request_views.py). The next thing to do stands in a bar at the foot of
 * the window.
 *
 * The server decides, this page shows. Which courses may be added, why one may not, what a
 * timetable changes and when the student would graduate all arrive with the draft
 * (core/planner_draft_views.py, _draft_json). Only the student's own unsaved choices live here:
 * they show at once, are saved a moment after the last change, and are saved before any build.
 *
 * Nothing on this page registers a course, and no sentence on it may say so.
 */
(function () {
  'use strict';

  const root = document.getElementById('stpRoot');
  if (!root || !window.PlanWeek) return;
  const { el, ltr, when } = window.PlanWeek;
  const AR = String(root.dataset.language || '').toLowerCase().startsWith('ar');
  const LANG = AR ? 'ar' : 'en';
  const DAY = window.PlanWeek.text(LANG);
  const DRAFT = root.dataset.draft;
  const START = root.dataset.start;
  /* Who answers this student: their advisor, or the department. */
  const WHO = root.dataset.who;
  /* A plan for the term after the running one: "this term" and "now" would be read as the
     term the student sits in. */
  const LATER = root.dataset.later === 'true';
  const $ = (id) => document.getElementById(id);

  const SAVE_AFTER = 1500;
  const RETRY_AFTER = [5000, 15000, 30000, 60000];
  const HUES = 10;
  /* A smaller difference in the waiting between classes is not worth a sentence. */
  const WAIT_WORTH_SAYING = 30;
  /* So few free seats that they may be gone by the time the advisor gets there. */
  const FEW_SEATS = 3;
  const SMALL = 'btn btn-sm btn-outline-secondary';
  const HELD = 'held';
  const SHOW = $('stpShow').textContent;

  // ── words ──────────────────────────────────────────────────────────────

  const ofTerm = (running, later) => (LATER ? later : running);
  /* Arabic counts one and two in words, takes the plural for 0 and from 3 to 10, then the singular,
     whose ending changes once more at a hundred. */
  const counted = (one, two, few, many, hundred = many) => (n) => {
    if (n === 1) return one;
    if (n === 2) return two;
    const tail = n % 100;
    if (n === 0 || (tail >= 3 && tail <= 10)) return `${n} ${few}`;
    return `${n} ${tail > 10 ? many : hundred}`;
  };
  const plural = (one, many) => (n) => `${n} ${n === 1 ? one : many}`;
  /* Minutes the way people say them: "45 min", "2 h", "2 h 15 min". */
  const lasting = (hours, minutes, and) => (n) =>
    [n >= 60 ? hours(Math.floor(n / 60)) : '', n % 60 || n < 60 ? minutes(n % 60) : ''].filter(Boolean).join(and);

  const N = AR ? {
    hours: counted('ساعة واحدة', 'ساعتان', 'ساعات', 'ساعة'),
    courses: counted('مقرر واحد', 'مقرران', 'مقررات', 'مقررًا'),
    sections: counted('شعبة واحدة', 'شعبتان', 'شعب', 'شعبة'),
    allFull: (n) => (n === 1 ? 'شعبة واحدة وهي ممتلئة' : n === 2 ? 'شعبتان وكلتاهما ممتلئة' : `${N.sections(n)} وكلها ممتلئة`),
    online: (n, all) => (n < all ? `منها ${n === 1 ? 'شعبة واحدة' : n === 2 ? 'شعبتان' : n} عن بُعد`
      : n === 1 ? 'عن بُعد' : n === 2 ? 'كلتاهما عن بُعد' : 'كلها عن بُعد'),
    others: counted('شعبة أخرى', 'شعبتان أخريان', 'شعب أخرى', 'شعبة أخرى'),
    seats: counted('مقعد شاغر واحد', 'مقعدان شاغران', 'مقاعد شاغرة', 'مقعدًا شاغرًا', 'مقعد شاغر'),
    days: counted('يوم واحد', 'يومان', 'أيام', 'يومًا'),
    campus: counted('يوم حضور واحد', 'يوما حضور', 'أيام حضور', 'يوم حضور'),
    terms: counted('فصل واحد', 'فصلان', 'فصول', 'فصلًا', 'فصل'),
    changes: counted('تغيير واحد', 'تغييران', 'تغييرات', 'تغييرًا'),
    minutes: counted('دقيقة واحدة', 'دقيقتين', 'دقائق', 'دقيقة'),
    delay: counted('فصلًا', 'فصلين', 'فصول', 'فصلًا'),
    sooner: counted('أبكر بفصل', 'أبكر بفصلين', 'فصول أبكر', 'فصلًا أبكر'),
    later: counted('متأخر بفصل', 'متأخر بفصلين', 'فصول تأخير', 'فصلًا تأخيرًا'),
    ways: counted('طريقة أخرى', 'طريقتان أخريان', 'طرق أخرى', 'طريقة أخرى'),
    time: lasting(counted('ساعة', 'ساعتين', 'ساعات', 'ساعة'), (n) => N.minutes(n), ' و'),
    fit: counted('جدول واحد يناسب مقرراتك.', 'جدولان يناسبان مقرراتك.', 'جداول تناسب مقرراتك.', 'جدولًا يناسب مقرراتك.'),
    over: (n) => `${counted('ساعة واحدة', 'ساعتان', 'ساعات', 'ساعة')(n)} فوق الحد الأعلى`,
  } : {
    hours: plural('hour', 'hours'),
    courses: plural('course', 'courses'),
    sections: plural('section', 'sections'),
    allFull: (n) => `${N.sections(n)}, ${n === 1 ? '' : n === 2 ? 'both ' : 'all '}full`,
    online: (n, all) => (n < all ? `${n} online` : n === 1 ? 'online' : n === 2 ? 'both online' : 'all online'),
    others: plural('other section', 'other sections'),
    seats: plural('free seat', 'free seats'),
    days: plural('day', 'days'),
    campus: (n) => `${N.days(n)} on campus`,
    terms: plural('term', 'terms'),
    changes: plural('change', 'changes'),
    minutes: plural('minute', 'minutes'),
    delay: plural('term', 'terms'),
    sooner: plural('term sooner', 'terms sooner'),
    later: plural('term later', 'terms later'),
    ways: plural('other way', 'other ways'),
    time: lasting((n) => `${n} h`, (n) => `${n} min`, ' '),
    fit: (n) => (n === 1 ? '1 timetable fits your courses.' : `${n} timetables fit your courses.`),
    over: (n) => `${n} ${n === 1 ? 'hour' : 'hours'} over the limit`,
  };

  const T = AR ? {
    loadFailed: 'تعذّر تحميل مقرراتك. يُرجى تحديث الصفحة.',
    notSaved: 'لم تُحفظ تغييراتك الأخيرة بعد. تُعاد المحاولة تلقائيًا.',
    savedAgain: 'حُفظت تغييراتك.',
    stepOf: '{n} من {all}',
    otherWindow: 'عُدّلت اختياراتك في نافذة أخرى. هذه أحدث نسخة منها.',
    reread: 'أحد اختياراتك لم يعد متاحًا. يُرجى مراجعة مقرراتك.',
    expired: 'انتهت صلاحية هذه الخطة.',
    startNew: 'بدء خطة جديدة',
    signedOut: 'انتهت جلستك. يُرجى تسجيل الدخول من جديد.',
    signIn: 'تسجيل الدخول',
    building: 'جارٍ إعداد الجداول…',
    buildFailed: 'تعذّر إعداد الجداول. يُرجى المحاولة مرة أخرى.',
    tooMany: 'طُلبت جداول كثيرة في وقت قصير. يمكن المحاولة بعد {n}.',
    addedToPlan: 'أُضيف {c} إلى مقرراتك.',
    removedFromPlan: 'أُزيل {c} من مقرراتك.',
    dropAsked: 'أُضيف طلب حذف {c}.',
    dropUndone: 'يبقى {c} ضمن مقرراتك.',
    sectionSet: 'شعبة {c}: {s}.',
    modeSet: { keep: 'تبقى شُعبك كما هي.', any: 'يمكن أن تتغيّر شُعبك.' },
    anySection: 'يمكن استخدام أي شعبة.',
    planReset: ofTerm('عادت القائمة إلى مقرراتك كما هي الآن.', 'عادت القائمة إلى مقرراتك للفصل القادم.'),

    toGraduation: ofTerm('المتبقي للتخرّج: {n}', 'المتبقي للتخرّج بعد هذا الفصل: {n}'),
    summerLimit: 'لا حد محدد هنا لساعات الفصل الصيفي.',
    noPlan: 'خطتك الدراسية غير متوفرة لدينا.',
    registeredNow: ofTerm('المسجّل الآن', 'المسجّل للفصل القادم'),
    termPart: 'الفصل {t}،',
    nothingToAdd: ofTerm('لا مقررات أخرى يمكن إضافتها هذا الفصل.', 'لا مقررات أخرى يمكن إضافتها للفصل القادم.'),
    add: 'إضافة',
    addLabel: 'إضافة {c}',
    inEvening: ' مساءً',
    waiting: 'تأجيله يؤخّر تخرجك {n}',
    next: 'التالي في خطتك الدراسية',
    countedBy: 'قد يُحتسب له {c}',
    noSection: ofTerm('لا شعب هذا الفصل', 'لا شعب في الفصل القادم'),
    notYet: 'غير متاحة بعد',
    unnamed: 'لم يحدد القسم المقرر بعد',
    needs: 'يتطلب اجتياز {list} أولًا',
    passedHours: (n) => `${n} ساعة`,
    and: ' و',
    comma: '، ',
    studyingNow: 'قيد الدراسة الآن',
    passedBefore: 'سبق اجتيازه',
    notOffered: 'لم يعد متاحًا ضمن خطتك',

    ofLimit: '{n} من {limit}',
    hourWord: 'ساعة',
    heldHours: {
      REGISTERED: ofTerm('{n} مسجّلة', '{n} مسجّلة للفصل القادم'),
      EXPECTED_PLAN: ofTerm('{n} متوقعة وغير مسجّلة', '{n} متوقعة للفصل القادم وغير مسجّلة'),
    },
    droppedHours: '{n} محذوفة',
    addedHours: '{n} مضافة',
    overAdvice: 'ستترك الجداول أحد المقررات.',
    fullAlready: 'الحد الأعلى {n} ساعة، ويمكن استبدال مقررات ضمن ساعاتك الحالية.',
    new: 'جديد',
    askSeat: 'طلب مقعد',
    addAnyway: 'إضافته مع ذلك',
    section: 'الشعبة {s}',
    anyPlain: 'أي شعبة',
    dropTag: 'طلب حذف',
    removeLabel: 'إزالة {c}',
    dropLabel: 'طلب حذف {c}',
    undoDrop: 'إبقاء',
    undoDropLabel: 'إبقاء {c}',
    keep: 'إبقاء {s}',
    keepAsIs: 'إبقاء كما هو',
    keepMine: 'إبقاء شعبتي {s}',
    any: 'أي شعبة',
    anyHelp: 'تُجرَّب الشعب كلها ويُختار الأنسب',
    anyHelpFull: 'تُجرَّب الشعب كلها عدا الممتلئة ويُختار الأنسب',
    full: 'ممتلئة',
    only: '{s} فقط',
    sectionOf: 'شعبة {c}',
    planEmpty: 'لا مقررات هنا بعد. يمكن إضافة مقرر من القائمة.',

    seeWeek: { REGISTERED: 'عرض أسبوعي المسجّل', EXPECTED_PLAN: 'عرض أسبوعي المتوقع' },
    hideWeek: { REGISTERED: 'إخفاء أسبوعي المسجّل', EXPECTED_PLAN: 'إخفاء أسبوعي المتوقع' },
    startWith: 'تظهر الجداول بعد إضافة مقرر.',
    startWithEither: 'تظهر الجداول بعد إضافة مقرر أو السماح بتغيير شُعبك.',

    stale: 'تغيّر تسجيلك بعد إعداد هذه الجداول. يمكن عرضها من جديد.',
    without: 'بدون {c}',
    someOf: '{n} من {all} مقررات',
    suggested: 'المقترح',
    fewestDays: 'أقل أيام حضور',
    fewestChanges: 'أقل تغيير',
    earliestEnd: 'أبكر انتهاء',
    freeOn: '{days} بلا محاضرات',
    ends: 'تنتهي {t}',
    sectionsStay: 'تبقى شُعبك كما هي',
    wider: 'قد تناسبك جداول أكثر إذا أمكن أن تتغيّر شُعبك.',
    widerNone: 'قد يوجد جدول مناسب إذا أمكن أن تتغيّر شُعبك.',
    widerGo: 'تجربة شُعب أخرى أيضًا',
    expectedWeek: 'الجدول المتوقع',
    onlineOnly: 'عن بُعد فقط',
    noTimes: 'بلا مواعيد',
    graduateIn: 'التخرّج: {term}',
    myWeek: 'أسبوعي',
    legendNew: 'مضاف',
    legendChanged: 'شعبة أخرى',
    legendWas: 'مكانها السابق',
    untimed: 'لا تتوفر في بياناتنا مواعيد لهذه المقررات: {list}.',
    overlap: 'يتعارض {a} مع {b} في جدولك كما هو الآن.',

    hoursLabel: 'الساعات',
    campus: 'أيام الحضور',
    noCampus: 'لا حضور',
    freeDay: 'يوم فارغ',
    freeDays: 'أيام فارغة',
    noFreeDay: 'لا يوجد',
    lastEnd: 'تنتهي',
    graduation: 'التخرّج',
    whatChanges: 'ما الذي يتغيّر',
    kindAdd: 'إضافة',
    kindMove: 'تغيير',
    kindDrop: 'حذف',
    to: 'إلى',
    same: 'يبقى كما هو: {list}',
    leftOut: 'خارج هذا الجدول',
    because: {
      limit: 'يتجاوز {n} ساعة',
      limitSummer: 'تزيد الساعات معه على ما يتسع له الفصل الصيفي',
      clash: 'كل شعبه تتعارض مع هذا الأسبوع',
      clashPinned: 'الشعبة المحددة له تتعارض مع هذا الأسبوع',
      no_section: ofTerm('لا شعب هذا الفصل', 'لا شعب في الفصل القادم'),
      full: 'الشعب التي تناسب هذا الأسبوع ممتلئة',
      fullAll: 'كل شعبه ممتلئة',
      fullOnly: 'شعبته الوحيدة ممتلئة',
      seat_again: 'أصبح في إحدى شعبه مقعد شاغر بعد إعداد هذه الجداول',
      choice: 'يمكن إدراجه أيضًا، وهذا جدول أخف',
    },
    nothingFits: 'لا يوجد جدول يناسب هذه الاختيارات.',
    onlyThisFits: 'لا يوجد جدول آخر يناسب هذه الاختيارات. يمكن السماح بتغيير شُعب أخرى، أو إضافة مقرر.',
    inNone: 'لا يدخل {c} في أي جدول:',
    whyNone: {
      limit: 'اكتملت ساعاتك. يمكن طلب حذف مقرر لإفساح المجال.',
      clash: 'كل شعبه تتعارض مع مقرر يحتفظ بشعبته.',
      clashPinned: 'الشعبة المحددة له تتعارض مع مقرر يحتفظ بشعبته.',
      no_section: ofTerm('لا شعب له هذا الفصل.', 'لا شعب له في الفصل القادم.'),
      full: 'الشعب التي تناسب مقرراتك ممتلئة.',
      fullAll: 'كل شعبه ممتلئة.',
      fullOnly: 'شعبته الوحيدة ممتلئة.',
      seat_again: 'أصبح في إحدى شعبه مقعد شاغر بعد إعداد هذه الجداول.',
      together: 'لا يمكن جمعه مع بقية المقررات.',
    },
    advice: { clash: 'يمكن السماح بأي شعبة لذلك المقرر.', clashPinned: 'يمكن السماح بأي شعبة.' },

    fitsIf: 'يمكن إدراجه{instead} إذا تغيّرت {list}.',
    change: 'شعبة {c} من {o} إلى {s} ({w})',
    fitsIfExpected: 'يمكن إدراجه{instead} إذا {list}.',
    insteadOf: ' بدلًا من {list}',
    changeExpected: 'كان {c} في الشعبة {s} بدلًا من {o} المتوقعة ({w})',
    sameTimes: '{s} أو {list} في المواعيد نفسها',
    sameTimesMid: '{s} أو {list} في المواعيد نفسها',
    or: ' أو ',
    orLast: ' أو ',
    movedTo: 'ويصبح {c} حينها في الشعبة {s} بدلًا من {o}.',
    alsoOne: 'ويمكن حينها إدراج {list} أيضًا.',
    alsoMany: 'ويمكن حينها إدراج {list} أيضًا.',
    weekThen: '{list}.',
    weekAnd: '، ',
    fewerDays: 'وينقص من أيام الحضور {n}',
    moreDays: 'ويزيد على أيام الحضور {n}',
    lessWait: 'ويقلّ الانتظار بين المحاضرات بمقدار {n}',
    moreWait: 'ويزيد الانتظار بين المحاضرات بمقدار {n}',
    noWay: 'لا يكفي تغيير شعبة أو شعبتين لإفساح المجال له.',
    seats: 'بوابة الجامعة وحدها تبيّن إن كان في الشعبة مقعد.',
    seatsOn: 'المقاعد الشاغرة كما ظهرت في صفحة الكلية بتاريخ {d}، والمرجع هو بوابة الجامعة.',
    notSuggested: 'لا تُقترح الشعب التي كانت ممتلئة بتاريخ {d}، والمرجع هو بوابة الجامعة.',
    tryIt: 'تجربة هذا التغيير',
    stillChoose: 'يمكن مع ذلك اختيار {s} ({w}).',
    choose: 'اختيار {s}',
    showAgain: 'عرض الجداول من جديد',

    thisTimetable: 'هذا الجدول',
    heldColumn: { REGISTERED: 'المسجّل', EXPECTED_PLAN: 'المتوقع' },
    estimate: 'تقدير يفترض اجتياز كل المقررات وتسجيل حتى 18 ساعة في كل فصل لاحق.',
    estimateSign: 'معنى هذا التقدير',
    aboutSeats: 'عن المقاعد',
    runHours: 'ساعات كل فصل',
    waitTerm: 'انتظار',

    copy: 'نسخ القائمة',
    copied: 'نُسخت القائمة. نسخها لا يسجّل أي مقرر.',
    copyFailed: 'تعذّر النسخ تلقائيًا. يمكن تحديد النص أدناه ونسخه.',
    copyTitle: 'الجدول المقترح للفصل {t}، {y}',
    copyAdd: 'إضافة: {c}، الشعبة {s}، {w}',
    copyMove: 'تغيير الشعبة: {c}، من {o} إلى {s}، {w}',
    copyDrop: 'حذف: {c}',
    copySame: 'يبقى كما هو: {list}',
    copyEnd: 'هذه قائمة للمراجعة فقط، ولا تسجّل أي مقرر.',

    review: 'مراجعة وإرسال',
    heldBar: 'هذا جدولك المسجّل',
    heldBarNote: 'يمكن اختيار جدول آخر وإرساله إلى {who}.',
    expectedBar: 'هذا الجدول متوقع وليس مسجّلًا',
    expectedBarNote: 'إذا كان مناسبًا لك فيمكن أن يسجّله {who} كما هو.',
    notWith: 'لا يمكن إرساله وفيه {c}: {why}. يمكن إزالته من مقرراتك.',
    notAsItIs: 'لا يمكن إرساله كما هو، والسبب مذكور فوق الأسبوع.',
    requestNo: 'الطلب {r}.',
    seeRequest: 'عرض الطلب',
    oneAtATime: 'يمكن إرسال جدول آخر بعد انتهاء هذا الطلب.',
    expectedOut: 'متوقعة وليست في هذا الجدول: {list}',
    expectedToo: 'غير مسجّلة بعد، لذا يشملها الطلب: {list}',
    passedAll: 'اجتزت كل المتطلبات السابقة لهذه المقررات',
    wasFull: 'كانت الشعبة {s} من {c} ممتلئة بتاريخ {d}، ويمكن طلبها مع ذلك',
    hadFew: 'كان في الشعبة {s} من {c} {n} بتاريخ {d}',
    noClash: 'لا تعارض بين المحاضرات',
    within: '{h}، والحد الأعلى {n}',
    sending: 'جارٍ الإرسال…',
    sendFailed: 'تعذّر الإرسال. {kept} يُرجى المحاولة مرة أخرى.',
    keptHere: 'جدولك محفوظ هنا.',
    keptBoth: 'جدولك ورسالتك محفوظان هنا.',
    sendTooMany: 'محاولات كثيرة في وقت قصير. يمكن المحاولة بعد {n}.',
    nothingSent: 'لم يُرسل شيء',
    sessionOver: 'انتهت جلستك.',
    timetableSaved: 'جدولك محفوظ',
    noteSaved: 'رسالتك محفوظة',
  } : {
    loadFailed: 'Your courses could not be loaded. Please refresh the page.',
    notSaved: 'Your last changes are not saved yet. Trying again.',
    savedAgain: 'Your changes are saved.',
    stepOf: '{n} of {all}',
    otherWindow: 'Your choices were changed in another window. These are the latest ones.',
    reread: 'One of your choices is no longer open. Please check your courses.',
    expired: 'This plan has expired.',
    startNew: 'Start a new one',
    signedOut: 'Your session has ended. Please sign in again.',
    signIn: 'Sign in',
    building: 'Making your timetables…',
    buildFailed: 'The timetables could not be made. Please try again.',
    tooMany: 'You have asked for many timetables in a short time. Please try again in {n}.',
    addedToPlan: '{c} is among your courses.',
    removedFromPlan: '{c} is no longer among your courses.',
    dropAsked: 'You ask to drop {c}.',
    dropUndone: '{c} stays among your courses.',
    sectionSet: 'Section of {c}: {s}.',
    modeSet: { keep: 'Your sections stay as they are.', any: 'Your sections may change.' },
    anySection: 'Any section may be used.',
    planReset: ofTerm('The list is back to the courses you have now.', 'The list is back to your courses for next term.'),

    toGraduation: ofTerm('To graduation: {n}', 'To graduation, after this term: {n}'),
    summerLimit: 'No limit is set here for the hours of a summer term.',
    noPlan: 'Your study plan is not on file.',
    registeredNow: ofTerm('Registered now', 'Registered for next term'),
    termPart: 'Term {t},',
    nothingToAdd: ofTerm('There is nothing more to add this term.', 'There is nothing more to add for next term.'),
    add: 'Add',
    addLabel: 'Add {c}',
    inEvening: ' in the evening',
    waiting: 'Waiting adds {n}',
    next: 'next in your plan',
    countedBy: '{c} may count for this',
    noSection: ofTerm('no section this term', 'no section next term'),
    notYet: 'Cannot take yet',
    unnamed: 'the department has not named the course yet',
    needs: 'needs {list} first',
    passedHours: (n) => `${n} passed hours`,
    and: ' and ',
    comma: ', ',
    studyingNow: 'you are taking it now',
    passedBefore: 'passed before',
    notOffered: 'no longer offered for your plan',

    ofLimit: '{n} of {limit}',
    hourWord: 'hours',
    heldHours: {
      REGISTERED: ofTerm('{n} registered', '{n} registered for next term'),
      EXPECTED_PLAN: ofTerm('{n} expected, not registered', '{n} expected for next term, not registered'),
    },
    droppedHours: '{n} dropped',
    addedHours: '{n} added',
    overAdvice: 'The timetables will leave a course out.',
    fullAlready: 'The limit is {n}. You can still exchange courses within the hours you have.',
    new: 'New',
    askSeat: 'Ask for a seat',
    addAnyway: 'Add it anyway',
    section: 'section {s}',
    anyPlain: 'any section',
    dropTag: 'You ask to drop it',
    removeLabel: 'Remove {c}',
    dropLabel: 'Ask to drop {c}',
    undoDrop: 'Keep it',
    undoDropLabel: 'Keep {c}',
    keep: 'Keep {s}',
    keepAsIs: 'Keep as it is',
    keepMine: 'Keep my section, {s}',
    any: 'Any section',
    anyHelp: 'The timetables pick the one that fits best',
    anyHelpFull: 'The timetables pick the one that fits best, and none that is full',
    full: 'full',
    only: 'Only {s}',
    sectionOf: 'Section of {c}',
    planEmpty: 'There are no courses here yet. Add one from the list.',

    seeWeek: { REGISTERED: 'See my registered week', EXPECTED_PLAN: 'See my expected week' },
    hideWeek: { REGISTERED: 'Hide my registered week', EXPECTED_PLAN: 'Hide my expected week' },
    startWith: 'Add a course to see timetables.',
    startWithEither: 'Add a course, or let your sections change, to see timetables.',

    stale: 'Your registration changed after these timetables were made. Show them again.',
    without: 'Without {c}',
    someOf: '{n} of {all} courses',
    suggested: 'Suggested',
    fewestDays: 'Fewest days',
    fewestChanges: 'Fewest changes',
    earliestEnd: 'Earliest finish',
    freeOn: '{days} free',
    ends: 'ends {t}',
    sectionsStay: 'Your sections stay',
    wider: 'More timetables may fit if your sections can change.',
    widerNone: 'A timetable may fit if your sections can change.',
    widerGo: 'Try other sections too',
    expectedWeek: 'Expected timetable',
    onlineOnly: 'Online only',
    noTimes: 'No class times',
    graduateIn: 'Graduation: {term}',
    myWeek: 'My week',
    legendNew: 'added',
    legendChanged: 'another section',
    legendWas: 'where it was',
    untimed: 'No class times are on file for {list}.',
    overlap: '{a} and {b} overlap in the timetable you have now.',

    hoursLabel: 'Hours',
    campus: 'On campus',
    noCampus: 'No days',
    freeDay: 'Free day',
    freeDays: 'Free days',
    noFreeDay: 'None',
    lastEnd: 'Ends',
    graduation: 'Graduation',
    whatChanges: 'What changes',
    kindAdd: 'Add',
    kindMove: 'Change',
    kindDrop: 'Drop',
    to: 'to',
    same: 'Stays the same: {list}',
    leftOut: 'Not in this timetable',
    because: {
      limit: 'it would go over {n} hours',
      limitSummer: 'it would be more hours than the summer term has room for',
      clash: 'every section clashes with this week',
      clashPinned: 'the section you chose clashes with this week',
      no_section: ofTerm('no section this term', 'no section next term'),
      full: 'every section that fits this week is full',
      fullAll: 'every section is full',
      fullOnly: 'its only section is full',
      seat_again: 'one of its sections has a free seat since these timetables were made',
      choice: 'it also fits; this is the lighter week',
    },
    nothingFits: 'No timetable fits these choices.',
    onlyThisFits: 'No other timetable fits these choices. Let more of your sections change, or add a course.',
    inNone: '{c} is in no timetable:',
    whyNone: {
      limit: 'your hours are used up. Ask to drop a course to make room.',
      clash: 'every section clashes with a course that keeps its section.',
      clashPinned: 'the section you chose clashes with a course that keeps its section.',
      no_section: ofTerm('it has no section this term.', 'it has no section next term.'),
      full: 'every section that fits your courses is full.',
      fullAll: 'every section is full.',
      fullOnly: 'its only section is full.',
      seat_again: 'one of its sections has a free seat since these timetables were made.',
      together: 'it does not fit together with your other courses.',
    },
    advice: { clash: 'Let that course take any section.', clashPinned: 'Choose any section.' },

    fitsIf: 'It fits{instead} if you change {list}.',
    change: '{c} from {o} to {s} ({w})',
    fitsIfExpected: 'It fits{instead} if {list}.',
    insteadOf: ' instead of {list}',
    changeExpected: '{c} is in {s} instead of the expected {o} ({w})',
    sameTimes: '{s}, or {list} at the same times',
    sameTimesMid: '{s}, or {list} at the same times,',
    or: ', ',
    orLast: ' or ',
    movedTo: '{c} is then in {s} instead of {o}.',
    alsoOne: '{list} fits then too.',
    alsoMany: '{list} fit then too.',
    weekThen: 'The week then has {list}.',
    weekAnd: ' and ',
    fewerDays: '{n} less on campus',
    moreDays: '{n} more on campus',
    lessWait: '{n} less waiting between classes',
    moreWait: '{n} more waiting between classes',
    noWay: 'No change of one or two sections makes room for it.',
    seats: 'Only the university portal shows whether a section has a seat.',
    seatsOn: "Free seats as the college's page showed them on {d}. The university portal decides.",
    notSuggested: 'No section that was full on {d} is suggested. The university portal decides.',
    tryIt: 'Try this change',
    stillChoose: 'You can still choose {s} ({w}).',
    choose: 'Choose {s}',
    showAgain: 'Show them again',

    thisTimetable: 'This timetable',
    heldColumn: { REGISTERED: 'Registered', EXPECTED_PLAN: 'Expected' },
    estimate: 'An estimate: it assumes you pass every course and take up to 18 hours in each later term.',
    estimateSign: 'What this estimate assumes',
    aboutSeats: 'About seats',
    runHours: 'Hours each term',
    waitTerm: 'wait',

    copy: 'Copy the list',
    copied: 'The list is copied. Copying it registers nothing.',
    copyFailed: 'It could not be copied. Select the text below and copy it.',
    copyTitle: 'Proposed timetable for Term {t}, {y}',
    copyAdd: 'Add: {c}, section {s}, {w}',
    copyMove: 'Change section: {c}, from {o} to {s}, {w}',
    copyDrop: 'Drop: {c}',
    copySame: 'Stays the same: {list}',
    copyEnd: 'This list is for checking only. It registers nothing.',

    review: 'Review and send',
    heldBar: 'This is your registered timetable',
    heldBarNote: 'Pick another timetable to send it to {who}.',
    expectedBar: 'This timetable is expected, not registered',
    expectedBarNote: 'If it suits you, {who} can register it as it is.',
    notWith: 'It cannot be sent with {c} in it: {why}. You can remove it from your courses.',
    notAsItIs: 'It cannot be sent as it is. The reason stands above the week.',
    requestNo: 'Request {r}.',
    seeRequest: 'See the request',
    oneAtATime: 'Another timetable can be sent when this request is finished.',
    expectedOut: 'Expected, and not in this timetable: {list}',
    expectedToo: 'Not registered yet, so part of the request: {list}',
    passedAll: 'You passed every course these need',
    wasFull: '{c} {s} was full on {d}. You can still ask for it',
    hadFew: '{c} {s} had {n} on {d}',
    noClash: 'No two classes clash',
    within: '{h}, the limit is {n}',
    sending: 'Sending…',
    sendFailed: 'It could not be sent. {kept} Please try again.',
    keptHere: 'Your timetable is kept here.',
    keptBoth: 'Your timetable and your note are kept here.',
    sendTooMany: 'Too many tries in a short time. Please try again in {n}.',
    nothingSent: 'Nothing was sent',
    sessionOver: 'You were signed out.',
    timetableSaved: 'Your timetable is saved',
    noteSaved: 'Your note is saved',
  };

  /* A sentence with "{name}" in it, and what stands there: text or nodes. */
  function say(sentence, parts) {
    return sentence.split(/\{(\w+)\}/).map((piece, i) => (i % 2 ? parts[piece] : piece));
  }
  const plain = (nodes) => [nodes].flat(Infinity).filter((node) => node !== null && node !== undefined)
    .map((node) => (typeof node === 'object' ? node.textContent : String(node))).join('');
  /* Things in a row, with a mark between them. */
  const between = (mark) => (nodes) => nodes.flatMap((node, i) => (i ? [mark, node] : [node]));
  const dotted = between(' · ');
  const listed = between(T.comma);
  /* A row of short facts: a line may end between two of them, never inside one. */
  const facts = (nodes) => nodes.filter(Boolean).flatMap((node, i, all) => [
    i ? ' ' : null, el('span', 'stp-nb', node, i < all.length - 1 ? T.comma.trim() : null)]);
  function joined(nodes) {
    return nodes.flatMap((node, i) => {
      if (!i) return [node];
      return [i === nodes.length - 1 ? T.and : T.comma, node];
    });
  }
  const oneOf = (nodes) => nodes.flatMap((node, i) => (i ? [i === nodes.length - 1 ? T.orLast : T.or, node] : [node]));
  const whole = (...nodes) => el('span', 'stp-nb', nodes);
  /* "Term 1, 1448": a line may end before the year, and nowhere else in it. */
  const termName = (year, term) => [whole(say(T.termPart, { t: ltr(term) })), ' ', ltr(year)];

  // ── state ──────────────────────────────────────────────────────────────

  const S = {
    data: null,
    // What the student chose, which may be ahead of what is saved.
    added: [],
    pins: {},
    choice: {},
    // What a course to be dropped was to do before, for a drop that is taken back.
    before: {},
    // The course the last change of section was tried for: the timetables with it come first.
    triedFor: '',
    edits: 0,
    saved: 0,
    saving: null,
    timer: 0,
    tries: 0,
    troubled: false,
    busy: false,
    ended: false,
    // Whether the timetables are on screen, if there are any; otherwise the courses are.
    folded: false,
    // Whether the student chooses the sections course by course.
    each: false,
    tab: 0,
    showBlocked: false,
    // Whether the week held now is unfolded, where it does not stand beside the courses.
    week: false,
    open: '',
    // The courses whose other ways the student has unfolded.
    unfolded: new Set(),
    hues: {},
  };

  const space = () => S.data.workspace;
  const plan = () => space().plan;
  const kind = () => space().timetable_kind;
  const options = () => S.data.alternatives || [];
  const courseOf = (code) => space().catalog.find((row) => row.course_code === code)
    || { course_code: code, course_name: '', credits: 0, sections: [], status: 'offering_unknown', missing_prerequisites: [], prerequisites_passed: false };
  const heldOf = (code) => plan().held.find((row) => row.course_code === code) || null;
  const nameOf = (code) => (heldOf(code) || courseOf(code)).course_name || courseOf(code).course_name || '';
  const refusalOf = (code) => plan().refused.find((row) => row.course_code === code) || null;
  const gone = (code) => (refusalOf(code) || {}).reason === 'NOT_OFFERED';
  /* A course the student asked for that a timetable can hold. */
  const canPlace = (code) => !refusalOf(code) && courseOf(code).status === 'ready';
  const pinOf = (code) => S.pins[code] || null;
  const choiceOf = (code) => S.choice[code] || 'keep';
  /* The student is asking for something a timetable could answer. */
  function hasRequest() {
    const moves = plan().held.some((row) => choiceOf(row.course_code) !== 'keep');
    const stays = plan().held.some((row) => choiceOf(row.course_code) !== 'drop');
    const adds = S.added.some(canPlace);
    return (adds || moves) && (adds || stays);
  }
  /* The step on screen: the courses, or the timetables made for them. */
  const comparing = () => S.folded && options().length > 0;
  /* The held courses that could be in another section, unless they are to be dropped. */
  const movable = () => plan().held.map((row) => row.course_code)
    .filter((code) => choiceOf(code) !== 'drop' && sectionChoices(code).length);
  /* The one answer for all of them: "keep", "any", or "each" where they differ. */
  function mode() {
    const how = new Set(movable().map(choiceOf));
    if (!how.size) return '';
    return how.size > 1 || how.has('pin') ? 'each' : [...how][0];
  }
  /* The third answer: asked for, or true already of what was chosen before. */
  const eachForced = () => mode() === 'each' || S.added.some(pinOf);
  const eachShown = () => S.each || eachForced();
  const untouched = () => !S.added.length && plan().held.every((row) => choiceOf(row.course_code) === 'keep');

  /* The choices as the server read them. */
  function readChoices() {
    const { held, added, refused } = plan();
    const asked = new Set([...added, ...refused].map((row) => row.course_code));
    S.added = S.data.draft.requested.map((row) => row.course_code).filter((code) => asked.has(code));
    S.choice = Object.fromEntries(held.map((row) => [row.course_code, row.choice]));
    // Of a drop made elsewhere nothing is known.
    for (const code of Object.keys(S.before)) if (S.choice[code] !== 'drop') delete S.before[code];
    S.pins = Object.fromEntries([...held, ...added].filter((row) => row.fixed_section_id)
      .map((row) => [row.course_code, row.fixed_section_id]));
  }

  function choices() {
    const held = plan().held.map((row) => row.course_code);
    const pins = {};
    for (const code of [...S.added, ...held]) if (pinOf(code)) pins[code] = pinOf(code);
    return {
      // What is no longer offered would only be refused again.
      course_codes: S.added.filter((code) => !gone(code)),
      fixed_sections: pins,
      open_courses: held.filter((code) => choiceOf(code) === 'any'),
      dropped_courses: held.filter((code) => choiceOf(code) === 'drop'),
      // Each registered course says for itself whether it may move.
      keep_current_sections: true,
    };
  }

  /* The choices with the version of the plan they were made on, so that what another window did
     since is not written over. Without it while an earlier save of this page may still have
     landed: the newer version would then be this page's own. */
  const edits = () => ({ ...choices(), version: S.saving || S.troubled ? undefined : S.data.draft.version });

  /* One colour a course, kept while other courses come and go. */
  function hueOf(code) {
    const shown = new Set([...plan().held.map((row) => row.course_code), ...S.added, code]);
    for (const known of Object.keys(S.hues)) if (!shown.has(known)) delete S.hues[known];
    if (!S.hues[code]) {
      const uses = Array(HUES).fill(0);
      for (const hue of Object.values(S.hues)) uses[hue - 1] += 1;
      S.hues[code] = uses.indexOf(Math.min(...uses)) + 1;
    }
    return S.hues[code];
  }

  // ── talking to the server ──────────────────────────────────────────────

  function csrf() {
    const field = root.querySelector('[name=csrfmiddlewaretoken]');
    return field ? field.value : '';
  }

  async function request(path, init) {
    try {
      const response = await fetch(path, { credentials: 'same-origin', ...init });
      // A session that has ended is answered with the sign-in page, not with a refusal.
      if (response.redirected) return { ok: false, status: 403, body: {}, wait: 0 };
      const body = await response.json().catch(() => null);
      return {
        ok: response.ok && body !== null,
        status: response.status,
        body: body || {},
        wait: Number(response.headers.get('Retry-After')) || 0,
      };
    } catch {
      return { ok: false, status: 0, body: {}, wait: 0 };
    }
  }

  const post = (path, payload, keepalive) => request(DRAFT + path, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', 'X-CSRFToken': csrf() },
    body: JSON.stringify(payload),
    keepalive: Boolean(keepalive),
  });

  /* The line at the top. Seen only when something is wrong; otherwise it is for a screen reader. */
  function announce(message, problem) {
    const status = $('stpStatus');
    status.textContent = plain(message);
    if (problem) status.dataset.kind = 'error'; else delete status.dataset.kind;
  }

  /* The answer to a press, shown wherever the page is scrolled to. */
  function tell(message, how) {
    if (typeof notify === 'undefined') announce(message, how === 'error');
    else notify[how](plain(message));
  }

  /* Nothing more can be done here: say why, and where to go. */
  function end(message, label, href) {
    S.ended = true;
    clearTimeout(S.timer);
    const link = el('a', 'btn btn-sm btn-outline-secondary', el('span', '', label), sign('chevron-forward', 18));
    link.href = href;
    const notice = $('stpNotice');
    fill(notice, sign('warning', 18), el('div', 'page-note-words', el('p', '', message)), link);
    notice.hidden = false;
    announce('');
    if (S.data) render();
  }

  /* Whether the reply closes the page for good. */
  function closes(reply) {
    if (reply.status === 410 || reply.status === 404) end(T.expired, T.startNew, START);
    else if (reply.status === 403) end(T.signedOut, T.signIn, START);
    else return false;
    return true;
  }

  /* The registrar writes the names of the courses in capitals: they are read as names are written. */
  function take(part) {
    for (const [key, value] of Object.entries(part)) {
      if (key === 'course_name') part[key] = courseDisplayName(value || '');
      else if (value && typeof value === 'object') take(value);
    }
    return part;
  }

  async function load() {
    const reply = await request(DRAFT, { headers: { Accept: 'application/json' } });
    if (!reply.ok) {
      if (!closes(reply)) announce(T.loadFailed, true);
      return false;
    }
    S.data = take(reply.body);
    readChoices();
    S.triedFor = '';
    S.saved = S.edits;
    S.troubled = false;
    // Two plans are not what they say on file, so the page saves what it shows before a build.
    // One made to rebuild the whole week asks for a confirmation this page has no use for: it
    // shows every registered course as free to move. One with a choice that is no longer
    // possible shows the plan without it.
    if (S.data.draft.needs_confirmation || S.data.draft.outdated) S.edits += 1;
    S.folded = options().length > 0;
    S.tab = 0;
    root.dataset.state = 'ready';
    announce('');
    render();
    if (!S.data.draft.is_live) end(T.expired, T.startNew, START);
    else if (S.data.draft.outdated) tell(T.reread, 'info');
    else comeBack();
    return true;
  }

  /* The server's plan is not the one on screen: show it, and say why once. */
  async function reread(message) {
    if (await load() && !S.data.draft.outdated) tell(message, 'info');
  }

  function saveSoon(wait) {
    clearTimeout(S.timer);
    S.timer = setTimeout(save, wait);
  }

  /* Save what is not saved yet. One request at a time: the server refuses the older of two. */
  async function save() {
    clearTimeout(S.timer);
    while (S.saving) await S.saving;
    if (S.ended) return { ok: false, status: 410 };
    if (S.saved === S.edits) return { ok: true };
    const upTo = S.edits;
    S.saving = post('edit/', edits());
    const reply = await S.saving;
    S.saving = null;
    if (reply.ok) {
      S.saved = upTo;
      S.tries = 0;
      if (S.troubled) { announce(''); tell(T.savedAgain, 'success'); }
      S.troubled = false;
      S.data = take(reply.body);
      if (S.saved !== S.edits) return save();
      readChoices();
      render();
      return reply;
    }
    if (closes(reply)) return reply;
    if (reply.status === 409 || reply.status === 400) {
      await reread(reply.status === 409 ? T.otherWindow : T.reread);
      return reply;
    }
    // Too many saves in a short time is not the student's problem: the choices stay and go later.
    if (reply.status !== 429) {
      if (!S.troubled) tell(T.notSaved, 'error');
      S.troubled = true;
      announce(T.notSaved, true);
    }
    saveSoon(reply.wait ? reply.wait * 1000 : RETRY_AFTER[Math.min(S.tries, RETRY_AFTER.length - 1)]);
    S.tries += 1;
    return reply;
  }

  function setBusy(busy) {
    S.busy = busy;
    $('stpPick').inert = busy;
    renderActions();
  }

  function showTimetables() {
    if (!S.busy && !S.ended && hasRequest()) build();
  }

  /* Have the timetables made for what is on screen, and show them. */
  async function build() {
    S.open = '';
    setBusy(true);
    announce(T.building);
    const saved = await save();
    const reply = saved.ok ? await post('generate/', S.triedFor ? { with_course: S.triedFor } : {}) : saved;
    setBusy(false);
    if (S.ended) return;
    if (!reply.ok) {
      if (closes(reply)) return;
      announce('');
      if (reply.status === 429) tell(say(T.tooMany, { n: N.minutes(Math.max(1, Math.ceil((reply.wait || 60) / 60))) }), 'error');
      else if (reply.status !== 400 && reply.status !== 409) tell(T.buildFailed, 'error');
      // A refused save has read the plan again already.
      else if (saved.ok) await reread(T.reread);
      return;
    }
    S.data = take(reply.body);
    readChoices();
    S.saved = S.edits;
    S.tab = 0;
    S.folded = options().length > 0;
    render();
    announce(options().length ? N.fit(options().length) : outcome());
    toTop(options().length ? 'stpTimetablesTitle' : 'stpOutcome');
  }

  /* A step begins at its top, and the keyboard with it. */
  function toTop(id) {
    $(id).focus({ preventScroll: true });
    root.closest('main').scrollTop = 0;
  }

  const calm = () => Boolean(window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches);
  /* As little as it takes for a node to be seen. */
  const intoSight = (node) => { if (node) node.scrollIntoView({ block: 'nearest', behavior: calm() ? 'auto' : 'smooth' }); };

  /* The student changed something: the timetables on screen answered another question. */
  function changed(message) {
    S.edits += 1;
    S.triedFor = '';
    S.open = '';
    S.folded = false;
    S.data.alternatives = [];
    S.data.unplaced = [];
    S.data.draft.has_current_generation = false;
    S.data.draft.is_stale = false;
    render();
    announce(message);
    saveSoon(SAVE_AFTER);
  }

  // ── pieces ─────────────────────────────────────────────────────────────

  function button(className, key, children, onClick, label) {
    const node = el('button', className, children);
    node.type = 'button';
    node.dataset.key = key;
    if (label) node.setAttribute('aria-label', plain(label));
    node.addEventListener('click', onClick);
    return node;
  }

  /* What a node shows from now on. An empty place stays empty: the browser would write "null". */
  function fill(node, ...children) {
    node.replaceChildren(...el('div', '', children).childNodes);
    return node;
  }

  /* A sign of the shared set (icons.js). One that points the way of the text turns round in Arabic. */
  function sign(name, size) {
    const host = document.createElement('template');
    host.innerHTML = safeHtml`${uiIcon(name, size)}`;
    return host.content.firstChild;
  }
  const swatch = (code) => window.PlanWeek.swatch(hueOf(code));

  /* A short word in a frame: "good" for what is new or best, "care" for what the student should
     know before they go on. */
  const tag = (tone, ...children) => el('span', tone ? `pill stp-${tone}` : 'pill', children);

  /* What explains a name stands behind the sign beside it (UXControls, "Info"): the words are in
     the page, hidden, and a screen reader reads them with the sign. */
  function signOf(name, label, words) {
    const said = el('span', '', words);
    said.id = `stpSay-${name}`;
    said.hidden = true;
    const node = button('ux-info', `sign:${name}`, sign('info', 16), () => {}, label);
    node.setAttribute('aria-describedby', said.id);
    return [node, said];
  }

  const seatsKnown = () => Boolean(space().seats_on);
  const dayOfSeats = (sentence) => say(sentence, { d: ltr(space().seats_on) });
  const aFew = (seats) => seats <= FEW_SEATS;
  /* What is known of the seats of a section, or of the sections one course needs. Nothing, while
     the college's page has no number for one of them or is too old: that is not the same as a free
     seat. */
  function seatsOf(...sections) {
    if (sections.some((section) => section.full)) return el('span', 'stp-full', T.full);
    const free = sections.map((section) => section.free);
    if (!free.length || !free.every((seats) => typeof seats === 'number')) return null;
    const least = Math.min(...free);
    return el('span', aFew(least) ? 'stp-nb stp-full' : 'stp-nb', N.seats(least));
  }
  /* When classes meet, and what is known of the seats there. */
  const meets = (meetings, ...sections) => dotted([when(meetings, LANG), seatsOf(...sections)].filter((part) => part && part.length !== 0));

  function needs(missing) {
    const parts = missing.map((code) => {
      const hours = /^(\d+)\(HOURS\)$/i.exec(code);
      return hours ? T.passedHours(hours[1]) : ltr(code);
    });
    return say(T.needs, { list: joined(parts) });
  }

  /* Why a course that was asked for cannot be in a timetable. */
  const whyRefused = (refused) => ({ ALREADY_PASSED: T.passedBefore, NOT_OFFERED: T.notOffered }[refused.reason] || needs(refused.missing));

  /* Why a course cannot be added, in the words of the list. */
  function whyNot(course) {
    if (course.studying) return T.studyingNow;
    if (course.unnamed_elective) return course.counted_by ? say(T.countedBy, { c: ltr(course.counted_by) }) : T.unnamed;
    if (course.missing_prerequisites.length) return needs(course.missing_prerequisites);
    return T.noSection;
  }

  /* The way to the page of a course with no seat left, where the student says that they need it. */
  function needLink(code, className = 'stp-need', words = '') {
    const need = (space().needs || {})[code];
    if (!need) return null;
    const label = words || need.label;
    const link = el('a', className, label);
    link.href = need.url;
    // The same words stand beside other courses.
    link.setAttribute('aria-label', `${label}: ${code} ${nameOf(code)}`.trim());
    return link;
  }

  /* Why an expected course could not be registered: a forecast may hold one passed since, or one
     that rests on a course not passed. Of a registered course nobody asks. */
  function whyShut(code) {
    const course = courseOf(code);
    if ((heldOf(code) || {}).registered) return null;
    if (course.passed) return T.passedBefore;
    return course.missing_prerequisites.length ? needs(course.missing_prerequisites) : null;
  }

  /* A course: its colour where it is one of mine, its code and its name, and under them its hours,
     what else is known of it, and what can be done with it. */
  function row(code, mine, name, said, actions) {
    const item = el('li', 'stp-row',
      mine ? swatch(code) : null,
      el('span', 'stp-cd', ltr(code)),
      el('span', 'stp-n', name),
      el('div', 'stp-m', said),
      actions ? el('div', 'stp-acts', actions) : null);
    item.dataset.code = code;
    return item;
  }

  // ── the steps ──────────────────────────────────────────────────────────

  function renderSteps() {
    const two = comparing();
    const sending = two && boxOpen();
    const steps = ['stpStepCourses', 'stpStepTimetables', 'stpStepSend'].map($).filter(Boolean);
    const now = sending ? 2 : two ? 1 : 0;
    steps.forEach((node, i) => {
      node.dataset.is = i === now ? 'now' : i < now ? 'done' : 'next';
      if (i === now) node.setAttribute('aria-current', 'step'); else node.removeAttribute('aria-current');
      fill(node.querySelector('i'), i < now ? sign('check', 12) : String(i + 1));
    });
    $('stpStepTimetables').disabled = !options().length;
    // A phone has no room for them all: it names the one on screen and counts it.
    const open = two ? 1 : 0;
    $('stpStepName').textContent = steps[open].querySelector('span').textContent;
    $('stpOf').textContent = plain(say(T.stepOf, { n: open + 1, all: steps.length }));
    $('stpOf').hidden = false;
    $('stpBack').hidden = !two;
    root.dataset.step = two ? 'timetables' : 'courses';
    $('stpCourses').hidden = two;
    $('stpGo').hidden = two;
    $('stpFound').hidden = !two;
  }

  function goTo(timetables) {
    if (S.busy || timetables === comparing()) return;
    S.folded = timetables;
    S.open = '';
    render();
    toTop(timetables ? 'stpTimetablesTitle' : 'stpCoursesTitle');
  }

  /* The terms to go, as registered, in both of their places: one of the two is shown (fitWhere). */
  function renderWhere() {
    const { progress, graduation } = space();
    const [label] = T.toGraduation.split(':');
    for (const place of [$('stpFacts'), $('stpGoFacts')]) {
      fill(place, progress ? null : el('span', '', T.noPlan),
        progress && graduation ? [label, el('span', 'stp-colon', ':'), ' ', el('b', '', N.terms(graduation.terms))] : null);
    }
  }

  // ── 1 courses ──────────────────────────────────────────────────────────

  const everyFull = (sections) => sections.length > 0 && sections.every((section) => section.full);

  /* "11 sections, 6 online in the evening", and the free seats of all of them together, where each
     has a number. */
  function sectionsNote({ sections }) {
    if (everyFull(sections)) return [el('span', 'stp-full', N.allFull(sections.length))];
    const online = sections.filter(({ meetings }) => meetings.length && meetings.every((meeting) => meeting.online));
    const evening = online.every(({ meetings }) => meetings.every((meeting) => meeting.start >= '17:00'));
    const seats = sections.map((section) => section.free);
    const free = seats.every((count) => typeof count === 'number') ? seats.reduce((sum, count) => sum + count, 0) : null;
    return [
      N.sections(sections.length),
      online.length ? [N.online(online.length, sections.length), evening ? T.inEvening : null] : null,
      free === null ? null : aFew(free) ? el('span', 'stp-full', N.seats(free)) : N.seats(free),
    ];
  }

  function availableRow(course) {
    const { course_code: code, course_name: name } = course;
    const need = (space().needs || {})[code];
    // Added, a course with no seat left ends in "no timetable fits", unless a full section is
    // then chosen. To ask for a seat comes first; to add it all the same stays possible.
    const full = need && everyFull(course.sections);
    const adding = (className, words, label) => button(className, `add:${code}`, words, () => add(code), label);
    return row(code, false, name, [
      // What waiting costs says more than its place in the plan, so it stands alone.
      el('span', '', facts([N.hours(course.credits), ...sectionsNote(course),
        course.recommended && !course.waiting_terms ? T.next : null])),
      course.counted_by ? el('span', '', say(T.countedBy, { c: ltr(course.counted_by) })) : null,
      course.waiting_terms ? tag('care', say(T.waiting, { n: N.delay(course.waiting_terms) })) : null,
      full && need.said ? needLink(code) : null,
      full ? adding('stp-any', T.addAnyway, `${T.addAnyway}: ${code} ${name}`) : null,
    ], full ? (need.said ? null : needLink(code, `${SMALL} stp-add`, T.askSeat))
      : adding(`${SMALL} stp-add`, [sign('plus', 14), el('span', '', T.add)], say(T.addLabel, { c: `${code} ${name}` })));
  }

  function renderAvailable() {
    const known = new Set([...plan().held.map((course) => course.course_code), ...S.added]);
    const others = space().catalog.filter((course) => !known.has(course.course_code) && !course.passed);
    const ready = others.filter((course) => course.status === 'ready' && !course.studying);
    // What has a seat comes first: a course without one is in no timetable of its own accord.
    const open = [...ready.filter((course) => !everyFull(course.sections)), ...ready.filter((course) => everyFull(course.sections))];
    const shut = others.filter((course) => !open.includes(course));
    $('stpAvailableCount').textContent = String(open.length);
    fill($('stpAvailable'), open.length ? open.map(availableRow) : el('li', 'stp-none', T.nothingToAdd));

    const fold = $('stpBlockedToggle');
    fold.hidden = !shut.length;
    fold.setAttribute('aria-expanded', String(S.showBlocked));
    fill(fold, sign('chevron-forward', 14), el('span', '', T.notYet), el('span', 'n', String(shut.length)));
    const list = $('stpBlocked');
    list.hidden = !shut.length || !S.showBlocked;
    fill(list, list.hidden ? null : shut.map((course) => row(course.course_code, false, course.course_name,
      [el('span', '', whyNot(course)), needLink(course.course_code)])));
  }

  /* The sections in which the student is expected and not registered: they have no seat there. Of
     one that is not in the list, as it is closed or has no time, no seat is known. */
  function expectedSections(code) {
    const held = heldOf(code);
    if (!held || held.registered) return [];
    const { sections } = courseOf(code);
    return held.section_ids.map((id) => sections.find((section) => section.id === id) || { free: null, full: false });
  }

  /* What a section chooser offers. A course with a single section has nothing to choose. */
  function sectionChoices(code) {
    const course = courseOf(code);
    const held = heldOf(code);
    const own = held ? held.section_ids : [];
    const others = course.sections.filter((section) => !own.includes(section.id));
    const only = others.map((section) => ({
      value: section.id, label: say(T.only, { s: ltr(section.label) }), help: meets(section.meetings, section),
    }));
    const any = { value: 'any', label: T.any, help: course.sections.some((section) => section.full) ? T.anyHelpFull : T.anyHelp };
    if (!held) return course.sections.length > 1 ? [any, ...only] : [];
    if (!others.length) return [];
    return [{
      value: 'keep',
      label: held.section ? say(T.keep, { s: ltr(held.section) }) : T.keepAsIs,
      title: held.section ? say(T.keepMine, { s: ltr(held.section) }) : T.keepAsIs,
      help: meets(held.meetings, ...expectedSections(code)),
    }, any, ...only];
  }

  /* When the course meets and the seats there, where it is sure in which section it will be. */
  function placeOf(code) {
    const { sections } = courseOf(code);
    const pinned = sections.find((section) => section.id === pinOf(code));
    const sure = pinned || (!heldOf(code) && sections.length === 1 ? sections[0] : null);
    if (sure) return el('span', '', meets(sure.meetings, sure));
    return choiceOf(code) === 'keep' ? seatsOf(...expectedSections(code)) : null;
  }

  function chosenSection(code) {
    if (heldOf(code) && ['keep', 'any'].includes(choiceOf(code))) return choiceOf(code);
    return pinOf(code) || 'any';
  }

  function chooser(code) {
    const offered = sectionChoices(code);
    const chosen = offered.find((item) => item.value === chosenSection(code)) || offered[0];
    const key = `section:${code}`;
    const opened = S.open === key;
    const opener = button('stp-sec', key, [el('span', '', chosen.label), sign('chevron-down', 14)],
      () => { S.open = opened ? '' : key; renderPlan(); if (!opened) focusChoice(code); },
      [say(T.sectionOf, { c: code }), ': ', chosen.label]);
    opener.dataset.any = String(chosen.value !== 'keep' && Boolean(heldOf(code)));
    opener.setAttribute('aria-haspopup', 'menu');
    opener.setAttribute('aria-expanded', String(opened));
    if (!opened) return el('div', 'stp-popw', opener);

    const menu = el('div', 'stp-pop', offered.map((item) => {
      const option = button('stp-pick-s', `choice:${code}:${item.value}`,
        [el('i', ''), el('span', '', item.title || item.label, item.help.length ? el('small', '', item.help) : null)],
        () => pickSection(code, item.value));
      option.setAttribute('role', 'menuitemradio');
      option.setAttribute('aria-checked', String(item === chosen));
      option.tabIndex = item === chosen ? 0 : -1;
      return option;
    }));
    menu.setAttribute('role', 'menu');
    menu.setAttribute('aria-label', plain(say(T.sectionOf, { c: code })));
    menu.addEventListener('keydown', (event) => onMenuKey(event, menu));
    return el('div', 'stp-popw', opener, menu);
  }

  /* The hours of one of my courses, its section and when it meets, as far as they are known, or the
     button that chooses the section. A course with a single one has nothing to choose. */
  function courseNote(code, hours, label) {
    const place = placeOf(code);
    if (eachShown() && sectionChoices(code).length) {
      return [el('span', '', N.hours(hours)), chooser(code), place];
    }
    const section = label ? say(T.section, { s: ltr(label) }) : !heldOf(code) && !pinOf(code) ? T.anyPlain : null;
    return [el('span', '', facts([N.hours(hours), section]), place ? [T.comma, place] : null)];
  }

  function focusChoice(code) {
    const menu = $('stpPlan').querySelector('.stp-pop');
    const chosen = menu && (menu.querySelector('[aria-checked="true"]') || menu.firstElementChild);
    if (!chosen) return;
    chosen.focus({ preventScroll: true });
    menu.scrollIntoView({ block: 'nearest' });
  }

  function onMenuKey(event, menu) {
    const items = [...menu.children];
    const here = items.indexOf(document.activeElement);
    const to = { ArrowDown: (here + 1) % items.length, ArrowUp: (here + items.length - 1) % items.length, Home: 0, End: items.length - 1 }[event.key];
    if (to === undefined) return;
    event.preventDefault();
    items[to].focus();
  }

  function closeMenu(refocus) {
    if (!S.open) return;
    const key = S.open;
    S.open = '';
    renderPlan();
    if (refocus) focusKey(key);
  }

  function heldRow(held) {
    const code = held.course_code;
    const c = `${code} ${nameOf(code)}`;
    if (choiceOf(code) === 'drop') {
      const item = row(code, true, nameOf(code), [el('span', '', N.hours(held.credits)), tag('care', T.dropTag)],
        button(SMALL, `keep:${code}`, T.undoDrop, () => undoDrop(code), say(T.undoDropLabel, { c })));
      item.dataset.gone = 'true';
      return item;
    }
    const problem = whyShut(code);
    return row(code, true, nameOf(code), [
      courseNote(code, held.credits, held.section),
      problem ? el('span', 'stp-no', problem) : null,
      needLink(code),
    ], button('btn-circle stp-x', `drop:${code}`, sign('close', 16), () => drop(code), say(T.dropLabel, { c })));
  }

  function addedRow(code) {
    const course = courseOf(code);
    const refused = refusalOf(code);
    let problem = null;
    if (refused) problem = whyRefused(refused);
    else if (course.status !== 'ready') problem = whyNot(course);
    // Said before the timetables are made without it. With one section its seats are said already.
    const warning = problem || (!placeOf(code) && everyFull(course.sections) ? T.because.fullAll : null);
    const pinned = course.sections.find((section) => section.id === pinOf(code));
    const only = pinned || (course.sections.length === 1 ? course.sections[0] : null);
    return row(code, true, course.course_name, [
      problem ? el('span', '', N.hours(course.credits)) : courseNote(code, course.credits, only ? only.label : ''),
      problem ? null : tag('good', T.new),
      warning ? el('span', 'stp-no', warning) : null,
      needLink(code),
    ], button('btn-circle stp-x', `remove:${code}`, sign('close', 16), () => remove(code), say(T.removeLabel, { c: `${code} ${course.course_name}` })));
  }

  function totals() {
    const { held, held_hours: hours } = plan();
    const dropped = held.filter((row) => choiceOf(row.course_code) === 'drop').reduce((sum, row) => sum + row.credits, 0);
    const added = S.added.filter(canPlace).reduce((sum, code) => sum + courseOf(code).credits, 0);
    return { hours, dropped, added, total: hours - dropped + added };
  }

  const planCourses = () => [...S.added.filter(canPlace),
    ...plan().held.map((row) => row.course_code).filter((code) => choiceOf(code) !== 'drop')];

  function renderPlan() {
    keepFocus(() => {
      const { held, limit, cap } = plan();
      const sum = totals();
      // Registered in more than the limit, which no change of theirs did.
      const beyond = limit && sum.hours > limit;
      const over = cap && sum.total > cap ? sum.total - cap : 0;
      $('stpPlanCount').textContent = String(planCourses().length);
      fill($('stpHours'), limit && !beyond
        ? [say(T.ofLimit, { n: el('b', '', String(sum.total)), limit }), ` ${T.hourWord}`]
        : el('b', '', N.hours(sum.total)));

      const scale = Math.max(cap || 0, sum.total, 1);
      const parts = { stpMeterHeld: sum.hours - sum.dropped, stpMeterAdded: Math.min(sum.added, Math.max(0, (cap || Infinity) - sum.hours + sum.dropped)) };
      parts.stpMeterOver = sum.total - parts.stpMeterHeld - parts.stpMeterAdded;
      for (const [id, hours] of Object.entries(parts)) $(id).style.width = `${((hours / scale) * 100).toFixed(1)}%`;

      // The colours of the bar above, by name. On a phone that bar speaks for itself, and only
      // what it cannot say stays (data-must).
      const said = (of, words, must) => {
        const node = el('span', '', words);
        if (of) node.dataset.of = of;
        if (must) node.dataset.must = 'true';
        return node;
      };
      fill($('stpLine'),
        sum.hours ? said('held', say(T.heldHours[kind()], { n: sum.hours }), kind() === 'EXPECTED_PLAN') : null,
        sum.dropped ? said('gone', say(T.droppedHours, { n: sum.dropped })) : null,
        sum.added ? said('added', say(T.addedHours, { n: sum.added })) : null,
        // What the timetables do about it stands beside their button.
        over ? said('over', N.over(over), true)
          : beyond ? said('', say(T.fullAlready, { n: limit }), true)
            : limit ? null : said('', T.summerLimit, true));

      const rows = [...held.map(heldRow), ...S.added.map(addedRow)];
      fill($('stpPlan'), rows.length ? rows : el('li', 'stp-none', T.planEmpty));
    });
    renderActions();
  }

  /* What is missing before there are any timetables, or what they will do that nobody asked for. */
  function goHelp() {
    const { cap } = plan();
    if (!hasRequest()) return asIsOffered() ? say(T.expectedBarNote, { who: WHO }) : movable().length ? T.startWithEither : T.startWith;
    return cap && totals().total > cap ? T.overAdvice : null;
  }

  /* The bar under the courses. */
  function renderActions() {
    const show = $('stpShow');
    show.textContent = S.busy ? T.building : SHOW;
    // Busy is not `disabled`: that would take the keyboard away from the button just pressed.
    show.disabled = S.ended || !hasRequest();
    show.setAttribute('aria-disabled', String(S.busy));
    show.setAttribute('aria-busy', String(S.busy));
    for (const again of [$('stpReset'), $('stpResetHere')]) {
      again.hidden = untouched();
      again.disabled = S.busy || S.ended;
    }
    // An expected week can be asked for as it is: until something is changed, that is the next thing.
    const asIs = asIsOffered();
    $('stpAsIs').hidden = !asIs;
    $('stpAsIs').setAttribute('aria-disabled', String(S.busy));
    show.hidden = asIs && !hasRequest();
    const help = S.busy && asIs ? T.building : goHelp();
    fill($('stpGoTitle'), asIs ? T.expectedBar : facts([N.courses(planCourses().length), N.hours(totals().total)]));
    fill($('stpGoHelp'), help);
    // On a phone the terms to go stand there, unless there is something to be told.
    $('stpGoTitle').parentNode.toggleAttribute('data-must', Boolean(help));
  }

  /* One question for all the registered courses, with three answers. Who has none that could change
     is not asked. Where a course to be added has several sections, the third answer is then all
     there is: a box to tick. */
  function renderAsk() {
    const how = mode();
    const ask = $('stpAsk');
    ask.hidden = !planCourses().some((code) => sectionChoices(code).length);
    ask.querySelector('legend').hidden = !how;
    const answers = [...ask.querySelectorAll('input')];
    answers.at(-1).type = how ? 'radio' : 'checkbox';
    for (const input of answers) {
      input.closest('.stp-way2').hidden = !how && input.value !== 'each';
      input.checked = input.value === (eachShown() ? 'each' : how);
    }
  }

  /* One answer for all the registered courses. */
  function setAll(value) {
    for (const code of movable()) fixSection(code, value);
    // For one to be dropped too, if its drop is taken back.
    for (const row of plan().held) if (choiceOf(row.course_code) === 'drop') S.before[row.course_code] = value;
    S.each = false;
  }

  /* The third answer changes nothing yet: it brings the buttons that choose, and them into sight.
     With the others no section stays chosen for a single course, a course to be added included. */
  function setMode(value) {
    if (value === 'each') {
      S.each = true;
      renderAsk();
      renderPlan();
      fit();
      intoSight($('stpPlan').querySelector('.stp-sec'));
      return;
    }
    const [asked, said] = [JSON.stringify(choices()), mode() ? T.modeSet[value] : T.anySection];
    setAll(value);
    for (const code of S.added) delete S.pins[code];
    // After a look at the third answer and back nothing else is asked for: the timetables stay.
    if (JSON.stringify(choices()) === asked) render(); else changed(said);
  }

  /* An answer changes what is asked for, so the arrow keys only go to it, and a press of Space or
     Enter gives it. Else the way to the third answer would lead through the second, and one key
     could undo the sections chosen by hand. */
  function onAskKey(event) {
    if (event.target.type !== 'radio' || event.altKey || event.ctrlKey || event.metaKey) return;
    const step = { ArrowDown: 1, ArrowUp: 2, [AR ? 'ArrowLeft' : 'ArrowRight']: 1, [AR ? 'ArrowRight' : 'ArrowLeft']: 2 }[event.key];
    if (event.key === 'Enter') event.target.click();
    if (!step) return;
    event.preventDefault();
    const answers = [...$('stpAsk').querySelectorAll('input')];
    answers[(answers.indexOf(event.target) + step) % answers.length].focus();
  }

  /* The way out where the kept sections leave little room, or none. */
  function tryWider() {
    if (S.busy || S.ended) return;
    setAll('any');
    changed(T.modeSet.any);
    // The button went with what stood there.
    $('stpShow').focus({ preventScroll: true });
    showTimetables();
  }
  function widerButton(place) {
    const go = button(`${SMALL} stp-try`, `wider:${place}`, T.widerGo, tryWider);
    go.disabled = S.ended;
    return go;
  }

  function renderCourses() {
    $('stpSeatsSign').hidden = !space().catalog.some((course) => course.sections.length);
    fill($('stpSeats'), seatsKnown() ? dayOfSeats(T.seatsOn) : T.seats);
    renderWhere();
    renderAvailable();
    renderAsk();
    renderPlan();
  }

  // ── 2 timetables ───────────────────────────────────────────────────────

  const heldClasses = () => plan().held.flatMap((course) => course.meetings.map((meeting) => ({
    ...meeting, code: course.course_code, name: course.course_name, section: course.section, hue: hueOf(course.course_code),
  })));

  /* The classes of a timetable. What stays as it is has no mark of its own: the others stand out. */
  function classesOf(option) {
    const kinds = Object.fromEntries(option.courses.map((course) => [course.course_code, { added: 'new', moved: 'chg' }[course.change]]));
    return option.meetings.map((meeting) => ({
      ...meeting, code: meeting.course_code, name: meeting.course_name, kind: kinds[meeting.course_code], hue: hueOf(meeting.course_code),
    }));
  }
  const hourOf = ({ day, start, end: until }) => [day, start, until].join(' ');
  /* Where a course was that moves or goes, drawn behind the week. A class that keeps its hour was
     nowhere else. */
  function leftBehind(option) {
    const stays = new Set(option.courses.filter((course) => course.change === 'same').map((course) => course.course_code));
    const now = new Set(option.meetings.map((meeting) => `${meeting.course_code} ${hourOf(meeting)}`));
    return heldClasses().filter((item) => !stays.has(item.code) && !now.has(`${item.code} ${hourOf(item)}`))
      .map((item) => ({ ...item, hue: undefined, kind: 'alt' }));
  }

  /* A timetable that is the one held already. The server gives it only when it is expected:
     there is nothing to ask for in a registered one. */
  const asItIs = (option) => !option.dropped.length && option.courses.every((course) => course.change === 'same');

  const heldName = () => (kind() === 'EXPECTED_PLAN' ? T.expectedWeek : T.registeredNow);

  function delta(option) {
    const held = space().graduation;
    return held && option.graduation ? option.graduation.terms - held.terms : null;
  }
  /* How much sooner or later than as registered; nothing where it is the same term. */
  function deltaNote(option, tagName) {
    const moved = delta(option);
    if (!moved) return null;
    const node = el(tagName, '', moved < 0 ? N.sooner(-moved) : N.later(moved));
    node.dataset.r = moved < 0 ? 'sooner' : 'later';
    return node;
  }

  const movedIn = (option) => option.courses.filter((course) => course.change === 'moved').map((course) => course.course_code);
  const changesIn = (option) => option.courses.filter((course) => course.change !== 'same').length + option.dropped.length;
  const freeDays = (classes) => window.PlanWeek.WEEKDAYS.filter((day) => !classes.some((item) => item.day === day));

  /* Every timetable by what sets it apart: the days without a class, or that no section of theirs
     moves. What is so of all of them names one only where nothing else does. Of a week with a class
     on every day, and a section that moves, there is nothing to say: an empty name. */
  function titles() {
    const all = options();
    const free = all.map((option) => freeDays(classesOf(option)));
    const keeps = all.map((option) => plan().held.length > 0 && !movedIn(option).length);
    const differ = (list) => list.some((value) => String(value) !== String(list[0]));
    return all.map((option, i) => {
      if (asItIs(option)) return heldName();
      if (!option.days_on_campus) return option.meetings.length ? T.onlineOnly : T.noTimes;
      const days = free[i].length ? say(T.freeOn, { days: joined(free[i].map((day) => (free[i].length > 2 ? DAY.short : DAY.long)[day])) }) : null;
      if (days && differ(free)) return days;
      if (keeps[i] && differ(keeps)) return T.sectionsStay;
      return days || (keeps[i] ? T.sectionsStay : '');
    });
  }

  /* The one timetable that is better than all the others in something, by its place, or -1. Only
     those that leave out the fewest courses compete: a week is not lighter for lacking a course. */
  function onlyBest(value) {
    const fewest = Math.min(...options().map((option) => option.left_out.length));
    const scores = options().map((option) => (option.left_out.length > fewest || asItIs(option) ? Infinity : value(option)));
    const best = Math.min(...scores);
    const known = scores.filter((score) => score !== Infinity);
    return known.length > 1 && known.filter((score) => score === best).length === 1 ? scores.indexOf(best) : -1;
  }

  /* What is the same in all of them is on no card: it stands beside the week of the chosen one. */
  function alike() {
    const all = options();
    const one = (value) => all.every((option) => value(option) === value(all[0]));
    return {
      hours: one((option) => option.credit_hours),
      end: one((option) => JSON.stringify([(option.graduation || {}).academic_year, (option.graduation || {}).term])),
    };
  }

  function graduates(option) {
    const { academic_year: year, term } = option.graduation;
    const moved = deltaNote(option, 'b');
    return [say(T.graduateIn, { term: termName(year, term) }), moved ? [T.comma, moved] : null];
  }

  /* What a card says, before anything is said to tell two of them apart. The same three things
     stand in the same place on every card: the days on campus, the end of the last class and how
     much changes. The days and the hours of a class are in the week, and only there. One that has
     no name of its own has the days on campus for it, and then not among its facts. */
  function cardFacts(option, name, same) {
    const { left_out: missing } = option;
    const [days, last] = weekFacts(option, option.meetings.length);
    return {
      name: name || N.campus(option.days_on_campus),
      missing: !missing.length ? null
        : missing.length === 1 ? say(T.without, { c: ltr(missing[0].course_code) })
          : say(T.someOf, { n: option.courses.length, all: option.courses.length + missing.length }),
      facts: [
        name ? days : null, last,
        asItIs(option) ? null : plan().held.length ? N.changes(changesIn(option)) : N.courses(option.courses.length),
      ],
      more: [
        same.hours ? null : N.hours(option.credit_hours),
        same.end || !option.graduation ? null : graduates(option),
      ].filter(Boolean),
    };
  }
  const weekFacts = ({ days_on_campus: days, latest_end: last }, classes) => [
    days ? N.days(days) : classes ? T.onlineOnly : T.noTimes, last ? say(T.ends, { t: ltr(last) }) : null];

  /* The sections that tell one timetable from the others given: as few as it takes. */
  function ownSections(option, others) {
    const sections = ({ courses }) => courses.map((course) => `${course.course_code} ${course.section}`.trim());
    let rivals = others.map(sections);
    const said = [];
    while (rivals.length) {
      const shared = (section) => rivals.filter((rival) => rival.includes(section)).length;
      const next = sections(option).filter((section) => !said.includes(section))
        .reduce((best, section) => (best && shared(best) <= shared(section) ? best : section), '');
      if (!next || shared(next) === rivals.length) break;
      said.push(next);
      rivals = rivals.filter((rival) => rival.includes(next));
    }
    return said.length ? listed(said.map((section) => ltr(section))) : null;
  }

  /* From when to when the small weeks are drawn: a working day, or as much longer as one of them is. */
  const minuteOf = (time) => time.split(':').reduce((hours, minutes) => Number(hours) * 60 + Number(minutes));
  const drawn = (classes) => classes.filter((item) => !item.online && item.start && item.end);
  function dayOfMinis() {
    const all = drawn([...heldClasses(), ...options().flatMap(classesOf)]);
    return [Math.min(9 * 60, ...all.map((item) => minuteOf(item.start))), Math.max(17 * 60, ...all.map((item) => minuteOf(item.end)))];
  }
  /* A small picture of a week: a column a day, a bar a class. */
  function miniOf(classes, [from, to]) {
    const part = (minutes) => String(Math.round((minutes / (to - from)) * 1000) / 10);
    const node = el('span', 'stp-mini', window.PlanWeek.WEEKDAYS.map((day) => el('span', '',
      drawn(classes).filter((item) => item.day === day).map((item) => {
        const bar = swatch(item.code);
        bar.style.setProperty('--stp-from', part(minuteOf(item.start) - from));
        bar.style.setProperty('--stp-long', part(minuteOf(item.end) - minuteOf(item.start)));
        return bar;
      }))));
    node.setAttribute('aria-hidden', 'true');
    return node;
  }

  function cardOf(value, { name, tags, mini, words }) {
    const chosen = S.tab === value;
    const node = button('stp-card', `tab:${value}`, [
      el('span', 'stp-card-n', el('span', '', name), tags),
      mini,
      el('span', 'stp-card-x', words.map((word) => el('span', '', word))),
    ], () => selectTab(value));
    node.id = `stpTab-${value}`;
    node.setAttribute('role', 'tab');
    node.setAttribute('aria-selected', String(chosen));
    node.setAttribute('aria-controls', 'stpPane');
    node.tabIndex = chosen ? 0 : -1;
    return node;
  }

  function renderTabs() {
    const tabs = $('stpTabs');
    const two = comparing();
    tabs.hidden = !two;
    $('stpWider').hidden = !two || mode() !== 'keep';
    fill($('stpWider'), $('stpWider').hidden ? null : [el('p', '', T.wider), widerButton('cards')]);
    if (!two) { fill(tabs); return; }

    const all = options();
    const same = alike();
    const others = (i, which = () => true) => all.filter((_, j) => j !== i && which(j));
    // What is so of all of them sets none apart, and some have no name: those are named by the
    // sections that only they have among their like.
    const titled = titles();
    const like = (i) => (j) => plain(titled[j]) === plain(titled[i]);
    const shared = all.every((_, i) => like(0)(i));
    const names = titled.map((name, i) => ((shared || !name) && ownSections(all[i], others(i, like(i)))) || name);
    // Two cards may never read the same: those that would say their own sections too.
    const faces = all.map((option, i) => cardFacts(option, names[i], same));
    const read = faces.map((face) => plain([face.name, face.missing, face.facts, face.more]));
    const sections = all.map((option, i) => ownSections(option, others(i, (j) => read[j] === read[i])));
    const hours = dayOfMinis();
    const best = [
      [onlyBest((option) => option.days_on_campus), T.fewestDays],
      [plan().held.length ? onlyBest((option) => movedIn(option).length) : -1, T.fewestChanges],
      [onlyBest((option) => (option.latest_end ? Number(option.latest_end.replace(':', '')) : Infinity)), T.earliestEnd],
    ];
    const nodes = all.map((option, i) => {
      // A name that says it needs no tag for it.
      const praise = best.find(([at, words]) => at === i && !(words === T.fewestChanges && names[i] === T.sectionsStay));
      return cardOf(i, {
        name: faces[i].name,
        tags: [
          i === 0 && all.length > 1 ? tag('good', T.suggested) : null,
          praise ? tag('', praise[1]) : null,
          faces[i].missing ? tag('care', faces[i].missing) : null,
        ],
        mini: miniOf(classesOf(option), hours),
        words: [...faces[i].facts, ...faces[i].more, sections[i] ? el('b', '', sections[i]) : null].filter((word, at) => at < 3 || word),
      });
    });
    if (plan().held.length && !all.some(asItIs)) {
      const held = cardOf(HELD, {
        name: heldName(), mini: miniOf(heldClasses(), hours), words: weekFacts(plan().held_week, heldClasses().length),
      });
      held.dataset.held = 'true';
      nodes.push(held);
    }
    keepFocus(() => fill(tabs, nodes));
  }

  // ── the room there is ──────────────────────────────────────────────────

  /* On a computer the parts of a step stand beside each other, each as high as the window leaves it.
     The styles say whether the page has the room for that (--stp-beside); anywhere else the parts
     follow one another down the page. */
  const beside = () => getComputedStyle(root).getPropertyValue('--stp-beside').trim() === '1';
  const tooLong = (node) => node.scrollHeight > node.clientHeight + 1;
  /* What is drawn there has small letters in boxes of a set height. A reader whose browser draws no
     letters as small, or sets them further apart, gets the page that runs on, where nothing is cut.
     Ten letters tell: as they were drawn for, they are 101 pixels wide and 12 high. */
  const lettersFit = () => $('stpLetters').offsetWidth <= 107 && $('stpLetters').offsetHeight <= 13;
  /* What scrolls alone is reached with the keyboard too, in every browser. */
  const alone = (list) => beside() && tooLong(list);
  function reachAll() {
    for (const list of $('stpPane').querySelectorAll('.stp-aside, .stp-hours')) {
      if (alone(list)) list.tabIndex = 0; else list.removeAttribute('tabindex');
    }
  }

  /* What scrolls alone in the first step: the column of both lists, or each of them where there is
     no week to stand beside. */
  const courseLists = () => ($('stpLists').getClientRects().length ? [$('stpLists')] : [...$('stpLists').children]);

  /* How much higher the page would have to be: for all that stands in it, and for each list that
     scrolls to show a few lines at once. */
  function lacking() {
    const few = 6 * parseFloat(getComputedStyle(document.documentElement).fontSize);
    const lists = [...courseLists(), ...root.querySelectorAll('#stpTabs, .stp-aside, .stp-hours')].filter((list) => list.getClientRects().length);
    return Math.max(root.scrollHeight - root.clientHeight, ...lists.map((list) => Math.min(list.scrollHeight, few) - list.clientHeight));
  }

  /* A notice, a refusal or a request that waits takes its height from the work under it. Where the
     window has too little for both, the courses that fit nowhere scroll alone, and in a window that
     is lower still the page is as high as it must be and scrolls. */
  function fitPage() {
    const main = root.closest('main');
    const down = main.scrollTop;
    delete root.dataset.low;
    root.style.removeProperty('--stp-high');
    if (beside()) {
      if (lacking() > 1) root.dataset.low = 'true';
      const more = lacking();
      if (more > 1) root.style.setProperty('--stp-high', `${Math.ceil(root.clientHeight + more)}px`);
      // Without its height for a moment, the page had nothing to be scrolled by.
      if (down) main.scrollTop = down;
    }
    // The answer to a build is given the keyboard (toTop), so it never goes without a tabindex.
    $('stpOutcome').tabIndex = alone($('stpOutcome')) ? 0 : -1;
  }

  /* The courses of step 1 stand closer where they would not all be in sight otherwise. Those that
     cannot be added are not counted: to unfold them moves nothing above them. */
  function fitLists() {
    const lists = $('stpLists');
    const shut = $('stpBlocked');
    lists.removeAttribute('data-tight');
    lists.toggleAttribute('data-tight', beside() && courseLists().some((list) =>
      list.scrollHeight - (list.contains(shut) ? shut.offsetHeight : 0) > list.clientHeight + 1));
  }

  /* The way to graduation stands beside the question where that line has room for both, and else in
     the bar at the foot. */
  function fitWhere() {
    const top = $('stpTop');
    top.removeAttribute('data-full');
    const [ask, facts] = [$('stpAsk'), $('stpFacts')].map((part) => part.getBoundingClientRect());
    const full = beside() && (!$('stpWeek') || facts.top >= ask.bottom - 1);
    top.toggleAttribute('data-full', full);
    $('stpGo').toggleAttribute('data-where', full);
  }

  /* What only measuring can tell. It is asked again whenever the page's size changes. */
  function fit() {
    if (!S.data) return;
    root.toggleAttribute('data-flow', !lettersFit());
    if (!comparing()) { showWeek(); fitWhere(); }
    fitPage();
    if (!comparing()) { fitLists(); reachAll(); return; }
    const tabs = $('stpTabs');
    const wide = beside();
    tabs.setAttribute('aria-orientation', wide ? 'vertical' : 'horizontal');
    // What is longer than its place stands closer, before it scrolls.
    for (const list of [tabs, $('stpPane').querySelector('.stp-aside')]) {
      list.removeAttribute('data-tight');
      list.toggleAttribute('data-tight', wide && tooLong(list));
    }
    reachAll();
    // The chosen one is in sight in a list that scrolls. Only the list moves, never the page.
    const [card, list] = [$(`stpTab-${S.tab}`), tabs].map((node) => node.getBoundingClientRect());
    if (wide) tabs.scrollTop += Math.min(0, card.top - list.top - 3) + Math.max(0, card.bottom - list.bottom + 3);
    else tabs.scrollLeft += Math.min(0, card.left - list.left - 16) + Math.max(0, card.right - list.right + 16);
  }

  function selectTab(value) {
    S.tab = value;
    showTab();
  }
  function showTab() {
    renderTabs();
    renderPane();
    renderBar();
    fit();
  }

  function onTabKey(event) {
    const tabs = [...$('stpTabs').children];
    const here = tabs.indexOf(document.activeElement);
    if (here < 0) return;
    const forward = AR ? 'ArrowLeft' : 'ArrowRight';
    const back = AR ? 'ArrowRight' : 'ArrowLeft';
    const to = { [forward]: (here + 1) % tabs.length, [back]: (here + tabs.length - 1) % tabs.length, ArrowDown: (here + 1) % tabs.length, ArrowUp: (here + tabs.length - 1) % tabs.length, Home: 0, End: tabs.length - 1 }[event.key];
    if (to === undefined) return;
    event.preventDefault();
    const key = tabs[to].dataset.key;
    tabs[to].click();
    focusKey(key);
  }

  /* One change: what is asked for, the course with its section, and under them what is known of it. */
  function changeRow(what, code, sections, lines) {
    const word = el('span', 'stp-kind', { add: T.kindAdd, chg: T.kindMove, drop: T.kindDrop }[what]);
    word.dataset.kd = what;
    return el('li', '', word, el('span', 'stp-move', ltr(code), sections), lines);
  }
  /* The sign between what was and what is then, and the word for it that a screen reader says. */
  const then = () => el('span', 'stp-then', sign('chevron-forward', 12), el('span', 'sr-only', T.to));
  function lineOf(words, tone) {
    const node = el('small', '', words);
    if (tone) node.dataset.r = tone;
    return node;
  }
  const timesOf = (meetings) => (meetings.length ? when(meetings, LANG) : T.noTimes);
  const sectionThen = (course) => [' ', el('s', '', ltr(course.from_section || '—')), ' ', then(), ' ', ltr(course.section)];
  const sectionNew = (course) => (course.section ? [' ', ltr(course.section)] : null);

  /* The hours that change with the section: where it was, and where it is then. */
  function hoursThen(option, course) {
    const was = heldOf(course.course_code).meetings;
    const now = option.meetings.filter((meeting) => meeting.course_code === course.course_code);
    const known = (list) => new Set(list.map(hourOf));
    const [gone, come] = [was.filter((item) => !known(now).has(hourOf(item))), now.filter((item) => !known(was).has(hourOf(item)))];
    return gone.length && come.length ? [when(gone, LANG), ' ', then(), ' ', when(come, LANG)] : timesOf(now);
  }
  function seatsLine(course) {
    if (course.full) return lineOf(T.full, 'few');
    return typeof course.free === 'number' ? lineOf(N.seats(course.free), aFew(course.free) ? 'few' : '') : null;
  }

  function changesOf(option) {
    return [
      ...option.courses.filter((course) => course.change !== 'same').map((course) => (course.change === 'moved'
        ? changeRow('chg', course.course_code, sectionThen(course), [lineOf(hoursThen(option, course)), seatsLine(course)])
        : changeRow('add', course.course_code, sectionNew(course),
          [lineOf(timesOf(option.meetings.filter((meeting) => meeting.course_code === course.course_code))), seatsLine(course)]))),
      ...option.dropped.map((code) => changeRow('drop', code, null, lineOf(nameOf(code)))),
    ];
  }

  function reasonFor(words, reason, code) {
    // In summer there is no figure this page may quote.
    if (reason === 'limit' && !plan().cap && words.limitSummer) return words.limitSummer;
    const { sections } = courseOf(code);
    if (reason === 'full' && !heldOf(code) && everyFull(sections)) return sections.length > 1 ? words.fullAll : words.fullOnly;
    return reason === 'clash' && pinOf(code) ? words.clashPinned : words[reason];
  }

  /* A heading with how many there are of it, and the sign that explains it. */
  const headOf = (words, count, explained) => el('div', 'stp-ph', el('h3', '', words, ' ', el('span', 'n', String(count))), explained);

  /* What stands beside the chosen week: what it changes, the courses it has no place for, and what
     it comes to beside the week that is held, down to the hours of each term until graduation. */
  function side(option) {
    const changes = option ? changesOf(option) : [];
    const seats = seatsKnown() && option && option.courses.some((course) => course.change !== 'same' && seatsOf(course));
    return el('aside', 'stp-aside',
      changes.length ? el('section', '',
        headOf(T.whatChanges, changes.length, seats ? signOf('seats', T.aboutSeats, dayOfSeats(T.seatsOn)) : null),
        el('ul', 'stp-diff', changes)) : null,
      option && option.left_out.length ? leftOutOf(option, seats) : null,
      el('section', '', compared(option)));
  }

  /* A small table: this timetable, and beside it the one that is held. Of one alone the name of the
     column is for a screen reader: its card says it. */
  function compared(option) {
    const as = Boolean(option) && !asItIs(option);
    const two = as && plan().held.length > 0;
    const sums = (two ? [option, null] : [option]).map(sumsOf);
    const columns = [as ? T.thisTimetable : heldName(), two ? T.heldColumn[kind()] : null].filter(Boolean);
    const head = (scope, words) => {
      const cell = el('th', '', words);
      cell.scope = scope;
      return cell;
    };
    const line = (name, value) => el('tr', '', head('row', name), sums.map((sum, i) => el('td', '', value(sum, i))));
    const ending = ({ graduation }, i) => (graduation
      ? [termName(graduation.academic_year, graduation.term), i ? null : as ? deltaNote(option, 'small') : null] : '—');
    const termsOf = ({ graduation }) => (graduation ? graduation.by_term : []);
    const terms = sums.map(termsOf).reduce((most, list) => (list.length > most.length ? list : most));
    const top = el('thead', '', el('tr', '', el('td', ''), columns.map((words) => head('col', two ? words : el('span', 'sr-only', words)))));
    top.toggleAttribute('data-quiet', !two);
    const body = el('tbody', '',
      // The hours of this term open the list of the terms, where there is one.
      terms.length ? null : line(T.hoursLabel, (sum) => String(sum.hours)),
      line(T.campus, (sum) => whole(sum.days ? N.days(sum.days) : T.noCampus)),
      line(sums.some((sum) => sum.free.length > 1) ? T.freeDays : T.freeDay, (sum) => (sum.free.length
        // The column holds the name of one day. Several are named shortly, as the week names them.
        ? facts(sum.free.map((day) => (sum.free.length > 1 ? DAY.short : DAY.long)[day])) : T.noFreeDay)),
      line(T.lastEnd, (sum) => (sum.last ? ltr(sum.last) : '—')),
      terms.length ? line([T.graduation, signOf('estimate', T.estimateSign, T.estimate)], ending) : null);
    if (!terms.length) return el('table', 'stp-cmp', top, body);
    const each = head('rowgroup', T.runHours);
    each.colSpan = sums.length + 1;
    return el('table', 'stp-cmp', top, body, el('tbody', '', el('tr', 'stp-each', each), terms.map((term, i) =>
      line(termName(term.academic_year, term.term), (sum) => {
        const own = termsOf(sum)[i];
        return !own ? null : own.waiting ? T.waitTerm : String(own.credits);
      }))));
  }
  /* What a week comes to. Without one it is the week that is held. */
  function sumsOf(option) {
    const week = option || plan().held_week;
    return {
      hours: option ? option.credit_hours : plan().held_hours,
      days: week.days_on_campus,
      free: freeDays(option ? classesOf(option) : heldClasses()),
      last: week.latest_end,
      graduation: (option ? option.graduation : space().graduation) || null,
    };
  }

  /* The courses a timetable has no place for, each with its reason and what would make room. */
  function leftOutOf(option, seatsTold) {
    // What can be done about a course that is in no timetable stands above them all.
    const inNone = (code) => (S.data.unplaced || []).some((course) => course.course_code === code);
    return el('section', '', headOf(T.leftOut, option.left_out.length, seatsTold ? null : seatsSign(option.left_out)),
      el('ul', 'stp-left', option.left_out.map((course) => {
        const code = course.course_code;
        return el('li', '', el('strong', '', ltr(code)), el('small', '', say(reasonFor(T.because, course.reason, code), { n: plan().cap })),
          waysIn('beside', code, course.ways), inNone(code) ? null : seatWays('beside', course, course.reason));
      })));
  }
  /* The sign that tells of the seats, where a reason is about them or a change of section is offered. */
  function seatsSign(courses) {
    const words = seatsWords(courses, courses.some((course) => ABOUT_SEATS.includes(course.reason)));
    return words ? signOf('seats', T.aboutSeats, words) : null;
  }

  // ── what would let a course in ─────────────────────────────────────────

  /* Sections at the same times are one choice. */
  function sectionGoneTo(change, words) {
    const section = ltr(change.section || '—');
    if (!change.same_times.length) return section;
    return say(words, { s: section, list: oneOf(change.same_times.map((label) => ltr(label))) });
  }

  /* What the change does to the week, only where it does something. Where one of several courses
     goes for it, each of them leaves another week, and the server says none. */
  function weekThen({ now, after }) {
    if (!now) return null;
    const days = after.days_on_campus - now.days_on_campus;
    const wait = after.idle_minutes - now.idle_minutes;
    const time = el('span', 'stp-nb', N.time(Math.abs(wait)));
    const parts = [
      days ? say(days < 0 ? T.fewerDays : T.moreDays, { n: N.days(Math.abs(days)) }) : null,
      Math.abs(wait) >= WAIT_WORTH_SAYING ? say(wait < 0 ? T.lessWait : T.moreWait, { n: time }) : null,
    ].filter(Boolean);
    return parts.length ? say(T.weekThen, { list: parts.flatMap((part, i) => (i ? [T.weekAnd, part] : [part])) }) : null;
  }

  /* One way in words. A forecast is not a registration: nothing in it is the student's to change. */
  function wayWords(way) {
    const expected = kind() === 'EXPECTED_PLAN';
    const changes = way.changes.map((change) => say(expected ? T.changeExpected : T.change, {
      c: ltr(change.course_code),
      o: ltr(change.from_section || '—'),
      s: sectionGoneTo(change, expected ? T.sameTimesMid : T.sameTimes),
      w: when(change.meetings, LANG),
    }));
    const moved = way.moved.map((change) => say(T.movedTo, {
      c: ltr(change.course_code), o: ltr(change.from_section || '—'), s: sectionGoneTo(change, T.sameTimesMid),
    }));
    const also = way.also.length
      ? say(way.also.length > 1 ? T.alsoMany : T.alsoOne, { list: joined(way.also.map((code) => ltr(code))) }) : null;
    // What goes for it: any one of these, each a course or several.
    const gone = way.instead_of.map((codes) => joined(codes.map((code) => ltr(code))));
    return [
      say(expected ? T.fitsIfExpected : T.fitsIf, {
        instead: gone.length ? say(T.insteadOf, { list: oneOf(gone) }) : null,
        list: changes.flatMap((change, i) => (i ? [T.and, change] : [change])),
      }),
      [...moved, also, weekThen(way)].filter(Boolean).map((sentence) => [' ', sentence]),
    ];
  }

  function offer(name, { words, label, act }) {
    const line = el('p', 'wk-said', words);
    line.id = `stpWay-${name.replace(/\W/g, '_')}`;
    const go = button(`${SMALL} stp-try`, `try:${name}`, label, act);
    // Several buttons say the same: each is read with the change it tries.
    go.setAttribute('aria-describedby', line.id);
    go.disabled = S.ended;
    return el('div', 'stp-way', line, go);
  }

  /* The first in full, the others folded away behind their number. */
  function offers(own, [best, ...others], count) {
    let more = null;
    if (others.length) {
      const summary = el('summary', '', count(others.length));
      summary.dataset.key = `ways:${own}`;
      more = el('details', '', summary, others.map((one, i) => offer(`${own}:${i + 1}`, one)));
      more.open = S.unfolded.has(own);
      // A redraw must not fold what the student opened.
      more.addEventListener('toggle', () => { if (more.open) S.unfolded.add(own); else S.unfolded.delete(own); });
    }
    return el('div', 'stp-ways', offer(`${own}:0`, best), more);
  }

  /* The best way comes first. Without a list there is nothing to say: nobody knows, or it stands
     above the timetables already. ``place`` is where these stand, because a course can have some
     there and others beside a timetable. */
  function waysIn(place, code, ways) {
    if (!Array.isArray(ways)) return null;
    if (!ways.length) return el('div', 'stp-ways', el('p', '', T.noWay));
    return offers(`${place}:${code}`, ways.map((way) => ({ words: wayWords(way), label: T.tryIt, act: () => tryWay(code, way) })), N.ways);
  }

  /* What can be done where it is for want of a seat: choose a full section all the same, or have
     the timetables made again with the one that has a seat now. */
  const ABOUT_SEATS = ['full', 'seat_again'];
  function seatWays(place, { course_code: code, full_sections: ids }, reason) {
    if (reason === 'seat_again') {
      const go = button(SMALL, `again:${place}:${code}`, T.showAgain, () => { S.triedFor = code; showTimetables(); });
      go.disabled = S.ended;
      return el('div', 'stp-ways', go);
    }
    const full = courseOf(code).sections.filter((section) => (ids || []).includes(section.id));
    return full.length ? offers(`${place}-full:${code}`, full.map(({ id, label, meetings }) => ({
      words: say(T.stillChoose, { s: ltr(label || '—'), w: when(meetings, LANG) }),
      label: el('span', '', say(T.choose, { s: ltr(label || '—') })),
      act: () => tryWay(code, { changes: [{ course_code: code, section_id: id, section: label }] }),
    })), N.others) : null;
  }

  /* From when the seats are, or who knows of them: for a box that tells of seats, or that offers a
     change of section. */
  function seatsWords(courses, told) {
    if (seatsKnown() && told) return dayOfSeats(T.seatsOn);
    if (!courses.some((course) => course.ways && course.ways.length)) return null;
    return seatsKnown() ? dayOfSeats(T.notSuggested) : T.seats;
  }

  /* The courses of a timetable that have no class times on file, so nothing can be said of a clash. */
  function untimedOf(classes, courses) {
    const timed = new Set(classes.map((item) => item.code));
    return courses.map((course) => course.course_code).filter((code) => !timed.has(code));
  }

  /* The week held now and every timetable beside it start together: choosing a tab moves no hour. */
  const opens = () => window.PlanWeek.opens([...heldClasses(), ...options().flatMap(classesOf)]);

  /* The week of a timetable with the key of its marks, or the week held now under its name. */
  function weekOf(option) {
    const host = el('div', 'stp-hours');
    const classes = option ? classesOf(option) : heldClasses();
    const was = option ? leftBehind(option) : [];
    const marks = { chg: T.legendChanged, new: T.legendNew, alt: T.legendWas };
    window.PlanWeek.render(host, [...classes, ...was], { language: LANG, opens: opens() });
    const untimed = untimedOf(classes, option ? option.courses : plan().held);
    const note = (words) => el('p', 'wk-note', sign('warning', 14), el('span', '', words));
    return el('section', 'wk',
      comparing() ? el('div', 'wk-lg', el('h3', '', T.myWeek), window.PlanWeek.key(marks, LANG, [...classes, ...was]))
        : el('h3', 'sr-only', heldName()),
      host,
      untimed.length ? note(say(T.untimed, { list: joined(untimed.map((code) => ltr(code))) })) : null,
      window.PlanWeek.clashes(classes).map(([a, b]) => note(say(T.overlap, { a: ltr(a), b: ltr(b) }))));
  }

  /* The changes as plain text, for the person who will make them. Codes stay left to right. */
  function listText(option) {
    const { academic_year: year, term } = S.data.draft;
    const fixed = (text) => (AR ? `\u2066${text}\u2069` : String(text));
    const title = (code) => `${fixed(code)} ${nameOf(code)}`.trim();
    const line = (sentence, parts) => plain(say(sentence, parts));
    const times = (code) => plain(when(option.meetings.filter((meeting) => meeting.course_code === code), LANG));
    const lines = [line(T.copyTitle, { t: fixed(term), y: fixed(year) }), ''];
    for (const course of option.courses) {
      const parts = { c: title(course.course_code), s: fixed(course.section), o: fixed(course.from_section || '—'), w: times(course.course_code) };
      if (course.change === 'added') lines.push(line(T.copyAdd, parts));
      if (course.change === 'moved') lines.push(line(T.copyMove, parts));
    }
    for (const code of option.dropped) lines.push(line(T.copyDrop, { c: title(code) }));
    const same = option.courses.filter((course) => course.change === 'same');
    if (same.length) lines.push(line(T.copySame, { list: same.map((course) => fixed(`${course.course_code} ${course.section}`.trim())).join(T.comma) }));
    lines.push('', T.copyEnd);
    return lines.join('\n');
  }

  async function copyList(option) {
    const text = listText(option);
    try {
      await navigator.clipboard.writeText(text);
      tell(T.copied, 'success');
    } catch {
      // No clipboard on this browser or page: the text itself, ready to select.
      const area = el('textarea', 'stp-words');
      area.readOnly = true;
      area.rows = Math.min(12, text.split('\n').length);
      area.value = text;
      area.setAttribute('aria-label', T.copy);
      const pane = $('stpPane');
      pane.querySelectorAll('textarea').forEach((old) => old.remove());
      pane.append(area);
      fit();
      area.focus();
      area.select();
      tell(T.copyFailed, 'info');
    }
  }

  /* The courses a request would be refused for, each with its reason. */
  const shutLines = (codes) => codes.map((code) => [code, whyShut(code)]).filter(([, why]) => why)
    .map(([code, why]) => el('p', '', say(T.notWith, { c: ltr(code), why })));

  /* What a sent timetable would be refused for, and what is asked for beside the changes. */
  function sendingOf(option) {
    const { adds } = askedOf(option);
    const shut = maySend() ? shutLines(adds.map((course) => course.course_code)) : [];
    // The counts are of what changes. A course that stays, and that only a forecast has, is asked for too.
    return { shut, also: maySend() && !shut.length ? adds.filter((course) => course.change === 'same') : [] };
  }

  /* Said above the week, where there is room for it, and not in the bar. */
  function sendNotes(option) {
    const { shut, also } = sendingOf(option);
    if (!shut.length && !also.length) return null;
    const note = el('div', 'page-note stp-note', sign(shut.length ? 'warning' : 'info', 18), el('div', 'page-note-words', shut,
      also.length ? el('p', '', say(T.expectedToo, { list: listed(also.map((course) => ltr(`${course.course_code} ${course.section}`.trim()))) })) : null));
    note.dataset.tone = shut.length ? 'warning' : 'info';
    return note;
  }

  function optionBar(option) {
    const changes = changesIn(option);
    const { shut } = sendingOf(option);
    const words = el('div', 'stp-bar-t',
      el('strong', '', changes ? N.changes(changes) : N.courses(option.courses.length)),
      el('p', 'stp-sum', N.hours(option.credit_hours)),
      shut.length ? el('p', '', T.notAsItIs) : null);
    return [
      words,
      button('btn btn-outline-secondary stp-icon', 'copy', [sign('copy', 16), el('span', '', T.copy)], () => copyList(option)),
      maySend() && !asksNothing(option) && !shut.length ? button('btn btn-primary', 'send', T.review, () => openSend(option)) : null,
    ];
  }

  /* The registered week, beside the others: there is nothing in it to send. */
  function heldBar() {
    if (!maySend() || kind() !== 'REGISTERED') return null;
    return el('div', 'stp-bar-t', el('strong', '', T.heldBar), el('p', '', say(T.heldBarNote, { who: WHO })));
  }

  /* The bar under the timetables: what the one on screen changes, and what to do with it. */
  function renderBar() {
    const option = comparing() ? options()[S.tab] || null : null;
    const nodes = option ? optionBar(option) : comparing() ? heldBar() : null;
    $('stpBar').hidden = !nodes;
    keepFocus(() => fill($('stpBar'), nodes));
  }

  /* The expected week, before any timetable is made: it can be asked for as it is, unless a course
     in it could not be registered. */
  const expectedStands = () => maySend() && kind() === 'EXPECTED_PLAN' && untouched();
  const expectedShut = () => shutLines(plan().held.map((course) => course.course_code));
  const asIsOffered = () => expectedStands() && !expectedShut().length;

  /* What is sent is always a timetable the server made, so this one is made first. */
  async function askAsItIs() {
    if (S.busy || S.ended) return;
    await build();
    const option = options().find(asItIs);
    if (option && maySend()) openSend(option);
  }

  // ── sending it to the advisor ──────────────────────────────────────────

  /* What the server says of requests: nothing at all while they are switched off. */
  const asks = () => S.data.request || null;
  const lastSent = () => (asks() || {}).latest || null;
  const pending = () => (lastSent() && lastSent().open ? lastSent() : null);
  const maySend = () => Boolean($('stpSend') && asks() && asks().accepting && !pending() && !S.ended);
  /* Not after the last day to change registration: then no other one can be sent at all. */
  const anotherLater = () => (asks().accepting ? `${T.oneAtATime} ` : null);

  function requestLink(url, className) {
    const link = el('a', className || '', el('span', '', T.seeRequest));
    link.href = url;
    return link;
  }

  /* Where the last timetable sent has got to: while it is open, while its answer waits to be
     checked, and while there is anything in it the student has not read. */
  function renderRequest() {
    const box = $('stpRequest');
    const last = lastSent();
    box.hidden = !(last && (last.open || last.unread || last.status === 'FINISHED'));
    if (box.hidden) { fill(box); return; }
    const link = requestLink(last.url, SMALL);
    link.append(sign('chevron-forward', 18));
    fill(box, sign(last.open && last.status !== 'NEEDS_INFORMATION' ? 'clock' : 'message', 18),
      el('div', 'page-note-words', el('p', 'page-note-title', last.title), ' ',
        el('p', '', say(T.requestNo, { r: ltr(last.reference) }), ' ', last.open ? anotherLater() : null)),
      link);
  }

  /* What a timetable asks the advisor to do, as the request will have it: a forecast is not a
     registration, so its courses are to be registered like any other, and none can be dropped. */
  function askedOf(option) {
    const registered = (code) => Boolean((heldOf(code) || {}).registered);
    const here = (course) => registered(course.course_code);
    return {
      adds: option.courses.filter((course) => !here(course)),
      moves: option.courses.filter((course) => here(course) && course.change !== 'same'),
      drops: option.dropped.filter(registered),
      same: option.courses.filter((course) => here(course) && course.change === 'same'),
      expected: option.dropped.filter((code) => !registered(code)),
    };
  }

  /* A timetable that only leaves out what was expected asks for nothing in the portal. */
  const asksNothing = (option) => ['adds', 'moves', 'drops'].every((name) => !askedOf(option)[name].length);

  /* What the advisor is asked to do, course by course. */
  function rowsToSend(option) {
    const { adds, moves, drops } = askedOf(option);
    const times = (course) => lineOf(timesOf(option.meetings.filter((meeting) => meeting.course_code === course.course_code)));
    return [
      ...adds.map((course) => changeRow('add', course.course_code, sectionNew(course), [lineOf(nameOf(course.course_code)), times(course)])),
      ...moves.map((course) => changeRow('chg', course.course_code, sectionThen(course),
        [lineOf(nameOf(course.course_code)), lineOf(hoursThen(option, course))])),
      ...drops.map((code) => changeRow('drop', code, null, lineOf(nameOf(code)))),
    ];
  }

  /* What was checked and is in order, and then the seats that may be gone. A thing that is not in
     order, or cannot be known, is not said. */
  function sendChecks(option) {
    const { adds, moves } = askedOf(option);
    const classes = classesOf(option);
    const { limit, cap } = plan();
    const asked = [...adds, ...moves];
    const at = (course) => ({ c: ltr(course.course_code), s: ltr(course.section || '—'), d: ltr(space().seats_on) });
    const line = (care, words) => {
      const node = el('li', '', sign(care ? 'warning' : 'check', 16), el('span', '', words));
      if (care) node.dataset.r = 'care';
      return node;
    };
    return [
      adds.length && adds.every((course) => courseOf(course.course_code).prerequisites_passed) ? line(false, T.passedAll) : null,
      !window.PlanWeek.clashes(classes).length && !untimedOf(classes, option.courses).length ? line(false, T.noClash) : null,
      limit && cap === limit && option.credit_hours <= limit
        ? line(false, say(T.within, { h: N.hours(option.credit_hours), n: limit })) : null,
      ...asked.filter((course) => course.full).map((course) => line(true, say(T.wasFull, at(course)))),
      ...asked.filter((course) => !course.full && typeof course.free === 'number' && aFew(course.free))
        .map((course) => line(true, say(T.hadFew, { ...at(course), n: N.seats(course.free) }))),
    ].filter(Boolean);
  }

  const sendBox = { option: null, version: 0, busy: false, over: false, title: '', words: '' };
  const boxOpen = () => Boolean($('stpSend') && $('stpSend').hasAttribute('open'));

  function showBox() {
    const dialog = $('stpSend');
    if (boxOpen()) return;
    if (dialog.showModal) dialog.showModal(); else dialog.setAttribute('open', '');
    renderSteps();
  }

  /* The student presses Send in the box, never on the page: what goes to the advisor is read first. */
  function openSend(option) {
    const { version } = S.data.draft;
    const { same, expected } = askedOf(option);
    const kept = (sentence, codes) => (codes.length
      ? el('p', 'stp-kept', say(sentence, { list: listed(codes.map((code) => ltr(code))) })) : null);
    // The version read here goes with it: the plan may change under an open box.
    Object.assign(sendBox, { option, version, busy: false, over: false });
    fill($('stpSendWhat'), el('ul', 'stp-diff', rowsToSend(option)),
      kept(T.same, same.map((course) => `${course.course_code} ${course.section}`.trim())),
      kept(T.expectedOut, expected));
    const checks = sendChecks(option);
    $('stpSendChecks').hidden = !checks.length;
    fill($('stpSendChecks'), checks);
    sayInBox(null);
    sendButton();
    showBox();
  }

  /* Pressing twice must not send twice, and the button keeps the keyboard while it waits. */
  function sendButton() {
    const go = $('stpSendGo');
    go.setAttribute('aria-disabled', String(sendBox.busy || sendBox.over));
    go.querySelector('span').textContent = sendBox.busy ? T.sending : sendBox.words;
  }

  function sayInBox(message, url) {
    const line = $('stpSendError');
    line.hidden = !message;
    fill(line, message ? [sign('warning', 16), el('div', '', message, url ? [' ', requestLink(url)] : null)] : null);
    if (message && line.scrollIntoView) line.scrollIntoView({ block: 'nearest' });
  }

  function closeBox() {
    if (sendBox.busy) return;
    const dialog = $('stpSend');
    if (dialog.close) dialog.close(); else dialog.removeAttribute('open');
  }

  /* Refusals after which the same press could be taken. After any other, the timetable on screen
     is not one that can be sent any more, and the page reads the plan again. */
  const ANOTHER_TRY = ['RATE_LIMITED', 'CASE_CHANGED', 'BODY_TOO_LONG', 'BODY_INVALID'];

  async function sendIt() {
    if (sendBox.busy || sendBox.over || S.ended) return;
    sendBox.busy = true;
    sayInBox(null);
    sendButton();
    const note = $('stpSendNote').value;
    const reply = await post('send/', { option: sendBox.option.key, version: sendBox.version, note });
    // Its own page says what happened. The box stays shut to a second press until it opens.
    if (reply.ok) { window.location.assign(reply.body.url); return; }
    sendBox.busy = false;
    if (reply.status === 403) {
      unsent(note);
      closes(reply);
      return;
    }
    if ([404, 410].includes(reply.status)) {
      closeBox();
      closes(reply);
      return;
    }
    const { code, error, url } = reply.body;
    sendBox.over = Boolean(code) && !ANOTHER_TRY.includes(code);
    // Escape pressed twice closes it whatever the page says, and then nobody would read this.
    showBox();
    if (code) sayInBox(error, url);
    else if (reply.status === 429) sayInBox(say(T.sendTooMany, { n: N.minutes(Math.max(1, Math.ceil((reply.wait || 60) / 60))) }));
    else sayInBox(say(T.sendFailed, { kept: note.trim() ? T.keptBoth : T.keptHere }));
    sendButton();
  }

  /* Signed out while the box was open: nothing was sent. The box says so, says what is kept and
     leads to the sign-in. The timetable is saved with the plan; the note is kept in this tab and is
     there again with the box after signing in (comeBack). */
  const KEPT = `stp-note:${DRAFT}`;
  function keepNote(note) {
    try {
      window.sessionStorage.setItem(KEPT, JSON.stringify({ option: sendBox.option.key, note }));
      return true;
    } catch {
      return false;
    }
  }
  function keptNote() {
    try {
      const kept = JSON.parse(window.sessionStorage.getItem(KEPT));
      window.sessionStorage.removeItem(KEPT);
      return kept;
    } catch {
      return null;
    }
  }
  function unsent(note) {
    const noteKept = keepNote(note) && Boolean(note.trim());
    const line = (words) => el('li', '', sign('check', 16), el('span', '', words));
    $('stpSendTitle').textContent = T.nothingSent;
    fill($('stpUnsent'), el('p', '', sign('warning', 16), el('span', '', T.sessionOver)),
      el('ul', 'stp-sure', line(T.timetableSaved), noteKept ? line(T.noteSaved) : null));
    $('stpSend').dataset.face = 'unsent';
    $('stpUnsent').hidden = false;
    $('stpSignIn').hidden = false;
    showBox();
    $('stpSignIn').focus({ preventScroll: true });
  }
  /* Back from the sign-in: the box as it was. The student still presses Send. */
  function comeBack() {
    const kept = $('stpSend') ? keptNote() : null;
    if (!kept) return;
    $('stpSendNote').value = kept.note || '';
    const at = options().findIndex((option) => option.key === kept.option);
    if (at < 0 || !maySend()) return;
    S.tab = at;
    S.folded = true;
    render();
    openSend(options()[at]);
  }

  /* The week as it is now: beside the courses on a computer, and folded away under them anywhere
     else, until it is asked for. */
  function weekNow() {
    const week = el('div', 'stp-drawn', weekOf(null));
    week.id = 'stpWeek';
    const fold = button('stp-fold stp-now', 'week', null, () => { S.week = !S.week; fit(); });
    fold.setAttribute('aria-controls', week.id);
    return [fold, week];
  }
  function showWeek() {
    const week = $('stpWeek');
    if (!week) return;
    const fold = week.previousElementSibling;
    fold.hidden = beside();
    week.hidden = !fold.hidden && !S.week;
    fold.setAttribute('aria-expanded', String(S.week));
    const words = S.week ? T.hideWeek : T.seeWeek;
    fill(fold, sign('chevron-forward', 14), el('span', '', words[kind()] || words.REGISTERED));
  }

  function renderPane() {
    const pane = $('stpPane');
    if (!comparing()) {
      pane.removeAttribute('role');
      pane.removeAttribute('aria-labelledby');
      keepFocus(() => fill(pane, plan().held.length ? weekNow() : null));
      return;
    }
    const option = options()[S.tab] || null;
    pane.setAttribute('role', 'tabpanel');
    pane.setAttribute('aria-labelledby', `stpTab-${option ? S.tab : HELD}`);
    keepFocus(() => fill(pane,
      option ? sendNotes(option) : null,
      el('div', 'stp-two', el('div', 'stp-drawn', weekOf(option)), side(option))));
  }

  /* Why there is no timetable to show, when one was asked for. */
  function outcome() {
    const { draft, unplaced } = S.data;
    if (draft.is_stale) return T.stale;
    if (!draft.has_current_generation || options().length) return '';
    return (unplaced || []).length ? T.nothingFits : T.onlyThisFits;
  }

  /* What a build could not do, course by course. */
  function renderOutcome() {
    const unplaced = S.data.unplaced || [];
    const lines = unplaced.map((course) => {
      const { course_code: code, why, ways } = course;
      const refused = refusalOf(code);
      const reason = refused ? whyRefused(refused) : reasonFor(T.whyNone, why, code);
      // The advice is for when there is nothing better to say. That no change helps is so of the
      // section the student chose for the course, and another one may do.
      const known = Array.isArray(ways) && (ways.length > 0 || !pinOf(code));
      const advice = refused || known ? null : reasonFor(T.advice, why, code);
      return el('div', 'stp-case', el('p', 'stp-why', say(T.inNone, { c: ltr(code) }), ' ', reason || T.whyNone.together, advice ? [' ', advice] : null),
        waysIn('above', code, ways), refused ? null : seatWays('above', course, why), needLink(code));
    });
    const box = $('stpOutcome');
    const message = outcome();
    // With kept sections in the way, letting them all change may do what no single change does.
    const inTheWay = !unplaced.length || unplaced.some((course) => !refusalOf(course.course_code) && ['clash', 'full', 'together'].includes(course.why));
    const wider = !options().length && Boolean(message) && !S.data.draft.is_stale && mode() === 'keep' && inTheWay;
    // An expected week that cannot be asked for as it is: which course of it, and why.
    const shut = !message && !lines.length && !comparing() && expectedStands() ? expectedShut() : [];
    const seats = seatsWords(unplaced, unplaced.some((course) => ABOUT_SEATS.includes(course.why)));
    const title = shut.length ? T.expectedBar : message;
    box.hidden = !title && !lines.length;
    fill(box, box.hidden ? null : [sign('warning', 18),
      el('div', '', title ? el('p', '', el('strong', '', title)) : null, lines, shut,
        wider ? el('div', 'stp-way stp-wide', el('p', '', T.widerNone), widerButton('none')) : null,
        seats ? el('p', 'stp-seats', seats) : null)]);
  }

  function renderTimetables() {
    const found = options().length;
    if (found) $('stpTimetablesTitle').textContent = N.fit(found).replace(/\.$/, '');
    renderOutcome();
    showTab();
  }

  function render() {
    if (S.tab !== HELD && S.tab >= options().length) S.tab = 0;
    keepFocus(() => {
      renderRequest();
      renderSteps();
      renderCourses();
      renderTimetables();
    });
  }

  // ── what the student does ──────────────────────────────────────────────

  function focusKey(key) {
    const node = [...root.querySelectorAll('[data-key]')].find((item) => item.dataset.key === key);
    if (node) node.focus({ preventScroll: true });
    return Boolean(node);
  }

  /* Redrawing a list must not take the keyboard away from what is still on it. */
  function keepFocus(draw) {
    const active = document.activeElement;
    const key = active && root.contains(active) ? active.dataset.key : '';
    draw();
    if (key && document.activeElement !== active) focusKey(key);
  }

  /* A course that leaves a list hands the keyboard to its neighbour there. */
  function andStayIn(listId, act) {
    const buttons = () => [...$(listId).querySelectorAll('.stp-add, .stp-any, .stp-x')];
    const at = buttons().indexOf(document.activeElement);
    act();
    if (at < 0) return;
    const left = buttons();
    (left[Math.min(at, left.length - 1)] || $('stpCoursesTitle')).focus({ preventScroll: true });
  }

  function add(code) {
    andStayIn('stpAvailable', () => {
      S.added.push(code);
      changed(say(T.addedToPlan, { c: code }));
    });
  }

  function remove(code) {
    andStayIn('stpPlan', () => {
      S.added = S.added.filter((item) => item !== code);
      delete S.pins[code];
      changed(say(T.removedFromPlan, { c: code }));
    });
  }

  function drop(code) {
    S.before[code] = choiceOf(code);
    S.choice[code] = 'drop';
    delete S.pins[code];
    changed(say(T.dropAsked, { c: code }));
    focusKey(`keep:${code}`);
  }

  function undoDrop(code) {
    // As it was: a course that was to keep its section is never let loose by the way.
    S.choice[code] = S.before[code] === 'any' && sectionChoices(code).length ? 'any' : 'keep';
    delete S.before[code];
    changed(say(T.dropUndone, { c: code }));
    focusKey(`drop:${code}`);
  }

  /* What a course may take from now on: one section by its id, "any", or "keep" for a held one. */
  function fixSection(code, value) {
    if (typeof value === 'number') S.pins[code] = value; else delete S.pins[code];
    if (heldOf(code)) S.choice[code] = typeof value === 'number' ? 'pin' : value;
  }

  function pickSection(code, value) {
    const before = chosenSection(code);
    // Whoever is choosing goes on choosing: the choosers stay, whatever this choice was.
    S.each = true;
    if (value !== before) {
      fixSection(code, value);
      const label = sectionChoices(code).find((item) => item.value === value).label;
      changed(say(T.sectionSet, { c: code, s: plain(label) }));
    } else closeMenu(false);
    focusKey(`section:${code}`);
  }

  /* Fix each course of a way to its section, as choosing it in the plan does, and ask again. The
     change may let in another course as well as this one, and not both. */
  function tryWay(code, way) {
    if (S.busy || S.ended) return;
    const done = way.changes.map((change) => {
      fixSection(change.course_code, change.section_id);
      return plain(say(T.sectionSet, { c: change.course_code, s: plain(say(T.only, { s: change.section || '—' })) }));
    }).join(' ');
    changed(done);
    // The button went with the old timetables: the keyboard waits on the one that makes the new.
    $('stpShow').focus({ preventScroll: true });
    S.triedFor = code;
    // The line for a screen reader is about to say that timetables are being made.
    tell(done, 'info');
    showTimetables();
  }

  function reset() {
    S.added = [];
    S.pins = {};
    S.choice = {};
    S.before = {};
    S.each = false;
    changed(T.planReset);
    $('stpCoursesTitle').focus({ preventScroll: true });
  }

  $('stpShow').addEventListener('click', showTimetables);
  $('stpReset').addEventListener('click', reset);
  $('stpAsIs').addEventListener('click', askAsItIs);
  $('stpResetHere').addEventListener('click', reset);
  $('stpBack').addEventListener('click', () => goTo(false));
  $('stpStepCourses').addEventListener('click', () => goTo(false));
  $('stpStepTimetables').addEventListener('click', () => { if (options().length) goTo(true); });
  for (const input of $('stpAsk').querySelectorAll('input')) {
    input.addEventListener('change', () => { if (!S.busy) setMode(input.checked ? input.value : 'any'); });
    input.addEventListener('keydown', onAskKey);
  }
  $('stpBlockedToggle').addEventListener('click', () => {
    S.showBlocked = !S.showBlocked;
    renderAvailable();
    // They unfold at the end of what is on screen: the first few are seen without looking for them.
    const { children } = $('stpBlocked');
    intoSight(children[Math.min(3, children.length) - 1]);
  });
  $('stpTabs').addEventListener('keydown', onTabKey);
  if ($('stpSend')) {
    sendBox.words = $('stpSendGo').querySelector('span').textContent;
    $('stpSendForm').addEventListener('submit', (event) => { event.preventDefault(); sendIt(); });
    $('stpSendClose').addEventListener('click', closeBox);
    $('stpSendCancel').addEventListener('click', closeBox);
    $('stpSend').addEventListener('cancel', (event) => { if (sendBox.busy) event.preventDefault(); });
    $('stpSend').addEventListener('close', () => { renderSteps(); if (sendBox.over && !S.ended) load(); });
  }
  document.addEventListener('click', (event) => {
    if (S.open && !(event.target.closest && event.target.closest('.stp-popw'))) closeMenu(false);
  });
  document.addEventListener('keydown', (event) => {
    if (S.open && event.key === 'Escape') closeMenu(true);
    if (S.open && event.key === 'Tab') closeMenu(true);
  });
  // Leaving the page a second after a choice must not lose the choice.
  window.addEventListener('pagehide', () => {
    if (S.data && !S.ended && S.saved !== S.edits) post('edit/', edits(), true);
  });
  // Coming back with the browser's Back button shows a kept copy of the page: read the plan again.
  window.addEventListener('pageshow', (event) => {
    if (!event.persisted) return;
    // The box was left open by the timetable that went.
    if ($('stpSend')) { Object.assign(sendBox, { busy: false, over: false }); closeBox(); }
    load();
  });

  // The window changes, and the letters the page is waiting for come: both change what fits.
  if (window.ResizeObserver) {
    const sizes = new ResizeObserver(fit);
    [root, $('stpNotice'), $('stpRequest'), $('stpOutcome')].forEach((node) => sizes.observe(node));
  }
  if (document.fonts) document.fonts.ready.then(fit);
  // What the student unfolds can be more than its list has room for.
  root.addEventListener('toggle', reachAll, true);

  load();
})();
