/* Student academic adviser — durable conversations.

   The server is the only source of truth. The previous version kept its own
   history array and rendered from that, so a reload lost the conversation and the
   screen could disagree with what was stored. Everything rendered here comes from
   an API response, and every API response is serialised from the database rows.

   Identity is never sent: the endpoints resolve the student from the session and
   filter on it in the same query.
*/
(function () {
  const cfg = window.__STUDENT_ADVISOR__ || {};
  const AR = !!cfg.isArabic;

  const formEl = document.getElementById('saForm');
  const questionEl = document.getElementById('saQuestion');
  const messagesEl = document.getElementById('saMessages');
  const sendBtn = document.getElementById('saSend');
  const convListEl = document.getElementById('saConvList');
  const convEmptyEl = document.getElementById('saConvEmpty');
  const newChatBtn = document.getElementById('saNewChat');
  const emptyStateEl = document.getElementById('saEmptyState');
  const statusEl = document.getElementById('saStatus');
  const composerErrorEl = document.getElementById('saComposerError');
  const layoutEl = document.getElementById('saAdvisorLayout');
  const historyDrawerEl = document.getElementById('saConversationDrawer');
  const historyToggleBtn = document.getElementById('saHistoryToggle');
  const historyCloseBtn = document.getElementById('saHistoryClose');
  const historyBackdropBtn = document.getElementById('saHistoryBackdrop');
  const threadTitleEl = document.getElementById('saThreadTitle');
  const jumpLatestBtn = document.getElementById('saJumpLatest');
  const askAdvisorBtn = document.getElementById('saAskAdvisor');
  if (!formEl || !questionEl || !messagesEl || !sendBtn || !convListEl) return;

  const newConversationTitle = newChatBtn
    ? ((newChatBtn.querySelector('span:last-child') || newChatBtn).textContent || '').trim()
    : '';

  const T = {
    thinking:  AR ? 'جارٍ مراجعة سجلك الأكاديمي واللوائح ذات الصلة…' : 'Reviewing your academic record and relevant rules…',
    failed:    AR ? 'لم نتمكّن من إعداد الإجابة.' : 'We could not complete the answer.',
    interrupted: AR ? 'توقّف إعداد الإجابة قبل اكتمالها.' : 'Answer preparation stopped before it finished.',
    abstained: AR ? 'لا تتوفر معلومات موثوقة كافية للإجابة عن هذا السؤال.' : 'There is not enough verified information to answer.',
    escalated: AR ? 'تحتاج هذه الحالة إلى مراجعة المرشد الأكاديمي.' : 'An academic advisor has to review this.',
    retry:     AR ? 'إعادة المحاولة' : 'Retry',
    retryAnswer: AR ? 'إعادة محاولة إعداد الإجابة' : 'Retry preparing the answer',
    source:    AR ? 'المصدر' : 'Source',
    sources:   AR ? 'المصادر' : 'Sources',
    policyId:  AR ? 'رمز القاعدة الأكاديمية' : 'Policy ID',
    policyIds: AR ? 'رموز القواعد الأكاديمية' : 'Policy IDs',
    effective: AR ? 'فترة سريان اللائحة' : 'Effective period',
    approved:  AR ? 'المصدر معتمد' : 'Source status: approved',
    helpful:   AR ? 'هل كانت هذه الإجابة مفيدة؟' : 'Was this answer helpful?',
    helpfulShort: AR ? 'إجابة مفيدة؟' : 'Helpful?',
    yes:       AR ? 'نعم' : 'Yes',
    no:        AR ? 'لا' : 'No',
    thanks:    AR ? 'شكرًا لملاحظتك.' : 'Thank you for the feedback.',
    page:      AR ? 'ص' : 'p.',
    untitled:  AR ? 'جلسة بلا عنوان' : 'Untitled session',
    today:     AR ? 'اليوم' : 'Today',
    yesterday: AR ? 'أمس' : 'Yesterday',
    loadFail:  AR ? 'تعذّر تحميل الجلسة.' : 'Could not load the session.',
    listFail:  AR ? 'تعذّر تحميل جلساتك السابقة.' : 'Could not load your previous sessions.',
    tryAgain:  AR ? 'أعد المحاولة' : 'Try again',
    signedOut: AR ? 'انتهت جلستك. سجّل الدخول من جديد.' : 'Your session has ended. Please sign in again.',
    signIn:    AR ? 'تسجيل الدخول' : 'Sign in',
    me:        AR ? 'أنت:' : 'You:',
    assistant: AR ? 'المساعد:' : 'Assistant:',
    sendFail:  AR ? 'تعذّر إرسال السؤال. أعد المحاولة.' : 'Could not send your question. Please try again.',
    offline:   AR ? 'لا يتوفر اتصال بالشبكة. بقي السؤال في خانة الكتابة؛ أعد المحاولة بعد عودة الاتصال.' : 'No connection. Your question is kept — try again.',
    why:       AR ? 'لماذا لم تكن الإجابة مفيدة؟' : 'Why was the answer not helpful?',
    myPlan:    AR ? 'خطتي' : 'My plan',
    whenGraduate: AR ? 'متى أتخرّج؟' : 'When do I graduate?',
    buildTimetable: AR ? 'إنشاء جدول مقترح' : 'Build a timetable',

    timetableTitle: AR ? 'الجداول المقترحة' : 'Timetable alternatives',
    planningOnly: AR
      ? 'مقترحات للتخطيط فقط؛ لا يُحفظ جدول ولا يُسجَّل مقرر هنا.'
      : 'Planning proposals only: nothing is saved and no course is registered here.',
    currentSections: AR ? 'الشُعب الباقية من الجدول المسجّل فعليًا' : 'Registered sections that stay',
    expectedSections: AR ? 'الشُعب الباقية من الجدول المتوقع' : 'Expected sections that stay',
    plannerOption: AR ? 'الجدول المقترح' : 'Planner option',
    creditHours: AR ? 'الساعات المعتمدة' : 'Credit hours',
    creditCeiling: AR
      ? 'الحد الأعلى للساعات المعتمدة للجدول'
      : 'Timetable credit ceiling',
    exactCreditTarget: AR
      ? 'المجموع الدقيق المطلوب لساعات الجدول'
      : 'Exact timetable credit target',
    creditHourUnit: AR ? 'ساعة معتمدة' : 'credit hours',
    courseCoverage: AR ? 'المقررات المدرجة' : 'Courses placed',
    courses: AR ? 'مقررات الجدول' : 'Courses',
    addedCourses: AR ? 'المقررات المضافة' : 'Added courses',
    isAdded: AR ? 'مضاف' : 'added',
    asRegistered: AR ? 'كما هو مسجّل' : 'as registered now',
    asExpected: AR ? 'كما هو متوقع' : 'as expected now',
    noTimes: AR ? 'بلا مواعيد' : 'no class times',
    enforcedConstraints: AR ? 'الشروط المطلوب مراعاتها عند إنشاء الجدول' : 'Requested timetable constraints',
    mustTake: AR ? 'مقرر طُلب إدراجه في كل جدول مقترح' : 'Must take',
    pinnedSection: AR ? 'الشعبة المحدّدة' : 'Pinned section',
    constraintProblems: AR ? 'تعذّر إنشاء جدول يحقق الشروط المطلوبة' : 'Requested constraints could not be satisfied',
    noValidConstrainedOption: AR
      ? 'لا يتوفر جدول يحقق جميع الشروط. لم يُعرض الجدول الجزئي على أنه خيار صالح؛ عدّل الشروط ثم أعد المحاولة.'
      : 'No partial timetable is presented as valid. Adjust the requested constraint and try again.',
    targetExceedsMaximum: AR
      ? 'المجموع الدقيق المطلوب يتجاوز الحد الأعلى الفعّال، ولم يُخفّض الهدف تلقائيًا.'
      : 'The exact requested total exceeds the effective credit ceiling; the target was not reduced automatically.',
    retainedExceedsTarget: AR
      ? 'ساعات الجدول المحتفَظ بها تتجاوز الهدف الدقيق، ووضع البناء حول الجدول الحالي لا يحذف مقرراته.'
      : 'The retained timetable already exceeds the exact target, and around-current mode does not remove retained courses.',
    noExactTargetOption: AR
      ? 'لم يجد البحث المحدود A1–C3 جدولًا يساوي مجموع الساعات الدقيق، ولم يُعرض جدول أقل ساعات على أنه يحقق الهدف.'
      : 'The bounded A1–C3 search did not find a timetable at the exact credit total; a lower-credit timetable is not shown as fulfillment.',
    unplaced: AR ? 'مقررات لم تُدرج في هذا الجدول المقترح' : 'Not placed in this option',
    noAdditions: AR ? 'لا توجد مقررات جديدة في هذا الجدول المقترح.' : 'This option has no additions.',
    noAdditionalCourses: AR
      ? 'أُبقي الجدول المسجّل فعليًا كما هو؛ فلا توجد مقررات إضافية طلبتها أو اقترحها النظام لإنشاء جدول مقترح آخر.'
      : 'Your current timetable is retained; there is no requested or recommended additional course to build into a new option.',
    noAdditionalExpectedCourses: AR
      ? 'أُبقي الجدول المتوقع كما هو؛ فلا توجد مقررات إضافية طلبتها أو اقترحها النظام لإنشاء جدول مقترح آخر. الجدول المتوقع ليس تسجيلًا فعليًا.'
      : 'Your expected timetable is retained; there is no requested or recommended additional course to build into a new option. This plan is not actual registration.',
    replaceCourse: AR ? 'استبدال' : 'Replace',
    replaceWith: AR ? 'بالمقرر' : 'with',
    outsidePlanReplacement: AR
      ? 'تنبيه: المقرر البديل غير مدرج في الخطة الدراسية المحفوظة في النظام؛ تحقّق عبر بوابة الجامعة من كيفية احتسابه ضمن متطلبات الخطة.'
      : 'Caution: the replacement course is outside your recorded study plan; verify how it will count in the university portal.',

    graduationMapTitle: AR ? 'المسار التقديري حتى إكمال الخطة الدراسية' : 'Scenario path to plan completion',
    graduationMapComplete: AR
      ? 'تقدير إرشادي يشمل جميع متطلبات الخطة، وليس موعدًا رسميًا للتخرج.'
      : 'A planning estimate that reaches every plan requirement, not an official graduation date.',
    graduationMapIncomplete: AR
      ? 'يشمل ما أمكن ترتيبه فقط، ويتوقف عند المتطلبات التي تعذّر حسمها؛ وليس موعدًا نهائيًا للتخرج.'
      : 'Holds only what could be scheduled and stops at the unresolved requirements; it is not a final graduation date.',
    graduationReadOnly: AR
      ? 'لا يغيّر جدولك، ولا يسجّل مقررات في بوابة الجامعة.'
      : 'It does not change your timetable or register courses in the university portal.',
    scenarioTerms: AR ? 'حسب الفصول التقديرية' : 'By scenario term',
    prerequisiteChain: AR ? 'حسب سلسلة المتطلبات السابقة' : 'By prerequisite chain',
    completedBefore: AR ? 'مجتاز سابقًا' : 'Passed before',
    registeredBaseline: AR ? 'الجدول المسجّل' : 'Registered timetable',
    recommendedBaseline: AR ? 'المقررات الموصى بها' : 'Recommended courses',
    optimizedBaseline: AR ? 'العروض المحسّنة' : 'Optimized current offerings',
    assumedBaseline: AR ? 'يُفترض اجتيازه' : 'Assumed passed',
    projectedCourse: AR ? 'مُدرج في فصل تقديري' : 'Planned in scenario',
    unresolvedCourse: AR ? 'تعذّر تحديد فصل مناسب له' : 'Unresolved',
    unresolvedRequirements: AR ? 'متطلبات تعذّر إدراجها' : 'Unresolved requirements',
    missingPrerequisites: AR ? 'متطلبات سابقة غير مستوفاة' : 'Missing prerequisites',
    creditGate: AR ? 'شرط الساعات المعتمدة' : 'Credit requirement',
    removed: AR ? 'المقررات المفترض حذفها' : 'Assumed removed',
    noncompletion: AR
      ? 'المقررات المفترض عدم اجتيازها بعد هذا الفصل'
      : 'Assumed not completed after this term',
    added: AR ? 'المقررات المفترض إضافتها' : 'Assumed added',
    maximumPerTerm: AR ? 'الحد الأعلى للساعات المعتمدة في كل فصل' : 'Most credit hours per term',
    waitingTerm: AR ? 'لا توجد مقررات مدرجة في هذا الفصل التقديري' : 'no planned courses',
    openFullMap: AR ? 'الخريطة كاملة' : 'Full map',
    closeFullMap: AR ? 'إغلاق' : 'Close',

    askHuman:  AR ? 'إحالة السؤال إلى مرشدي' : 'Ask my advisor',
    sendCase:  AR ? 'إرسال الحالة إلى مرشدي' : 'Send this case to my advisor',
    /* "may need" — never "has been approved" or "an advisor is looking at it".
       Nothing has been agreed at the point this is shown. */
    mayNeed:   AR ? 'قد تحتاج هذه الحالة إلى مراجعة المرشد الأكاديمي.'
                  : 'This case may need review by an academic advisor.',
    willSend:  AR ? 'ستُرسل المعلومات الآتية إلى المرشد الأكاديمي:' : 'What will be sent:',
    wontSend:  AR ? 'لن تُرسل جلسات الإرشاد الأخرى ولا السجلات الداخلية للنظام.'
                  : 'Your other sessions and the system’s internal records will not be sent.',
    noteAsk:   AR ? 'توضيح للمرشد الأكاديمي' : 'A note for the advisor',
    optional:  AR ? 'اختياري' : 'optional',
    confirm:   AR ? 'إرسال' : 'Send',
    cancel:    AR ? 'إلغاء' : 'Cancel',
    caseSent:  AR ? 'أُرسلت الحالة إلى المرشد الأكاديمي' : 'Sent to an academic advisor',
    caseRef:   AR ? 'رقم الحالة' : 'Case number',
    caseState: AR ? 'الحالة' : 'Status',
    caseWhen:  AR ? 'تاريخ الإرسال' : 'Submitted',
    caseFail:  AR ? 'تعذّر إرسال الحالة. لم يتغيّر شيء في الجلسة.'
                  : 'Could not send the case. Nothing in the session changed.',
    adviserReply: AR ? 'رد المرشد الأكاديمي' : 'The advisor’s reply',
  };

  /* CATEGORIES, not values. The student already has every one of these in front of
     them in this conversation; what they need before pressing the button is to
     know the boundary of what leaves it. Listing the actual content again would
     also mean rendering the stored evidence into the page, which is the one thing
     this screen must not do. */
  const SHARED_ITEMS = AR
      ? [
        'سؤالك',
        'إجابة المساعد الافتراضي',
        'حالة الإجابة وسبب الإحالة',
        'المصادر المعروضة مع الإجابة',
        'المعلومات التي حُدّدت على أنها ناقصة، إن وجدت',
      ]
    : [
        'your question',
        'the assistant’s answer',
        'the answer’s status and why it is being referred',
        'the sources shown with the answer',
        'any recorded missing information',
      ];

  const REASONS = [
    ['answer_incorrect',            AR ? 'الإجابة غير صحيحة'     : 'The answer is incorrect'],
    ['did_not_understand_question', AR ? 'الإجابة لا تتناول سؤالي' : 'It misunderstood my question'],
    ['information_outdated',        AR ? 'المعلومات الواردة غير محدّثة' : 'The information is outdated'],
    ['missing_details',             AR ? 'الإجابة لا تتضمن التفاصيل الكافية' : 'The answer is incomplete'],
    ['citation_not_helpful',        AR ? 'المصدر لا يدعم الإجابة بوضوح' : 'The source is not helpful'],
    ['needed_human_adviser',        AR ? 'أفضّل مراجعة مرشد أكاديمي' : 'I need a human advisor'],
  ];

  /* Statuses that carry a real answer beneath them. */
  const ANSWERED = ['COMPLETED', 'ABSTAINED', 'ESCALATED'];

  let currentId = null;
  let busy = false;
  let activeExpandedMapCloser = null;
  /* Keyed BY TURN, not one slot for the page. One slot breaks as soon as two
     questions fail: the second overwrites the key, so retrying the FIRST sends the
     second's key with the first's text. The server correctly refuses that as a
     reused key carrying a different question, Retry appears to do nothing, and the
     next click mints a fresh key and stores the question twice. */
  const retryKeys = new Map();

  function turnKey(id) {
    let key = retryKeys.get(id);
    if (!key) { key = newKey(); retryKeys.set(id, key); }
    return key;
  }

  function csrf() {
    const el = formEl.querySelector('[name=csrfmiddlewaretoken]');
    if (el) return el.value;
    const m = document.cookie.match(/(?:^|;\s*)csrftoken=([^;]+)/);
    return m ? decodeURIComponent(m[1]) : '';
  }

  function withId(template, token, value) {
    return template.replace(token, encodeURIComponent(value));
  }

  /* Never throws. `fetch` REJECTS on a dropped connection rather than resolving,
     so an unguarded await propagates out of send() and skips the line that
     re-enables the composer — one Wi-Fi blip and the student is locked out of their
     own screen, with no error, until they think to reload.

     A null body counts as failure however good the status looks: when the session
     expires, `login_required` answers these JSON endpoints with a 302 to an HTML
     login page, fetch follows it, and a successful-looking 200 arrives carrying no
     JSON at all — which used to clear the composer and discard the question. */
  async function api(path, options) {
    try {
      const res = await fetch(path, Object.assign({
        headers: { 'Content-Type': 'application/json', 'X-CSRFToken': csrf() },
        credentials: 'same-origin',
      }, options || {}));
      let body = null;
      try { body = await res.json(); } catch (e) { body = null; }
      /* Retry-After is the only thing that makes a 429 actionable. Without it the
         screen tells the student to try again, which is precisely the one thing
         that cannot work yet. */
      const after = Number(res.headers.get('Retry-After') || (body && body.retry_after) || 0);
      return { ok: res.ok && body !== null, status: res.status, body: body, retryAfter: after,
        redirected: res.redirected };
    } catch (e) {
      return { ok: false, status: 0, body: null };
    }
  }

  function el(tag, className, text) {
    const node = document.createElement(tag);
    if (className) node.className = className;
    if (text != null) node.textContent = text;
    return node;
  }

  function labelledValue(label, value) {
    return AR ? label + ': \u2066' + String(value) + '\u2069' : label + ': ' + String(value);
  }

  /* An icon of the site's own set (icons.js), or nothing where the page does not load it: the
     picture the Telegram channel sends is drawn with this script alone. */
  function icon(name, size) {
    if (!window.uiIcon) return null;
    const host = document.createElement('span');
    host.innerHTML = safeHtml`${window.uiIcon(name, size || 16)}`;
    return host.firstElementChild;
  }

  /* A button (or, with an address, a link) of the shared kind: an icon, then its words. */
  function action(className, iconName, words, href) {
    const node = document.createElement(href ? 'a' : 'button');
    node.className = 'btn ' + className;
    if (href) node.href = href;
    else node.type = 'button';
    const drawing = iconName ? icon(iconName, 15) : null;
    if (drawing) node.appendChild(drawing);
    node.appendChild(el('span', null, words));
    return node;
  }

  /* A term as every page writes it, from the "1448/2" an answer carries. */
  function termName(value) {
    const at = /^\s*(\d+)\/(\d+)\s*$/.exec(String(value || ''));
    if (!at) return String(value || '');
    return AR ? 'الفصل ' + at[2] + '، ' + at[1] : 'Term ' + at[2] + ', ' + at[1];
  }

  /* The name of a course as the pages write it (shared-utils.js), where that is loaded. */
  function readableName(name) {
    return typeof window.courseDisplayName === 'function'
      ? window.courseDisplayName(name) : String(name || '');
  }

  function mediaQuery(query) {
    return window.matchMedia ? window.matchMedia(query) : { matches: false, addEventListener: function () {} };
  }

  /* The sessions stand beside the open one. Where the window has no room for both they are a
     drawer, which the button in the page's bar opens (page-student-advisor.css has the same width). */
  const drawerView = mediaQuery('(max-width: 1024px)');

  function setHistoryOpen(open, restoreFocus) {
    if (!layoutEl || !historyDrawerEl || !historyToggleBtn) return;
    const drawer = drawerView.matches;
    const shown = drawer && !!open;
    layoutEl.classList.toggle('history-open', shown);
    if (drawer) historyDrawerEl.setAttribute('aria-hidden', String(!shown));
    else historyDrawerEl.removeAttribute('aria-hidden');
    historyToggleBtn.setAttribute('aria-expanded', String(shown));
    if (shown && historyCloseBtn) historyCloseBtn.focus();
    if (drawer && !shown && restoreFocus) historyToggleBtn.focus();
  }

  setHistoryOpen(false, false);
  drawerView.addEventListener('change', function () { setHistoryOpen(false, false); });

  if (historyToggleBtn) {
    historyToggleBtn.addEventListener('click', function () {
      setHistoryOpen(historyToggleBtn.getAttribute('aria-expanded') !== 'true', false);
    });
  }
  if (historyCloseBtn) historyCloseBtn.addEventListener('click', function () { setHistoryOpen(false, true); });
  if (historyBackdropBtn) historyBackdropBtn.addEventListener('click', function () { setHistoryOpen(false, true); });
  document.addEventListener('keydown', function (event) {
    if (event.key === 'Escape' && activeExpandedMapCloser) {
      activeExpandedMapCloser();
      return;
    }
    if (event.key === 'Escape' && layoutEl && layoutEl.classList.contains('history-open')) {
      setHistoryOpen(false, true);
    }
  });

  /* A compact one-line composer that grows only when the question needs it. The
     cap prevents a long draft from shrinking the conversation into a sliver; the
     least height is the style sheet's. */
  function resizeComposer() {
    questionEl.style.height = 'auto';
    const edges = questionEl.offsetHeight - questionEl.clientHeight;
    questionEl.style.height = Math.min(questionEl.scrollHeight + edges, 144) + 'px';
  }

  /* A phone has room for the first words of the hint only. */
  const narrowView = mediaQuery('(max-width: 560px)');
  const longHint = questionEl.placeholder;
  function fitHint() {
    const short = questionEl.dataset.shortPlaceholder;
    if (short) questionEl.placeholder = narrowView.matches ? short : longHint;
  }
  fitHint();
  narrowView.addEventListener('change', fitHint);

  questionEl.addEventListener('input', resizeComposer);
  questionEl.addEventListener('keydown', function (event) {
    if (event.key !== 'Enter' || event.shiftKey || event.isComposing) return;
    event.preventDefault();
    if (!sendBtn.disabled) formEl.requestSubmit(sendBtn);
  });
  resizeComposer();

  /* On a large window the page frame gives the conversation the height that is left
     (content_fill). On a small one it is measured here: what the visible part of the
     window leaves between the page's bar and the tab bar of a phone. The visual
     viewport matters there: it shrinks when the software keyboard opens, while 100vh
     does not reliably do so, and the composer has to stand on the keyboard. */
  let workspaceResizeFrame = null;
  function fitWorkspaceToViewport() {
    workspaceResizeFrame = null;
    if (!layoutEl) return;
    const viewport = window.visualViewport;
    const viewportTop = viewport ? viewport.offsetTop : 0;
    const viewportBottom = viewport
      ? viewport.offsetTop + viewport.height
      : window.innerHeight;
    const layoutTop = Math.max(layoutEl.getBoundingClientRect().top, viewportTop);
    const tabs = document.getElementById('tabBar');
    const tabsTop = tabs && tabs.getClientRects().length
      ? tabs.getBoundingClientRect().top : Infinity;
    const available = Math.floor(Math.min(viewportBottom, tabsTop) - layoutTop);
    layoutEl.style.setProperty('--sa-workspace-height', Math.max(240, available) + 'px');
  }
  function scheduleWorkspaceFit() {
    if (workspaceResizeFrame !== null) cancelAnimationFrame(workspaceResizeFrame);
    workspaceResizeFrame = requestAnimationFrame(fitWorkspaceToViewport);
  }
  window.addEventListener('resize', scheduleWorkspaceFit, { passive: true });
  if (window.visualViewport) {
    window.visualViewport.addEventListener('resize', scheduleWorkspaceFit, { passive: true });
    window.visualViewport.addEventListener('scroll', scheduleWorkspaceFit, { passive: true });
  }
  scheduleWorkspaceFit();

  function syncJumpLatest() {
    if (!jumpLatestBtn) return;
    const remaining = messagesEl.scrollHeight - messagesEl.clientHeight - messagesEl.scrollTop;
    jumpLatestBtn.hidden = remaining < 120;
  }

  function scrollToLatest() {
    messagesEl.scrollTop = messagesEl.scrollHeight;
    syncJumpLatest();
  }

  messagesEl.addEventListener('scroll', syncJumpLatest, { passive: true });
  if (jumpLatestBtn) jumpLatestBtn.addEventListener('click', scrollToLatest);

  /* ── direction ───────────────────────────────────────────────────
     Two separate bidi defects lived on this screen, and both of them changed
     what the student read rather than merely how it looked.

     **The direction of a block.** `dir="auto"` was set per <p> and per <li>, so
     ONE answer could resolve to two directions: an item opening with a course
     code — «AI221 — الشعبة M1» — takes its direction from that first strong
     character and computes LTR, while its Arabic siblings compute RTL. The list
     then splits across both edges of the bubble and the odd item's marker is
     painted on the far side, outside `padding-inline-start`, 5px beyond the
     bubble's own border.

     An answer is written in ONE language. So the direction is decided ONCE, from
     the whole text, and applied explicitly to the body — descendants inherit it
     and can no longer disagree with each other.

     **The order of a range.** «الشعبة M1 من 09:00-10:15» reached the student as
     «10:15-09:00»: a timetable adviser printing every lecture as ending before
     it starts. This is not a font or an alignment problem, it is UAX#9 working
     exactly as specified. An Arabic letter is class AL, so the digits after it
     resolve to AN (Arabic-Number) rather than EN. Rule W4 fuses an ES hyphen
     into a number only BETWEEN TWO EN — so between two AN runs the hyphen stays
     neutral, resolves to the paragraph's RTL direction by N2, and L2 then
     reverses the two number groups around it.

     `dir="ltr"` on the paragraph does NOT fix it (measured — it changes the
     paragraph level, not the resolved class of the digits). Isolation does: a
     <bdi dir="ltr"> gives the run its own LTR paragraph, where the digits are EN
     and W4 binds the hyphen, and presents the whole run to the surrounding
     Arabic as one neutral unit. The same defect silently affected every credit
     range («19-12 ساعة»), page range and ISO date in an answer. */

  /* Hebrew, Arabic, Syriac, Thaana, NKo, and the Arabic presentation forms.
     U+0600-0605 and U+06DD are AN, not strong; the tashkeel at U+064B-065F are
     NSM; U+060C and U+061F are neutral punctuation. None of them decides a
     direction, so none of them is counted. */
  const RTL_STRONG = /[א-״ؠ-يٮ-ۓەۥۦۮۯۺ-ۿܐ-ݏހ-ޥޱߊ-ߪࡠ-ࡪࢠ-ࢴיִ-ﴽﵐ-ﷻﹰ-ﻼ]/;
  /* Latin, Latin Extended, IPA, Greek/Coptic, Cyrillic, Armenian. Stops at
     U+02AF: the spacing modifiers and the mathematical signs U+00D7 and U+00F7
     that fall inside a naive \u00C0-\u02FF range are ON, not strong — a naive
     range made `textDirection('3 × 4')` answer 'ltr' on the strength of a
     multiplication sign. */
  const LTR_STRONG = /[A-Za-zÀ-ÖØ-öø-ʯͰ-ͳͶ-ͽͿ-ϿЀ-ԯԱ-Ֆա-և]/;

  /* WHICH SCRIPT A SHORT LABEL IS IN — for the nodes the server does not label.

     THE SERVER ALREADY DECIDED THIS FOR EVERY MESSAGE.
     `virtual_advisor._answer_language` picks Arabic or English from the question,
     deterministically, before generation, and pins the model to it with an
     instruction never to switch. The API now ships that decision as
     `message.language`, and `renderBody` takes it. No message's direction is
     guessed here any more.

     That matters because every character rule tried here was wrong on a real
     answer shape. `dir="auto"` takes the FIRST strong character, so an Arabic
     answer opening «AI221 هو المقرر…» computes LTR. A character MAJORITY fails in
     the other direction: Arabic words are short and English course titles are
     long, so «الشرط المسبق هو Introduction to Artificial Intelligence قبل
     التسجيل» is 23 Arabic characters against 36 Latin, and a timetable table is
     almost entirely course codes and clock times. Both are Arabic answers, and
     both lose a count.

     What is left for this function is the handful of nodes with no message behind
     them: a conversation title, a case reference, a citation line. They are short
     labels rather than prose, first-strong is the right rule for them, and the
     interface language is the right tie-break when they hold no strong character
     at all. */
  function textDirection(text) {
    const source = String(text == null ? '' : text);
    for (let i = 0; i < source.length; i += 1) {
      const ch = source.charAt(i);
      if (RTL_STRONG.test(ch)) return 'rtl';
      if (LTR_STRONG.test(ch)) return 'ltr';
    }
    return AR ? 'rtl' : 'ltr';
  }

  /* ── what needs isolating, and what must NOT be ─────────────
     The first version of this fix isolated every run of Latin-or-digits. That is
     a way of REVERSING them, and it shipped the very defect it was written to
     remove.

     UAX#9 BD8/X9: an isolate is replaced by U+FFFC in the enclosing run, and
     U+FFFC is class ON. Splitting one Latin sequence at any character the pattern
     did not treat as an internal separator — `@`, `?`, `&`, `%`, `,` — therefore
     deleted every strong L from the outer paragraph. Those separators had been
     resolving to L by N1, as neutrals between two L runs; with both sides now
     neutral they resolve to R by N2, and L2 lays the pieces out right to left.

     Measured on the real page: «reg@taibahu.edu.sa» reached the student as
     «taibahu.edu.sa@reg» — an address that does not exist, in a sentence telling
     them to write to it. Also every URL with a query string, every `%20` file
     name, and any English clause containing a comma.

     A LATIN LETTER NEVER NEEDED ISOLATING. Rule W7 changes a European number to L
     when the last strong type before it is L, so `AI221`, `Study%20Plan.pdf` and
     `Section 3-4` were always one coherent L island and N1 bound their
     punctuation into it.

     What reorders is a number with no Latin letter in front of it: W2 makes it AN
     when the last strong type is AL, W4 then refuses to bind the hyphen (it fuses
     an ES separator only between two EN), and L2 swaps the groups around it. So
     the rule here is UAX#9's own condition — isolate a digit run when the last
     strong character before it is right-to-left, and leave every other run alone. */
  const DIGIT_RUN = /[0-9](?:[0-9 \t:.\/-]*[0-9])?/g;

  /* Carries the last strong character across a whole block. `inlineInto` hands
     the line over in pieces around `**bold**`, and the bidi paragraph does not
     restart at those boundaries. Seeded with the block's own direction, which is
     what sot resolves to. */
  function strongScanner(dir) {
    return { last: dir === 'rtl' ? 'rtl' : 'ltr' };
  }

  function trackStrong(state, text) {
    for (let i = 0; i < text.length; i += 1) {
      const ch = text.charAt(i);
      if (RTL_STRONG.test(ch)) state.last = 'rtl';
      else if (LTR_STRONG.test(ch)) state.last = 'ltr';
    }
  }

  function appendIsolated(node, text, state) {
    const source = String(text);
    let cursor = 0;
    let match;
    DIGIT_RUN.lastIndex = 0;
    while ((match = DIGIT_RUN.exec(source)) !== null) {
      const before = source.slice(cursor, match.index);
      trackStrong(state, before);
      if (before) node.appendChild(document.createTextNode(before));

      if (state.last === 'rtl') {
        const run = el('bdi', null, match[0]);
        run.setAttribute('dir', 'ltr');
        node.appendChild(run);
      } else {
        /* Preceded by a Latin letter, so W7 already resolved these digits to L.
           Isolating here would turn a working L island into a neutral and hand its
           punctuation to N2 — the defect above, in miniature. */
        node.appendChild(document.createTextNode(match[0]));
      }
      cursor = match.index + match[0].length;
    }
    const tail = source.slice(cursor);
    if (tail) {
      trackStrong(state, tail);
      node.appendChild(document.createTextNode(tail));
    }
    return node;
  }

  /* An early-out for LTR blocks, and DELIBERATELY REDUNDANT: the W7 gate below
     already decides this. In an LTR block sot is `ltr`, so a digit run is only
     isolated when an Arabic letter precedes it — and in an LTR paragraph even that
     does not reorder, because N2 resolves the neutral to L rather than to R. A
     mutant that deletes this guard is therefore EQUIVALENT, and measured to be so
     rather than assumed; it is kept because it says what the rule is for and
     because it skips a per-character scan of every English answer. */
  function appendDirected(node, text, dir, state) {
    if (dir === 'rtl') return appendIsolated(node, text, state || strongScanner(dir));
    node.appendChild(document.createTextNode(String(text)));
    return node;
  }

  /* The one entry point for a SHORT LABEL with no message behind it. Every such
     node on this screen goes through it, so none can be forgotten the way the
     human adviser's reply was. Messages do not use this — they carry the
     language the server pinned. */
  function writeText(node, text) {
    const dir = textDirection(text);
    node.setAttribute('dir', dir);
    return appendDirected(node, text, dir);
  }

  /* ── citations ──────────────────────────────────────────────
     Grouped beneath the answer rather than repeated inline, and built from the
     citation snapshot the API returned — never from a separate lookup, so what is
     shown is what was stored. */
  function renderCitations(citations) {
    if (!citations || !citations.length) return null;

    /* Four rules on one page of one document produced four identical-looking
       lines. What the student needs to check is the REFERENCE, so group by it and
       keep every policy id inside that group's details panel — nothing is hidden,
       it is just no longer repeated. */
    const groups = [];
    const byRef = new Map();
    citations.forEach(function (c) {
      const key = [c.document_title, c.edition, c.page].join('\u0000');
      let g = byRef.get(key);
      if (!g) {
        g = { citation: c, ids: [] };
        byRef.set(key, g);
        groups.push(g);
      }
      if (g.ids.indexOf(c.policy_id) === -1) g.ids.push(c.policy_id);
    });

    /* A reference is one line, and the line itself opens what stands behind it. */
    const box = el('div', 'sa-citations');
    box.appendChild(el('h4', 'sa-citations-title visually-hidden', groups.length > 1 ? T.sources : T.source));

    const list = el('ol', 'sa-citation-list');
    groups.forEach(function (g) {
      const c = g.citation;
      const item = el('li', 'sa-citation');
      const comma = AR ? '، ' : ', ';
      const where = [];
      if (c.edition) where.push((AR ? 'الإصدار ' : 'edition ') + c.edition);
      if (c.page) where.push(T.page + ' ' + c.page);
      const details = el('details', 'sa-citation-details sa-fold');
      const summary = el('summary');
      const drawing = icon('file', 15);
      if (drawing) summary.appendChild(drawing);
      /* The title of a document has the direction of its own words; what stands around it is the
         page's. «ص 24-23» was one of the ranges arriving reversed. */
      const line = el('span', 'sa-citation-text');
      if (c.document_title) line.appendChild(writeText(el('bdi'), c.document_title));
      if (where.length) {
        appendDirected(line, (c.document_title ? comma : '') + where.join(comma), AR ? 'rtl' : 'ltr');
      }
      summary.appendChild(line);
      details.appendChild(summary);

      const dl = el('dl', 'sa-citation-meta');
      dl.appendChild(el('dt', null, g.ids.length > 1 ? T.policyIds : T.policyId));
      g.ids.forEach(function (id) {
        dl.appendChild(el('dd', 'sa-citation-policy-id')).appendChild(ltrNode('bdi', null, id));
      });
      if (c.effective_from || c.effective_to) {
        dl.appendChild(el('dt', null, T.effective));
        /* «2024-09-01 — 2026-08-31» contains no strong-LTR character, so inside an
           Arabic paragraph the bidi algorithm swaps the two dates and the student
           reads the validity period ending before it starts. */
        dl.appendChild(el('dd')).appendChild(
          ltrNode('bdi', null, [c.effective_from, c.effective_to].filter(Boolean).join(' — '))
        );
      }
      details.appendChild(dl);
      details.appendChild(el('p', 'sa-citation-approved', T.approved));
      item.appendChild(details);
      list.appendChild(item);
    });
    box.appendChild(list);
    return box;
  }

  /* ── feedback ───────────────────────────────────────────────── */
  function renderFeedback(message) {
    const wrap = el('div', 'sa-feedback');
    const prompt = el('span', 'sa-feedback-q', T.helpfulShort);
    wrap.appendChild(prompt);

    const yes = el('button', 'btn btn-ghost btn-sm sa-fb-btn', T.yes);
    const no = el('button', 'btn btn-ghost btn-sm sa-fb-btn', T.no);
    yes.type = 'button'; no.type = 'button';
    yes.setAttribute('aria-label', T.helpful + ' — ' + T.yes);
    no.setAttribute('aria-label', T.helpful + ' — ' + T.no);
    /* Without an initial value these are announced as plain buttons, and only
       become toggles after being pressed — so a screen-reader user cannot tell
       beforehand that they carry state, or which one is currently set. */
    yes.setAttribute('aria-pressed', 'false');
    no.setAttribute('aria-pressed', 'false');

    const reasonsBox = el('div', 'sa-fb-reasons');
    reasonsBox.setAttribute('role', 'group');
    reasonsBox.setAttribute('aria-label', T.why);
    reasonsBox.hidden = true;

    function mark(rating) {
      yes.setAttribute('aria-pressed', String(rating === 'HELPFUL'));
      no.setAttribute('aria-pressed', String(rating === 'NOT_HELPFUL'));
      yes.classList.toggle('is-selected', rating === 'HELPFUL');
      no.classList.toggle('is-selected', rating === 'NOT_HELPFUL');
    }

    async function send(rating, reasonCodes) {
      const res = await api(withId(cfg.urls.feedback, 'MESSAGE_ID', message.id), {
        method: 'POST',
        body: JSON.stringify({ rating: rating, reason_codes: reasonCodes || [] }),
      });
      if (res.ok && res.body && res.body.feedback) {
        mark(res.body.feedback.rating);
        prompt.textContent = T.thanks;
      } else {
        prompt.textContent = T.sendFail;
        announce(T.sendFail);
      }
    }

    yes.addEventListener('click', function () {
      reasonsBox.hidden = true;
      /* The server drops the reason codes on a HELPFUL rating, so leaving the chips
         selected would show a state the database does not hold — and the next click
         on one of them would post a set missing it. */
      reasonsBox.querySelectorAll('.sa-fb-reason').forEach(function (b) {
        b.classList.remove('is-selected');
        b.setAttribute('aria-pressed', 'false');
      });
      send('HELPFUL', []);
    });
    no.addEventListener('click', function () { reasonsBox.hidden = false; send('NOT_HELPFUL', []); });

    REASONS.forEach(function (pair) {
      const b = el('button', 'btn btn-outline-secondary btn-sm sa-fb-reason', pair[1]);
      b.type = 'button';
      b.dataset.code = pair[0];
      b.setAttribute('aria-pressed', 'false');
      b.addEventListener('click', function () {
        b.classList.toggle('is-selected');
        b.setAttribute('aria-pressed', String(b.classList.contains('is-selected')));
        if (b.dataset.code === 'needed_human_adviser' && b.classList.contains('is-selected')) {
          /* The chip said what they need; offering the same preview here saves
             them hunting for a second button that means the same thing. */
          const answer = wrap.closest('.va-message');
          const host = answer && answer.querySelector('.sa-escalate');
          if (host) openPreview(message, host);
        }
        const chosen = Array.prototype.slice
          .call(reasonsBox.querySelectorAll('.is-selected'))
          .map(function (n) { return n.dataset.code; });
        send('NOT_HELPFUL', chosen);
      });
      reasonsBox.appendChild(b);
    });

    wrap.appendChild(yes);
    wrap.appendChild(no);
    wrap.appendChild(reasonsBox);

    if (message.feedback) {
      mark(message.feedback.rating);
      if (message.feedback.rating === 'NOT_HELPFUL') {
        reasonsBox.hidden = false;
        /* Compared as data, not spliced into a selector: a stored code containing a
           quote would throw SyntaxError out of renderMessage and blank the thread
           from that message down. */
        const chosen = new Set(message.feedback.reason_codes || []);
        reasonsBox.querySelectorAll('.sa-fb-reason').forEach(function (b) {
          if (!chosen.has(b.dataset.code)) return;
          b.classList.add('is-selected');
          b.setAttribute('aria-pressed', 'true');
        });
      }
    }
    return wrap;
  }


  /* The pages that hold what an answer shows, and go on from it. */
  function renderPlaces(presentation) {
    const places = {
      graduation_scenario: [
        ['grid', T.myPlan, cfg.urls.plan],
        ['graduation', T.whenGraduate, cfg.urls.graduation],
      ],
      timetable_proposals: [['calendar', T.buildTimetable, cfg.urls.timetable]],
    }[presentation && presentation.kind];
    if (!places) return null;
    const row = el('div', 'sa-places');
    places.forEach(function (place) {
      if (place[2]) row.appendChild(action('btn-outline-secondary btn-sm', place[0], place[1], place[2]));
    });
    return row.childNodes.length ? row : null;
  }

  /* ── handing the case to a person ─────────────────────────────
     Available on every completed answer, because being satisfied with a reply is
     not a precondition for wanting a person to look at it. Prominent only when
     the answer itself stopped short. */
  function renderEscalate(message) {
    const wrap = el('div', 'sa-escalate');
    const wanted = message.status === 'ABSTAINED';
    if (wanted) {
      wrap.classList.add('is-prominent');
      wrap.appendChild(el('p', 'sa-escalate-lead', T.mayNeed));
    }
    const button = el(
      'button',
      'btn btn-sm sa-escalate-btn' + (wanted ? ' btn-primary' : ' btn-ghost'),
      wanted ? T.sendCase : T.askHuman
    );
    button.type = 'button';
    button.addEventListener('click', function () { openPreview(message, wrap); });
    wrap.appendChild(button);
    return wrap;
  }

  /* Shown BEFORE anything is sent. */
  function openPreview(message, host) {
    if (host.querySelector('.sa-preview')) return;

    const panel = el('div', 'sa-preview');
    panel.setAttribute('role', 'group');
    panel.setAttribute('aria-label', T.willSend);
    panel.appendChild(el('h4', 'sa-preview-title', T.willSend));

    const list = el('ul', 'sa-preview-list');
    SHARED_ITEMS.forEach(function (item) { list.appendChild(el('li', null, item)); });
    panel.appendChild(list);
    panel.appendChild(el('p', 'sa-preview-limit', T.wontSend));

    const noteId = 'sa-note-' + message.id;
    const label = el('label', 'sa-preview-note-label', T.noteAsk + ' (' + T.optional + ')');
    label.setAttribute('for', noteId);
    const note = el('textarea', 'form-control sa-preview-note');
    note.id = noteId;
    note.rows = 3;
    note.maxLength = 2000;
    panel.appendChild(label);
    panel.appendChild(note);

    const actions = el('div', 'sa-preview-actions');
    const send = el('button', 'btn btn-primary sa-preview-send', T.confirm);
    const cancel = el('button', 'btn btn-outline-secondary sa-preview-cancel', T.cancel);
    send.type = 'button';
    cancel.type = 'button';
    cancel.addEventListener('click', function () {
      panel.remove();
      const opener = host.querySelector('.sa-escalate-btn');
      if (opener) opener.focus();
    });
    send.addEventListener('click', function () {
      send.disabled = true;
      submitCase(message, note.value, panel, host, send);
    });
    actions.appendChild(send);
    actions.appendChild(cancel);
    panel.appendChild(actions);

    host.appendChild(panel);
    note.focus();
  }

  async function submitCase(message, note, panel, host, send) {
    const res = await api(withId(cfg.urls.escalate, 'MESSAGE_ID', message.id), {
      method: 'POST',
      body: JSON.stringify({ student_note: String(note || '').trim(), student_requested: true }),
    });

    if (res.ok && res.body && res.body.escalation) {
      panel.remove();
      host.replaceWith(renderCaseCard(res.body.escalation));
      syncAskAdvisor();
      announce(T.caseSent);
      return;
    }

    /* Nothing was created, so nothing in the conversation changes — say so, and
       leave the student's note where they typed it. */
    send.disabled = false;
    const message429 = res.status === 429 ? waitMessage(res.retryAfter) : null;
    const problem = message429 || (res.body && res.body.error) || T.caseFail;
    let error = panel.querySelector('.sa-preview-error');
    if (!error) {
      error = el('p', 'sa-preview-error');
      error.setAttribute('role', 'alert');
      panel.appendChild(error);
    }
    error.textContent = problem;
    announce(problem);
  }

  /* Durable: it is rendered from the stored case on every load, not held in page
     memory, so the reference survives a reload — which is when a student who has
     been waiting comes back to look for it. */
  const CASE_TONES = { NEEDS_INFORMATION: 'a', RESOLVED: 'g', CLOSED: 'muted' };

  function renderCaseCard(escalation) {
    const card = el('div', 'sa-case');
    card.appendChild(el('h4', 'sa-case-title', T.caseSent));

    const dl = el('dl', 'sa-case-meta');
    const fact = function (label, value) {
      const pair = el('div');
      pair.appendChild(el('dt', null, label + ':'));
      pair.appendChild(value);
      dl.appendChild(pair);
    };
    /* The reference is the one string a student reads back to a person over the
       phone. It is Latin and digits with separators, so in an Arabic panel it is
       exactly the shape UAX#9 reorders. */
    fact(T.caseRef, writeText(el('dd', 'sa-case-ref'), escalation.reference));
    const tone = CASE_TONES[escalation.status] || 'b';
    fact(T.caseState, writeText(
      el('dd', 'sa-case-status pill-status pill-' + tone), escalation.status_label || escalation.status
    ));
    if (escalation.created_at) {
      fact(T.caseWhen, writeText(el('dd', 'sa-case-when'), formatDate(escalation.created_at)));
    }
    card.appendChild(dl);

    if (escalation.resolution_message) {
      const reply = el('div', 'sa-case-reply');
      reply.appendChild(el('h5', null, T.adviserReply));
      /* This was the only message on the screen with no direction at all — a
         person's Arabic reply laid out left-to-right in the default English UI,
         which is the same unreadability the model's answers were fixed for. */
      /* The one message on this screen written by a PERSON, and the one that had
         no direction at all — an Arabic reply laid out left-to-right in the default
         English interface, on the answer a student has been waiting days to read.
         It takes the language the student ASKED in, which the API carries: it is
         who the reply is addressed to, and reading the direction off the reply's
         own characters is the guess this change exists to remove. */
      const replyDir = escalation.language === 'ar' ? 'rtl'
        : escalation.language === 'en' ? 'ltr'
        : textDirection(escalation.resolution_message);
      const para = el('p');
      para.setAttribute('dir', replyDir);
      reply.appendChild(appendDirected(para, escalation.resolution_message, replyDir));
      card.appendChild(reply);
    }
    return card;
  }

  /* "Today", "Yesterday", "23 August", and the year of another year. The digits are the
     site's own in both languages. */
  function formatDate(iso) {
    const day = new Date(iso);
    if (Number.isNaN(day.getTime())) return String(iso || '').slice(0, 10);
    const now = new Date();
    const ago = new Date(now.getFullYear(), now.getMonth(), now.getDate())
      - new Date(day.getFullYear(), day.getMonth(), day.getDate());
    const days = Math.round(ago / 86400000);
    if (days === 0) return T.today;
    if (days === 1) return T.yesterday;
    const parts = { day: 'numeric', month: 'long' };
    if (day.getFullYear() !== now.getFullYear()) parts.year = 'numeric';
    return day.toLocaleDateString(AR ? 'ar-u-ca-gregory-nu-latn' : 'en-GB', parts);
  }

  /* ── messages ───────────────────────────────────────────────── */
  /* The stored content stays verbatim — the citation snapshots are derived from
     those markers, and rewriting what was said would break the audit trail. Only
     the DISPLAY drops them, because «ص 24 [TU.WITHDRAWAL.MAXIMUM]» mid-sentence is
     an identifier aimed at a validator, not at the person reading the answer. The
     same reference is shown properly in the Sources block beneath. */
  /* Mirrors `_POLICY_ID_RE` on the server: at least THREE dot-separated segments,
     as in TU.WITHDRAWAL.MAXIMUM. The first version required only a leading capital,
     which deletes real content on the very screen this is for — «سيُرصد لك تقدير
     [W]» is the WITHDRAWAL GRADE, and it silently became «سيُرصد لك تقدير». It also
     ate [GPA], [CS101] and every other bracketed acronym an answer might use. */
  const POLICY_MARKER = /\s*\[[A-Z][A-Z0-9]*(?:\.[A-Z0-9_]+){2,}\]/g;

  function displayBody(message) {
    const text = String(message.content || '');
    return message.role === 'ASSISTANT' ? text.replace(POLICY_MARKER, '') : text;
  }

  /* ── the answer's own shape ──────────────────────────────────
     Two defects lived in one line — `el('div', 'sa-body', text)`.

     **Direction.** The bubble had none, so it inherited the PAGE's, and the page
     is `dir="ltr"` whenever the interface language is English. An Arabic answer
     inside an LTR paragraph is not merely right-aligned wrongly: the bidi
     algorithm reorders whole segments of every wrapped line and moves trailing
     punctuation to the visual left, so «أما بالنسبة لمقرر DS341، فالشعبة المتاحة
     لك هي:» renders as «:فالشعبة المتاحة لك هي DS341، أما بالنسبة لمقرر». The
     sentence is not misaligned, it is unreadable — and it is unreadable only for
     the students who chose the English interface, which is why it survived.

     Per MESSAGE is the fix, not `rtl` on the container: a student may ask in
     English and be answered in English in the same thread.

     The first version put `dir="auto"` on each TEXT-BEARING node — every <p> and
     every <li> — to avoid a known trap: HTML's auto algorithm skips descendants
     that carry their own `dir`, so a wrapper whose every child is `dir="auto"`
     finds no strong character of its own and quietly resolves to the page
     direction. That avoided the trap and created a worse one — a list whose items
     each chose their OWN direction. `textDirection` reads the whole answer once
     and states the result, so the wrapper is now safe to carry it and the blocks
     inherit a direction they cannot disagree about. See its comment for both
     defects in full.

     **Markdown.** The model writes it — `**bold**`, `* bullets` — and this rendered
     the asterisks literally. Converted here to real elements, built with
     `createElement`/`createTextNode` only: no `innerHTML`, so nothing in an answer
     can become markup. A safe subset, matching what the model actually emits;
     anything else stays as written rather than being silently dropped. */
  const BOLD = /\*\*([^*]+)\*\*/g;
  const BULLET = /^\s*[*•-]\s+(.*)$/;
  const NUMBERED = /^\s*\d+[.)]\s+(.*)$/;

  /* One scanner per BLOCK, threaded through every segment: `**bold**` splits the
     line into pieces, but the bidi paragraph does not restart at a <strong>, so
     "the last strong character before this number" has to be carried across them.
     Scoped to the block and not to the message, because each <p> and each <li> IS
     its own bidi paragraph and sot resets at its start. */
  function inlineInto(node, text, dir) {
    const source = String(text);
    const state = strongScanner(dir);
    let cursor = 0;
    let match;
    BOLD.lastIndex = 0;
    while ((match = BOLD.exec(source)) !== null) {
      if (match.index > cursor) {
        appendDirected(node, source.slice(cursor, match.index), dir, state);
      }
      node.appendChild(appendDirected(el('strong'), match[1], dir, state));
      cursor = match.index + match[0].length;
    }
    if (cursor < source.length) {
      appendDirected(node, source.slice(cursor), dir, state);
    }
    return node;
  }

  function renderBody(text, language) {
    const wrap = el('div', 'sa-body');
    /* ONE direction for the whole answer, stated on the body so every block
       inherits it — per-block `dir="auto"` is what let a list hold two — and taken
       from the SERVER, which pinned the model to this language before it wrote a
       word. `textDirection` is the fallback for a stored row from before the API
       carried it, and for nothing else. */
    const dir = language === 'ar' ? 'rtl' : language === 'en' ? 'ltr' : textDirection(text);
    wrap.setAttribute('dir', dir);

    let list = null;
    let listTag = '';
    let para = null;

    String(text).split('\n').forEach(function (line) {
      const bullet = BULLET.exec(line);
      const numbered = bullet ? null : NUMBERED.exec(line);
      const item = bullet || numbered;

      if (item) {
        const tag = bullet ? 'ul' : 'ol';
        para = null;
        if (!list || listTag !== tag) {
          list = el(tag, 'sa-list');
          wrap.appendChild(list);
          listTag = tag;
        }
        wrap.lastChild.appendChild(inlineInto(el('li'), item[1], dir));
        return;
      }

      list = null;
      listTag = '';
      if (!line.trim()) {
        para = null;
        return;
      }
      if (!para) {
        para = el('p', 'sa-para');
        wrap.appendChild(para);
      } else {
        // A soft break inside one paragraph: kept, because the model uses single
        // newlines for structure the student can see.
        para.appendChild(document.createTextNode('\n'));
      }
      inlineInto(para, line, dir);
    });

    if (!wrap.childNodes.length) wrap.appendChild(el('p', 'sa-para', ''));
    return wrap;
  }

  function statusNote(status) {
    if (status === 'FAILED') return T.failed;
    if (status === 'ABSTAINED') return T.abstained;
    if (status === 'ESCALATED') return T.escalated;
    if (status === 'PENDING') return T.thinking;
    return null;
  }

  function renderThinkingMessage() {
    const article = el('article', 'va-message sa-thinking-message');
    article.id = 'saThinkingMessage';
    article.setAttribute('aria-hidden', 'true');
    const bubble = el('div', 'va-bubble');
    bubble.appendChild(el('span', 'sa-thinking-label', T.thinking));
    article.appendChild(bubble);
    return article;
  }

  function showThinkingMessage() {
    const existing = document.getElementById('saThinkingMessage');
    if (existing) existing.remove();
    messagesEl.appendChild(renderThinkingMessage());
    scrollToLatest();
  }

  function ltrNode(tag, className, text) {
    const node = el(tag, className, text);
    node.setAttribute('dir', 'ltr');
    return node;
  }

  /* The times of a section that stays are text: "SUN 08:00-09:15". */
  const CLASS_TIME = /^\s*(SUN|MON|TUE|WED|THU|FRI|SAT)\s+(\d{1,2}:\d{2})\s*[-\u2013\u2014]\s*(\d{1,2}:\d{2})\s*$/i;

  /* The courses of a timetable, each with its classes, and with the lines about its times that
     are no class. */
  function timetableCourses(rows, meetings) {
    const courses = new Map();
    const courseOf = function (row) {
      const id = row.course_code + '|' + (row.section || '');
      if (!courses.has(id)) {
        courses.set(id, { id: id, code: row.course_code, name: row.course_name, section: row.section, classes: [], lines: [] });
      }
      return courses.get(id);
    };
    (rows || []).forEach(function (row) {
      const course = courseOf(row);
      (row.meetings || []).forEach(function (text) {
        const at = CLASS_TIME.exec(text);
        if (!at) { course.lines.push(text); return; }
        const online = (row.online_meetings || []).includes(text);
        course.classes.push({ day: at[1].toUpperCase(), start: at[2], end: at[3], online: online });
      });
    });
    (meetings || []).forEach(function (row) {
      courseOf(row).classes.push({ day: row.day, start: row.start, end: row.end, online: row.online });
    });
    return Array.from(courses.values());
  }

  /* A timetable: its week, drawn as on every page, and the list of its courses. What stays
     around them (`kept`) is drawn too; the card lists it once, for all its options. */
  function renderTimetable(courses, kept, options) {
    const week = window.PlanWeek;
    const language = AR ? 'ar' : 'en';
    const timesOf = function (course) { return week.when(course.classes, language); };
    const drawn = function (course, kind) {
      return course.classes.map(function (item) {
        return Object.assign({ code: course.code, name: course.name, section: course.section, hue: options.hueOf(course.code), kind: kind }, item);
      });
    };
    const pair = el('div', 'wk-pair');
    if (courses.concat(kept).some(function (course) { return timesOf(course).length; })) {
      const classes = courses.flatMap(function (course) { return drawn(course, options.kindOf && options.kindOf(course)); })
        .concat(kept.flatMap(function (course) { return drawn(course, 'own'); }));
      const said = options.said || {};
      const key = week.key(said, language, classes);
      const host = el('div');
      pair.appendChild(week.el('div', 'wk', key.length ? week.el('div', 'wk-lg', key) : null, host));
      week.render(host, classes, { language: language, own: said.own, opens: options.opens });
    }
    const list = week.el('ul', '', courses.map(function (course) {
      const times = timesOf(course);
      return week.el('li', '',
        week.swatch(options.hueOf(course.code)),
        week.el('strong', '', week.ltr([course.code, course.section].filter(Boolean).join(' '))),
        course.name ? week.el('span', '', el('bdi', null, course.name)) : null,
        times.length ? week.el('span', '', times) : null,
        course.lines.map(function (line) { return week.el('span', '', week.ltr(line)); }),
        times.length || course.lines.length ? null : el('span', null, T.noTimes));
    }));
    list.setAttribute('role', 'list');
    pair.appendChild(week.el('div', 'wk-list', options.title ? el('h5', null, options.title) : null, list));
    return pair;
  }

  function renderTimetablePresentation(presentation) {
    if (!presentation || presentation.kind !== 'timetable_proposals' || !window.PlanWeek) return null;
    const alternatives = Array.isArray(presentation.alternatives)
      ? presentation.alternatives : [];
    const baselineKind = String(presentation.baseline_kind || 'REGISTERED').toUpperCase();
    if (baselineKind === 'MIXED_REVIEW_REQUIRED') return null;
    const baseline = Array.isArray(presentation.baseline_sections)
      ? presentation.baseline_sections
      : (baselineKind === 'EXPECTED_PLAN' && Array.isArray(presentation.expected_plan_sections)
        ? presentation.expected_plan_sections
        : (Array.isArray(presentation.current_sections) ? presentation.current_sections : []));
    const mustTake = Array.isArray(presentation.must_take_courses)
      ? presentation.must_take_courses.filter(Boolean) : [];
    const pinned = Array.isArray(presentation.pinned_sections)
      ? presentation.pinned_sections : [];
    const rawCreditCeiling = Number(presentation.credit_ceiling);
    const creditCeiling = Number.isFinite(rawCreditCeiling) && rawCreditCeiling > 0
      ? rawCreditCeiling : null;
    const rawTargetCredits = Number(presentation.target_credits);
    const targetCredits = Number.isFinite(rawTargetCredits) && rawTargetCredits > 0
      ? rawTargetCredits : null;
    const constraintFailures = Array.isArray(presentation.constraint_failures)
      ? presentation.constraint_failures : [];
    const targetCreditStatus = String(presentation.target_credit_status || '').toUpperCase();
    const targetStatusMessages = {
      TARGET_EXCEEDS_EFFECTIVE_MAX: T.targetExceedsMaximum,
      RETAINED_BASELINE_EXCEEDS_TARGET: T.retainedExceedsTarget,
      NO_EXACT_ALTERNATIVE: T.noExactTargetOption,
    };
    const targetStatusMessage = targetStatusMessages[targetCreditStatus] || '';
    if (!alternatives.length && !baseline.length && !mustTake.length
        && !pinned.length && !constraintFailures.length && targetCredits === null
        && !targetStatusMessage) return null;

    /* Its words are the page's, whatever the language of the answer above it. */
    const wrap = el('section', 'sa-timetable');
    wrap.setAttribute('dir', AR ? 'rtl' : 'ltr');
    wrap.setAttribute('aria-label', T.timetableTitle);

    const heading = el('div', 'sa-tt-heading');
    heading.appendChild(el('h4', 'sa-tt-title', T.timetableTitle));
    if (presentation.planning_term) {
      heading.appendChild(el('span', 'sa-tt-term', termName(presentation.planning_term)));
    }
    wrap.appendChild(heading);
    wrap.appendChild(el('p', 'sa-tt-boundary', T.planningOnly));

    const replacement = presentation.replacement && typeof presentation.replacement === 'object'
      ? presentation.replacement : null;
    const removedCourse = replacement && replacement.remove_course;
    const addedCourse = replacement && replacement.add_course;
    if (removedCourse && removedCourse.course_code && addedCourse && addedCourse.course_code) {
      const notice = el('section', 'sa-tt-replacement');
      notice.setAttribute('aria-label', T.replaceCourse);
      const swap = el('p', 'sa-tt-replacement-swap');
      swap.appendChild(el('span', null, T.replaceCourse + ' '));
      swap.appendChild(ltrNode('strong', 'sa-tt-replacement-code is-removed', String(removedCourse.course_code)));
      swap.appendChild(document.createTextNode(' ' + T.replaceWith + ' '));
      swap.appendChild(ltrNode('strong', 'sa-tt-replacement-code is-added', String(addedCourse.course_code)));
      notice.appendChild(swap);
      if (replacement.outside_plan_addition === true) {
        const caution = el('p', 'sa-tt-replacement-caution', T.outsidePlanReplacement);
        caution.setAttribute('role', 'note');
        notice.appendChild(caution);
      }
      wrap.appendChild(notice);
    }

    if (mustTake.length || pinned.length || creditCeiling !== null || targetCredits !== null) {
      const constraints = el('section', 'sa-tt-constraints');
      constraints.setAttribute('aria-label', T.enforcedConstraints);
      const chips = el('div', 'sa-tt-constraint-chips');
      mustTake.forEach(function (code) {
        const chip = el('span', 'sa-tt-constraint-chip is-required');
        chip.appendChild(el('span', null, T.mustTake + ': '));
        chip.appendChild(ltrNode('bdi', null, String(code)));
        chips.appendChild(chip);
      });
      pinned.forEach(function (row) {
        if (!row || !row.course_code || !row.section_label) return;
        const chip = el('span', 'sa-tt-constraint-chip is-pinned');
        chip.appendChild(el('span', null, T.pinnedSection + ': '));
        chip.appendChild(ltrNode('bdi', null, String(row.course_code)));
        chip.appendChild(document.createTextNode(' · '));
        chip.appendChild(ltrNode('bdi', null, String(row.section_label)));
        chips.appendChild(chip);
      });
      if (creditCeiling !== null) {
        const chip = el('span', 'sa-tt-constraint-chip is-credit-ceiling');
        chip.appendChild(el('span', null, T.creditCeiling + ': '));
        chip.appendChild(ltrNode('bdi', 'sa-tt-credit-ceiling-value', String(creditCeiling)));
        chip.appendChild(document.createTextNode(' ' + T.creditHourUnit));
        chips.appendChild(chip);
      }
      if (targetCredits !== null) {
        const chip = el('span', 'sa-tt-constraint-chip is-credit-target');
        chip.appendChild(el('span', null, T.exactCreditTarget + ': '));
        chip.appendChild(ltrNode('bdi', 'sa-tt-credit-target-value', String(targetCredits)));
        chip.appendChild(document.createTextNode(' ' + T.creditHourUnit));
        chips.appendChild(chip);
      }
      constraints.appendChild(chips);
      wrap.appendChild(constraints);
    }

    if (constraintFailures.length || targetStatusMessage) {
      const alert = el('section', 'sa-tt-constraint-alert');
      alert.setAttribute('role', 'alert');
      alert.appendChild(el('h5', 'sa-tt-subtitle', T.constraintProblems));
      if (targetStatusMessage) {
        alert.appendChild(el('p', 'sa-tt-target-status', targetStatusMessage));
      }
      const visibleFailures = constraintFailures.filter(function (row) {
        return !targetStatusMessage || (row && (row.course_code || row.section_label));
      });
      const list = el('ul', null);
      visibleFailures.forEach(function (row) {
        const item = el('li');
        if (row && row.course_code) {
          item.appendChild(ltrNode('strong', null, String(row.course_code)));
          if (row.section_label) {
            item.appendChild(document.createTextNode(' · '));
            item.appendChild(ltrNode('bdi', null, String(row.section_label)));
          }
        }
        if (row && row.reason) {
          if (item.childNodes.length) item.appendChild(document.createTextNode(' — '));
          item.appendChild(el('bdi', null, String(row.reason)));
        }
        list.appendChild(item);
      });
      if (visibleFailures.length) alert.appendChild(list);
      if (!alternatives.length) {
        alert.appendChild(el('p', 'sa-tt-empty', T.noValidConstrainedOption));
      }
      wrap.appendChild(alert);
    }

    /* A course has one colour in all the timetables of the card. */
    const hues = new Map();
    const hueOf = function (code) {
      if (!hues.has(code)) hues.set(code, hues.size % 10 + 1);
      return hues.get(code);
    };
    const kept = timetableCourses(baseline);
    const stays = new Set(kept.map(function (course) { return course.id; }));
    /* All the weeks of the card start together, so that they can be compared. */
    const opens = window.PlanWeek.opens(alternatives.reduce(function (courses, option) {
      return courses.concat(timetableCourses(option.courses, option.meetings));
    }, kept).flatMap(function (course) { return course.classes; }));

    if (baseline.length) {
      const retained = el('details', 'sa-tt-current sa-fold');
      const retainedLabel = baselineKind === 'EXPECTED_PLAN'
        ? T.expectedSections : T.currentSections;
      retained.appendChild(el('summary', null, labelledValue(retainedLabel, baseline.length)));
      const body = el('div', 'sa-tt-body');
      body.appendChild(renderTimetable(kept, [], { hueOf: hueOf, opens: opens }));
      retained.appendChild(body);
      wrap.appendChild(retained);
    }

    if (!alternatives.length && presentation.no_additional_courses === true) {
      wrap.appendChild(el(
        'p',
        'sa-tt-empty sa-tt-no-additional-courses',
        baselineKind === 'EXPECTED_PLAN'
          ? T.noAdditionalExpectedCourses : T.noAdditionalCourses
      ));
    }

    const optionList = el('div', 'sa-tt-options');
    alternatives.forEach(function (option, index) {
      const details = el('details', 'sa-tt-option sa-fold');
      details.open = index === 0;
      const summary = el('summary', 'sa-tt-summary');
      const names = (option.planner_options || []).filter(Boolean);
      const title = names.length ? names.join(' / ') : String(index + 1);
      const optionName = el('strong', 'sa-tt-option-name');
      optionName.appendChild(document.createTextNode(T.plannerOption + ' '));
      optionName.appendChild(ltrNode('bdi', null, title));
      summary.appendChild(optionName);

      const coverage = Number(option.scheduled_courses || 0) + '/' + Number(option.target_courses || 0);
      const credits = Number(option.total_credit_hours || option.proposed_credit_hours || 0);
      const meta = el('span', 'sa-tt-summary-meta');
      meta.appendChild(el('span', 'sa-tt-coverage', labelledValue(T.courseCoverage, coverage)));
      if (credits) meta.appendChild(el('span', 'sa-tt-credits', labelledValue(T.creditHours, credits)));
      summary.appendChild(meta);
      details.appendChild(summary);

      const body = el('div', 'sa-tt-body');
      /* An older answer can name what stays among an option's courses too: it is not added. */
      const courses = timetableCourses(option.courses, option.meetings)
        .filter(function (course) { return !stays.has(course.id); });
      if (courses.length) {
        body.appendChild(renderTimetable(courses, kept, {
          title: kept.length ? T.addedCourses : T.courses,
          hueOf: hueOf,
          opens: opens,
          kindOf: function (course) {
            return kept.length || (addedCourse && course.code === addedCourse.course_code) ? 'new' : null;
          },
          said: { new: T.isAdded, own: baselineKind === 'EXPECTED_PLAN' ? T.asExpected : T.asRegistered },
        }));
      } else {
        body.appendChild(el('p', 'sa-tt-empty', T.noAdditions));
      }

      const unplaced = Array.isArray(option.unplaced_courses) ? option.unplaced_courses : [];
      if (unplaced.length) {
        body.appendChild(el('h5', 'sa-tt-subtitle sa-tt-unplaced-title', T.unplaced));
        const unplacedList = el('ul', 'sa-tt-unplaced');
        unplaced.forEach(function (course) {
          const item = el('li');
          item.appendChild(ltrNode('strong', 'sa-tt-course-key', course.course_code || ''));
          if (course.course_name) {
            item.appendChild(el('bdi', 'sa-tt-course-name', readableName(course.course_name)));
          }
          if (course.reason) item.appendChild(el('span', 'sa-tt-reason')).appendChild(el('bdi', null, course.reason));
          unplacedList.appendChild(item);
        });
        body.appendChild(unplacedList);
      }
      details.appendChild(body);
      optionList.appendChild(details);
    });
    wrap.appendChild(optionList);
    return wrap;
  }

  /* A scenario is a list of bands: the courses passed before it, then its terms. The server
     writes a term as "Projected 1448/2" and the first one by what it holds, "Registered
     timetable 1448/1". A stored answer can still say "Planning baseline" or "Current" there:
     neither is repeated, for the term that is planned is not always the running one. */
  const BAND = /^(.*\S)\s+(\d+\/\d+)$/;
  const BAND_HOLDS = {
    'Registered timetable': T.registeredBaseline,
    'Recommended starting term': T.recommendedBaseline,
    'Optimized current offerings': T.optimizedBaseline,
    'Planning baseline': '',
    Current: '',
    Projected: '',
  };

  function graduationBand(value) {
    const label = String(value || '');
    if (label === 'Completed before the scenario') return { name: T.completedBefore, holds: '' };
    const at = BAND.exec(label);
    return at && at[1] in BAND_HOLDS
      ? { name: termName(at[2]), holds: BAND_HOLDS[at[1]] } : { name: label, holds: '' };
  }

  function graduationBandLabel(value) {
    return graduationBand(value).name;
  }

  function graduationGraphStrings(labels) {
    return {
      termHeading: n => graduationBandLabel(labels[String(n)] || String(n)),
      pgNoTermBand: T.waitingTerm,
      pgPassed: T.completedBefore,
      pgStudying: T.assumedBaseline,
      pgOpen: T.projectedCourse,
      pgLocked: T.unresolvedCourse,
    };
  }

  /* The path in an answer: a column for every term, and the courses of each by code and name.
     The whole map, with its lines, opens over the page. */
  function renderGraduationMobileList(graph, labels) {
    const host = el('div', 'sa-grad-mobile');
    const byTerm = new Map();
    (graph.extraNodes || []).forEach(function (code) {
      const term = Number(graph.termOf && graph.termOf[code]);
      const key = Number.isFinite(term) ? term : 0;
      if (!byTerm.has(key)) byTerm.set(key, []);
      byTerm.get(key).push(code);
    });
    const stateOf = function (code) { return (graph.statusOf && graph.statusOf[code]) || 'locked'; };
    /* Nothing is said of a course that simply stands in its term. */
    const said = { studying: ['b', T.assumedBaseline], locked: ['a', T.unresolvedCourse] };
    const mark = function (state) { return el('span', 'pill-status pill-' + said[state][0], said[state][1]); };
    const courseList = function (codes, marked) {
      const list = el('ul', 'sa-grad-courses');
      list.setAttribute('role', 'list');
      codes.forEach(function (code) {
        const state = stateOf(code);
        const item = el('li', 'sa-grad-course is-' + state);
        item.appendChild(ltrNode('bdi', 'sa-grad-code', (graph.labelOf && graph.labelOf[code]) || code));
        const name = graph.nameOf && graph.nameOf[code];
        if (name) item.appendChild(el('bdi', 'sa-grad-name', readableName(name)));
        if (marked && said[state]) item.appendChild(mark(state));
        list.appendChild(item);
      });
      return list;
    };

    const columns = el('div', 'sa-grad-terms');
    Array.from(byTerm.keys()).sort(function (a, b) { return a - b; }).forEach(function (term) {
      const codes = byTerm.get(term).sort();
      const band = graduationBand(labels[String(term)] || term);
      /* What was passed before is behind its number. */
      if (codes.every(function (code) { return stateOf(code) === 'passed'; })) {
        const passed = el('details', 'sa-grad-more sa-fold');
        passed.appendChild(el('summary', null, labelledValue(band.name, codes.length)));
        passed.appendChild(courseList(codes, false));
        host.appendChild(passed);
        return;
      }
      const column = el('section', 'sa-grad-mobile-term');
      column.appendChild(el('h5', 'sa-grad-band-title', band.name));
      /* One word for the whole column where all its courses share it. */
      const shared = said[stateOf(codes[0])]
        && codes.every(function (code) { return stateOf(code) === stateOf(codes[0]); });
      if (band.holds || shared) {
        const about = el('p', 'sa-grad-band-note');
        if (band.holds) about.appendChild(el('span', null, band.holds));
        if (shared) about.appendChild(mark(stateOf(codes[0])));
        column.appendChild(about);
      }
      column.appendChild(courseList(codes, !shared));
      columns.appendChild(column);
    });
    if (columns.childNodes.length) host.appendChild(columns);
    return host;
  }

  function renderGraduationPresentation(presentation) {
    if (!presentation || presentation.kind !== 'graduation_scenario') return null;
    const graph = presentation.graph || {};
    if (!Array.isArray(graph.extraNodes) || !graph.extraNodes.length) return null;

    /* Its words are the page's, whatever the language of the answer above it. */
    const wrap = el('section', 'sa-graduation-map');
    wrap.setAttribute('dir', AR ? 'rtl' : 'ltr');
    wrap.setAttribute('aria-label', T.graduationMapTitle);

    const heading = el('div', 'sa-tt-heading');
    heading.appendChild(el('h4', 'sa-tt-title', T.graduationMapTitle));
    if (presentation.program) {
      heading.appendChild(el('span', 'sa-tt-term')).appendChild(ltrNode('bdi', null, presentation.program));
    }
    const headingActions = el('div', 'sa-grad-heading-actions');
    const expand = el('button', 'btn btn-sm btn-outline-secondary sa-grad-expand');
    expand.type = 'button';
    expand.setAttribute('aria-expanded', 'false');
    const nameExpand = function (open) {
      const drawing = icon(open ? 'close' : 'expand', 15);
      expand.replaceChildren(...(drawing ? [drawing] : []), el('span', null, open ? T.closeFullMap : T.openFullMap));
    };
    nameExpand(false);
    let mapPlaceholder = null;
    function closeThisMap() { setMapExpanded(false); }
    function setMapExpanded(state) {
      if (state && activeExpandedMapCloser && activeExpandedMapCloser !== closeThisMap) {
        activeExpandedMapCloser();
      }
      if (state && !mapPlaceholder && wrap.parentNode) {
        mapPlaceholder = document.createComment('graduation-map-home');
        wrap.parentNode.insertBefore(mapPlaceholder, wrap);
        document.body.appendChild(wrap);
      }
      if (!state && mapPlaceholder && mapPlaceholder.parentNode) {
        mapPlaceholder.parentNode.insertBefore(wrap, mapPlaceholder);
        mapPlaceholder.remove();
        mapPlaceholder = null;
      }
      wrap.classList.toggle('is-expanded', state);
      document.documentElement.classList.toggle('sa-overlay-open', state);
      expand.setAttribute('aria-expanded', String(state));
      nameExpand(state);
      activeExpandedMapCloser = state ? closeThisMap
        : (activeExpandedMapCloser === closeThisMap ? null : activeExpandedMapCloser);
      if (state) {
        if (!desktop.querySelector('.pg-map')) draw(selectedGraphMode);
        wrap.setAttribute('role', 'dialog');
        wrap.setAttribute('aria-modal', 'true');
      } else {
        wrap.removeAttribute('role');
        wrap.removeAttribute('aria-modal');
        if (document.contains(expand)) expand.focus();
      }
    }
    expand.addEventListener('click', function () {
      setMapExpanded(expand.getAttribute('aria-expanded') !== 'true');
    });
    wrap.addEventListener('keydown', function (event) {
      if (event.key === 'Escape' && expand.getAttribute('aria-expanded') === 'true') {
        setMapExpanded(false);
        return;
      }
      if (event.key === 'Tab' && expand.getAttribute('aria-expanded') === 'true') {
        const focusable = Array.from(wrap.querySelectorAll('button, summary, a[href]'))
          .filter(function (node) { return !node.disabled && node.getClientRects().length; });
        if (!focusable.length) return;
        const first = focusable[0];
        const last = focusable[focusable.length - 1];
        if (event.shiftKey && document.activeElement === first) {
          event.preventDefault();
          last.focus();
        } else if (!event.shiftKey && document.activeElement === last) {
          event.preventDefault();
          first.focus();
        }
      }
    });
    headingActions.appendChild(expand);
    heading.appendChild(headingActions);
    wrap.appendChild(heading);
    const boundary = el('p', 'sa-tt-boundary');
    boundary.appendChild(el(
      'span',
      'sa-grad-result ' + (presentation.simulation_completed ? 'is-complete' : 'is-incomplete'),
      presentation.simulation_completed ? T.graduationMapComplete : T.graduationMapIncomplete
    ));
    boundary.appendChild(document.createTextNode(' ' + T.graduationReadOnly));
    wrap.appendChild(boundary);

    const removed = Array.isArray(presentation.removed_current_courses)
      ? presentation.removed_current_courses : [];
    const noncompletion = Array.isArray(presentation.noncompletion_current_courses)
      ? presentation.noncompletion_current_courses : [];
    const added = Array.isArray(presentation.added_current_courses)
      ? presentation.added_current_courses : [];
    const scenarioChanges = [
      { label: T.removed, courses: removed },
      { label: T.noncompletion, courses: noncompletion },
      { label: T.added, courses: added }
    ].filter(function (change) { return change.courses.length; });
    const facts = el('div', 'sa-grad-facts');
    if (scenarioChanges.length) {
      const change = el('div', 'sa-grad-change');
      scenarioChanges.forEach(function (scenarioChange) {
        const line = el('p', null, scenarioChange.label + ': ');
        scenarioChange.courses.forEach(function (course, index) {
          if (index) line.appendChild(document.createTextNode(AR ? '، ' : ', '));
          line.appendChild(ltrNode('bdi', null, course.code));
        });
        change.appendChild(line);
      });
      facts.appendChild(change);
    }
    if (presentation.max_credits_per_term) {
      facts.appendChild(el('p', null, labelledValue(T.maximumPerTerm, presentation.max_credits_per_term)));
    }
    if (facts.childNodes.length) wrap.appendChild(facts);

    const panel = el('div', 'sa-grad-panel');
    const toolbar = el('div', 'sa-grad-toolbar');
    const modeGroup = el('div', 'pg-modes');
    modeGroup.setAttribute('role', 'group');
    const byTerm = el('button', 'pg-mode is-on', T.scenarioTerms);
    byTerm.type = 'button'; byTerm.setAttribute('aria-pressed', 'true');
    const byChain = el('button', 'pg-mode', T.prerequisiteChain);
    byChain.type = 'button'; byChain.setAttribute('aria-pressed', 'false');
    modeGroup.appendChild(byTerm); modeGroup.appendChild(byChain);
    toolbar.appendChild(modeGroup);
    panel.appendChild(toolbar);

    const desktop = el('div', 'sa-grad-desktop');
    desktop.setAttribute('role', 'group');
    desktop.setAttribute('aria-label', T.graduationMapTitle);
    panel.appendChild(desktop);
    panel.appendChild(renderGraduationMobileList(graph, presentation.band_labels || {}));
    wrap.appendChild(panel);

    let selectedGraphMode = 'term';
    const draw = function (mode) {
      if (!window.PrereqGraph) return;
      window.PrereqGraph.render(graph.items || [], desktop, {
        ...graph, mode, warnings: false, t: graduationGraphStrings(presentation.band_labels || {}),
      });
    };
    byTerm.addEventListener('click', function () {
      selectedGraphMode = 'term';
      byTerm.classList.add('is-on'); byTerm.setAttribute('aria-pressed', 'true');
      byChain.classList.remove('is-on'); byChain.setAttribute('aria-pressed', 'false');
      draw('term');
    });
    byChain.addEventListener('click', function () {
      selectedGraphMode = 'depth';
      byChain.classList.add('is-on'); byChain.setAttribute('aria-pressed', 'true');
      byTerm.classList.remove('is-on'); byTerm.setAttribute('aria-pressed', 'false');
      draw('depth');
    });

    const unresolved = Array.isArray(presentation.unresolved_requirements)
      ? presentation.unresolved_requirements : [];
    if (unresolved.length) {
      const blockers = el('details', 'sa-grad-blockers sa-fold');
      blockers.open = !presentation.simulation_completed;
      blockers.appendChild(el('summary', null, labelledValue(T.unresolvedRequirements, unresolved.length)));
      const list = el('ul', 'sa-grad-blocker-list');
      unresolved.forEach(function (row) {
        const item = el('li', 'sa-grad-blocker');
        item.appendChild(ltrNode('strong', null, row.code));
        if (row.name) item.appendChild(el('bdi', 'sa-tt-course-name', readableName(row.name)));
        if (Array.isArray(row.missing_prerequisites) && row.missing_prerequisites.length) {
          const missing = el('span', 'sa-grad-blocker-reason');
          missing.appendChild(document.createTextNode(T.missingPrerequisites + ': '));
          row.missing_prerequisites.forEach(function (code, index) {
            if (index) missing.appendChild(document.createTextNode(AR ? '، ' : ', '));
            missing.appendChild(ltrNode('bdi', null, code));
          });
          item.appendChild(missing);
        }
        if (row.credit_hour_gate && row.credit_hour_gate.required) {
          item.appendChild(el(
            'span', 'sa-grad-blocker-reason', labelledValue(T.creditGate, row.credit_hour_gate.required)
          ));
        }
        list.appendChild(item);
      });
      blockers.appendChild(list);
      wrap.appendChild(blockers);
    }
    return wrap;
  }

  function renderMessage(message) {
    const role = message.role === 'ASSISTANT' ? 'assistant' : 'user';
    const article = el('article', 'va-message va-message-' + role);
    article.dataset.messageId = message.id;
    article.dataset.status = message.status || '';

    article.appendChild(el('span', 'visually-hidden', role === 'assistant' ? T.assistant : T.me));
    const bubble = el('div', 'va-bubble');
    bubble.appendChild(renderBody(displayBody(message), message.language));
    const presentation = renderGraduationPresentation(message.presentation)
      || renderTimetablePresentation(message.presentation);
    if (presentation) {
      bubble.appendChild(presentation);
      const places = renderPlaces(message.presentation);
      if (places) bubble.appendChild(places);
    }
    article.appendChild(bubble);

    /* A recoverable question carries its own retry, so the student re-sends THIS
       turn instead of retyping it and creating a visual duplicate. Driven by the
       token rather than by the status: a turn abandoned mid-generation is stuck on
       PENDING, and it needs the same way out that a clean failure gets. */
    const note = statusNote(message.status);
    const canRetry = role === 'user' && !!message.retry_token;
    if (canRetry) {
      /* Keep recovery as one compact state. The old sentence instructed the
         student to retry and was followed by a second, visually detached Retry
         button. The alert now explains only what happened; the one action says
         what can be done. Each button is described by its own turn so multiple
         failed questions remain distinguishable to assistive technology. */
      const retryState = el('div', 'sa-retry-state');
      const retryStatus = el(
        'p',
        'sa-status sa-status-failed',
        message.status === 'FAILED' ? T.failed : T.interrupted
      );
      retryStatus.id = 'sa-retry-status-' + String(message.id || 'turn').replace(/[^A-Za-z0-9_-]/g, '-');
      retryStatus.setAttribute('role', 'alert');
      retryStatus.setAttribute('aria-atomic', 'true');
      retryState.appendChild(retryStatus);

      const retry = action('btn-outline-secondary btn-sm sa-retry', 'refresh', T.retry);
      retry.lastElementChild.className = 'sa-retry-label';
      retry.setAttribute('aria-label', T.retryAnswer);
      retry.setAttribute('aria-describedby', retryStatus.id);
      retry.addEventListener('click', function () { send(message.content, message.retry_token); });
      retryState.appendChild(retry);
      article.appendChild(retryState);
    } else if (note && message.status !== 'COMPLETED') {
      article.appendChild(el('p', 'sa-status sa-status-' + String(message.status).toLowerCase(), note));
    }

    if (role === 'assistant') {
      const cites = renderCitations(message.citations);
      if (cites) article.appendChild(cites);
      if (message.escalation) {
        article.appendChild(renderCaseCard(message.escalation));
      }
      /* ESCALATED belongs here too: a turn handed to a person is still an answer
         the student can rate, and once the case is finished they may want another. */
      if (ANSWERED.indexOf(message.status) !== -1) {
        /* Offered again once a case is finished with: the answer may still be
           wrong, or the student may have a new reason to want a person. */
        const escalate = !message.escalation || !message.escalation.is_open
          ? renderEscalate(message) : null;
        const prominent = escalate && escalate.classList.contains('is-prominent');
        if (prominent) article.appendChild(escalate);
        const under = el('div', 'sa-under');
        under.appendChild(renderFeedback(message));
        if (escalate && !prominent) under.appendChild(escalate);
        article.appendChild(under);
      }
    }
    return article;
  }

  /* A dedicated polite region. `aria-live` used to sit on the thread itself, which
     renderMessages() empties and rebuilds from scratch — so every answer made a
     screen reader recite the ENTIRE conversation from the top, uninterruptibly. */
  function announce(text) {
    if (statusEl) statusEl.textContent = text;
  }

  function renderMessages(messages) {
    if (activeExpandedMapCloser) activeExpandedMapCloser();
    document.documentElement.classList.remove('sa-overlay-open');
    messagesEl.innerHTML = '';
    if (emptyStateEl) messagesEl.appendChild(emptyStateEl);
    showAsStarted(!!(messages && messages.length));
    if (!messages || !messages.length) {
      syncAskAdvisor();
      syncJumpLatest();
      return;
    }
    messages.forEach(function (m) {
      const article = renderMessage(m);
      messagesEl.appendChild(article);
    });
    syncAskAdvisor();
    scrollToLatest();
  }

  /* Until the first question the thread says that the session is new. */
  function showAsStarted(started) {
    const chat = messagesEl.closest('.va-chat');
    if (chat) chat.classList.toggle('has-messages', started);
    if (emptyStateEl) emptyStateEl.hidden = started;
  }

  /* The page's bar offers a person for the newest answer, while that answer can still be handed
     over; the way itself (what will be sent, a note) is the one under the answer. */
  function askAdvisorHost() {
    const answers = messagesEl.querySelectorAll('.va-message-assistant');
    return answers.length ? answers[answers.length - 1].querySelector('.sa-escalate') : null;
  }

  function syncAskAdvisor() {
    if (askAdvisorBtn) askAdvisorBtn.hidden = !askAdvisorHost();
  }

  if (askAdvisorBtn) {
    askAdvisorBtn.addEventListener('click', function () {
      const host = askAdvisorHost();
      if (!host) return;
      host.querySelector('.sa-escalate-btn').click();
      const note = host.querySelector('.sa-preview-note');
      if (note) note.focus({ preventScroll: true });
      host.scrollIntoView({ block: 'nearest' });
    });
  }

  /* ── conversations ──────────────────────────────────────────── */
  let listArrived = false;

  function renderConversations(conversations) {
    listArrived = true;
    convListEl.innerHTML = '';
    if (convEmptyEl) {
      convEmptyEl.hidden = conversations.length > 0;
      convListEl.appendChild(convEmptyEl);
    }
    conversations.forEach(function (c) {
      const title = c.title || T.untitled;
      const b = el('button', 'sa-conv' + (c.id === currentId ? ' is-active' : ''));
      /* The row takes the direction of its title, whatever the language of the page. */
      const dir = textDirection(title);
      b.setAttribute('dir', dir);
      b.appendChild(appendDirected(el('span', 'sa-conv-title'), title, dir));
      const when = c.last_message_at || c.updated_at || c.created_at;
      if (when) b.appendChild(el('span', 'sa-conv-when')).appendChild(el('bdi', null, formatDate(when)));
      b.type = 'button';
      /* No role override here. `role="listitem"` REPLACES the implicit button role,
         so the whole sidebar stopped being announced as actionable and vanished
         from the screen reader's list of buttons. The list semantics live on the
         wrapper instead. */
      b.setAttribute('aria-current', c.id === currentId ? 'true' : 'false');
      b.addEventListener('click', function () {
        setHistoryOpen(false, false);
        openConversation(c.id);
      });
      const li = el('li', 'sa-conv-item');
      li.appendChild(b);
      convListEl.appendChild(li);
    });
    if (threadTitleEl) {
      const active = conversations.find(function (c) { return c.id === currentId; });
      const title = active
        ? (active.title || T.untitled)
        : (newConversationTitle || T.untitled);
      threadTitleEl.textContent = '';
      writeText(threadTitleEl, title);
    }
  }

  /* A list that did not arrive is not an empty one: say so, with the way out. */
  function showListFailure(res) {
    // A session that has ended is answered with the sign-in page, not with a refusal.
    const ended = res.redirected || res.status === 401;
    const item = el('li', 'sa-error', ended ? T.listFail + ' ' + T.signedOut : T.listFail);
    const wayOut = action(
      'btn-outline-secondary btn-sm sa-retry', null, ended ? T.signIn : T.tryAgain, ended ? cfg.urls.login : ''
    );
    if (!ended) {
      wayOut.addEventListener('click', function () {
        wayOut.disabled = true;  // one load at a time; the answer redraws the list
        const near = drawerView.matches ? historyCloseBtn : newChatBtn;
        if (near) near.focus();
        start();
      });
    }
    item.appendChild(wayOut);
    convListEl.innerHTML = '';
    convListEl.appendChild(item);
    announce(T.listFail);
  }

  let listToken = 0;

  /* Whether the list arrived. */
  async function loadConversations() {
    const token = ++listToken;
    const res = await api(cfg.urls.list, { method: 'GET' });
    if (token !== listToken) return true;  // a newer request brings the list
    if (!res.ok || !res.body) {
      // A refresh that failed leaves the list that is there, and says nothing.
      if (!listArrived) showListFailure(res);
      return false;
    }
    renderConversations(res.body.conversations || []);
    return true;
  }

  /* Guards against out-of-order responses: two quick clicks in the sidebar can
     resolve backwards, leaving the thread showing one conversation and the
     highlight another. */
  let openToken = 0;

  async function openConversation(id) {
    const token = ++openToken;
    const res = await api(withId(cfg.urls.messages, 'CONVERSATION_ID', id), { method: 'GET' });
    if (token !== openToken) return;
    if (!res.ok) {
      /* currentId is deliberately NOT moved here. Pointing it at a conversation we
         failed to open would file the student's next question into the thread they
         were trying to leave. */
      messagesEl.innerHTML = '';
      const err = el('div', 'empty-state');
      const drawing = icon('alert', 28);
      if (drawing) err.appendChild(drawing);
      err.appendChild(el('p', 'empty-title', T.loadFail));
      const again = action('btn-outline-secondary sa-retry', 'refresh', T.retry);
      again.addEventListener('click', function () { openConversation(id); });
      err.appendChild(again);
      messagesEl.appendChild(err);
      syncAskAdvisor();
      announce(T.loadFail);
      return;
    }
    currentId = id;
    try { window.history.replaceState(null, '', '?c=' + encodeURIComponent(id)); } catch (e) { /* ignore */ }
    renderMessages(res.body.messages || []);
    /* Not waited for: what is on the page can be used at once. Until send() ends,
       a press on "Try again" does nothing. */
    loadConversations();
  }

  /* Returns the id, or null having already explained why. A bare null made every
     failure here — including a rate limit carrying a precise wait — surface as the
     generic "could not send", with no countdown and a live button. */
  async function ensureConversation() {
    if (currentId) return currentId;
    const res = await api(cfg.urls.create, { method: 'POST', body: JSON.stringify({}) });
    if (res.status === 429) {
      showComposerError(waitMessage(res.retryAfter));
      holdSend(res.retryAfter);
      return null;
    }
    if (res.status === 503 && res.retryAfter) {
      /* The previous question is still being answered: the server says so. */
      showComposerError((res.body && res.body.error) || T.sendFail);
      holdSend(res.retryAfter);
      return null;
    }
    if (!res.ok || !res.body) {
      showComposerError(res.status === 0 ? T.offline : T.sendFail);
      return null;
    }
    currentId = res.body.conversation.id;
    return currentId;
  }

  /* Says how long, in whole minutes when it is long enough that seconds would be
     noise, because "try again later" and a disabled button is a dead end. */
  function waitMessage(seconds) {
    const wait = Math.max(1, Number(seconds) || 1);
    if (wait >= 90) {
      const minutes = Math.ceil(wait / 60);
      return AR
        ? `تم بلوغ الحد المؤقت لعدد الأسئلة. مدة الانتظار التقريبية بالدقائق: ${minutes}.`
        : `That is a lot of questions. You can try again in about ${minutes} minutes.`;
    }
    return AR
      ? `تم بلوغ الحد المؤقت لعدد الأسئلة. مدة الانتظار بالثواني: ${wait}.`
      : `That is a lot of questions. You can try again in ${wait} seconds.`;
  }

  /* Keeps Send disabled for the stated wait, so the interface and the server agree
     about what is possible. */
  let holdTimer = null;
  function holdSend(seconds) {
    const wait = Math.max(1, Number(seconds) || 1);
    sendBtn.disabled = true;
    if (holdTimer) clearTimeout(holdTimer);
    holdTimer = setTimeout(function () {
      holdTimer = null;
      if (!busy) sendBtn.disabled = false;
    }, wait * 1000);
  }

  function setBusy(state) {
    busy = state;
    /* A held Send stays held: re-enabling it when a request finishes would offer
       the student a button the server is still refusing. */
    sendBtn.disabled = state || holdTimer !== null;
    questionEl.disabled = state;
    formEl.classList.toggle('is-busy', state);
    sendBtn.setAttribute('aria-busy', String(state));
    messagesEl.setAttribute('aria-busy', String(state));
    if (state) announce(T.thinking);
    else if (!composerErrorEl || composerErrorEl.hidden) announce('');
  }

  function showComposerError(text) {
    if (!composerErrorEl) return;
    composerErrorEl.textContent = text;
    composerErrorEl.hidden = false;
    announce(text);
  }

  function clearComposerError() {
    if (!composerErrorEl) return;
    composerErrorEl.textContent = '';
    composerErrorEl.hidden = true;
  }

  function newKey() {
    if (window.crypto && window.crypto.randomUUID) return window.crypto.randomUUID();
    return String(Date.now()) + '-' + Math.random().toString(16).slice(2);
  }

  async function send(text, retryToken) {
    if (busy) return;
    const question = String(text || '').trim();
    if (!question) return;

    /* Claim the busy flag BEFORE the first await. Creating a conversation is a real
       round trip, and until this moved, Send stayed enabled across it — a
       double-click made two conversations, one orphaned in the sidebar forever. */
    setBusy(true);
    /* A retry carries the failed turn's OWN token, so the server resumes that turn
       instead of storing the question again. A new question gets a fresh key, kept
       until the send is known to have landed so a lost response can be re-sent
       without asking twice. */
    const slot = 'new:' + question;
    const key = retryToken || turnKey(slot);
    try {
      const id = await ensureConversation();
      if (!id) return;  // it has already said why

      showAsStarted(true);
      if (!retryToken) {
        messagesEl.appendChild(renderMessage({
          id: 'pending', role: 'STUDENT', content: question, status: 'COMPLETED',
        }));
      }
      showThinkingMessage();

      const res = await api(withId(cfg.urls.send, 'CONVERSATION_ID', id), {
        method: 'POST',
        body: JSON.stringify({ message: question, idempotency_key: key }),
      });

      if (res.ok) {
        questionEl.value = '';
        resizeComposer();
        retryKeys.delete(slot);
        clearComposerError();
      } else if (res.status === 0) {
        /* Nothing reached the server, so the same key must be reused next time. */
        showComposerError(T.offline);
      } else if (res.status === 429) {
        /* A day limit comes with its own sentence; the short one does not. */
        showComposerError((res.body && res.body.code && res.body.error) || waitMessage(res.retryAfter));
        holdSend(res.retryAfter);
      } else if (res.status === 503 && res.retryAfter) {
        /* Load shedding. The server says how long; "try again" without the
           hold would invite a retry storm into a saturated service. */
        showComposerError((res.body && res.body.error) || T.sendFail);
        holdSend(res.retryAfter);
      } else {
        showComposerError((res.body && res.body.error) || T.sendFail);
      }

      /* Re-read the whole conversation rather than appending what we think
         happened: the stored rows are authoritative, including a failed turn.
         Skipped if the student moved to another conversation while waiting —
         yanking them back mid-read is worse than a late refresh. */
      if (currentId === id) await openConversation(id);
      else loadConversations();
    } finally {
      setBusy(false);
      /* Disabling the focused element sends focus to <body>, so without this every
         question ends with the keyboard user at the top of the document. */
      if (document.activeElement === document.body) questionEl.focus();
    }
  }

  formEl.addEventListener('submit', function (event) {
    event.preventDefault();
    send(questionEl.value, null);
  });

  document.querySelectorAll('[data-sa-example]').forEach(function (btn) {
    btn.addEventListener('click', function () {
      if (busy) return;  // the field is waiting for the answer, and is emptied by it
      questionEl.value = btn.dataset.saExample;
      resizeComposer();
      questionEl.focus();
    });
  });

  if (newChatBtn) {
    newChatBtn.addEventListener('click', async function () {
      currentId = null;
      setHistoryOpen(false, false);
      renderMessages([]);
      if (threadTitleEl) {
        threadTitleEl.textContent = '';
        writeText(threadTitleEl, newConversationTitle || T.untitled);
      }
      try { window.history.replaceState(null, '', window.location.pathname); } catch (e) { /* ignore */ }
      await loadConversations();
      questionEl.focus();
    });
  }

  /* The timetable card, drawn by the SAME function the thread uses.

     The Telegram channel sends a picture of the proposed timetable, and the
     picture has to be of THIS card — not of a second one drawn server-side. A
     Pillow or matplotlib re-implementation would be a second answer to "what does
     a timetable look like", and this codebase has already paid for that twice
     (the lecture grid duplicated in four places; three cohort classifiers
     disagreeing about " M1"). Exporting the real function means the image cannot
     drift from the screen the student is linked to, and Arabic shaping stays the
     browser's job rather than becoming ours again.

     Exposed only as a render entry point: it takes a presentation object that the
     server has already put through `normalise_presentation`, and reaches nothing
     else. */
  window.__SA_RENDER_TIMETABLE_CARD__ = renderTimetablePresentation;
  window.__SA_RENDER_GRADUATION_CARD__ = renderGraduationPresentation;

  /* A card-only page has no thread, no session and no endpoints to call. Without
     this guard the bootstrap below would fire there, request the conversation
     list unauthenticated, and paint the "could not load" state into the very
     screenshot we are taking. */
  if (cfg.cardOnly) return;

  /* A direct visit to the assistant is a fresh workspace. An existing conversation
     opens only when its id is explicit in the URL (the History drawer writes that
     id when a student selects a thread). This keeps history durable without making
     yesterday's answer look like the starting point of every new visit. */
  /* The first load, and a retry of it: the list, then the conversation the address names. */
  async function start() {
    const wanted = new URLSearchParams(window.location.search).get('c');
    const coming = !!wanted && !currentId;
    if (coming) showAsStarted(true);  // no "New session" while a named one is on its way
    if (!(await loadConversations())) {
      if (coming) showAsStarted(false);
      return;
    }
    if (coming && !currentId) await openConversation(wanted);
  }
  start();
})();
