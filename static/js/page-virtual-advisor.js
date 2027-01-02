/* page-virtual-advisor.js: the staff's own assistant.

   A question goes to two places at once. The verified data tools answer in a moment, without the
   model: the students they found stand under the question while the model is still writing, and stay
   there when it cannot be reached. The answer then brings its own evidence, which takes their place.
   Nothing is kept: the conversation lives in this page, and its last turns go with each question. */
(function () {
  'use strict';

  const cfg = window.virtualAdvisorConfig || {};
  // Every word this script writes, in the page's language (Arabic when <html lang="ar">).
  const IS_AR = document.documentElement.lang === 'ar';
  const T = {
    checkingTools: IS_AR ? 'جارٍ فحص البيانات المتحقَّق منها…' : 'Checking the verified data…',
    thinking: IS_AR ? 'جارٍ إعداد الإجابة…' : 'Preparing the answer…',
    none: IS_AR ? 'غير محدد' : 'none',
    gpa: IS_AR ? 'المعدل' : 'GPA',
    earned: IS_AR ? 'الساعات المكتسبة' : 'Earned hours',
    passed: IS_AR ? 'المقررات المجتازة' : 'Passed courses',
    registered: IS_AR ? 'المقررات المسجّلة هذا الفصل' : 'Registered this term',
    remaining: IS_AR ? 'المتطلبات المتبقية' : 'Remaining requirements',
    recommended: IS_AR ? 'المقررات الموصى بها' : 'Recommended courses',
    planned: IS_AR ? 'الفصل المخطَّط له' : 'Planned term',
    student: IS_AR ? 'الطالب' : 'Student',
    studentId: IS_AR ? 'الرقم الجامعي' : 'ID',
    name: IS_AR ? 'الاسم' : 'Name',
    program: IS_AR ? 'البرنامج' : 'Program',
    termHours: IS_AR ? 'ساعات الفصل' : 'Term hours',
    advisor: IS_AR ? 'المرشد' : 'Advisor',
    matched: IS_AR ? 'المطابقون' : 'Matched',
    shown: IS_AR ? 'المعروضون' : 'Shown',
    atLeast: (name) => (IS_AR ? `${name}، بحد أدنى` : `${name}, at least`),
    atMost: (name) => (IS_AR ? `${name}، بحد أقصى` : `${name}, at most`),
    section: IS_AR ? 'الشعبة' : 'Section',
    or: IS_AR ? ' أو ' : ' or ',
    scope: IS_AR ? 'النطاق' : 'Scope',
    scopeAll: IS_AR ? 'جميع الطلاب' : 'all students',
    scopeOwn: IS_AR ? 'الطلاب ضمن صلاحياتك' : 'the students your role covers',
    scopeNone: IS_AR ? 'لا أحد' : 'nobody',
    department: IS_AR ? 'القسم' : 'Department',
    noMatch: IS_AR ? 'لم يطابق هذا البحث أي طالب في البيانات المتحقَّق منها.' : 'No verified student matches this search.',
    noTool: IS_AR ? 'لم تكن أي أداة بيانات لازمة للإجابة الأخيرة.' : 'The last answer needed no data tool.',
    oneModel: IS_AR ? 'النماذج: 1' : '1 model',
    models: (n) => (IS_AR ? `النماذج: ${n}` : `${n} models`),
    checking: IS_AR ? 'جارٍ الفحص…' : 'Checking…',
    unreachable: IS_AR ? 'غير متاح' : 'Not reachable',
    serverUnreachable: IS_AR ? 'تعذّر الوصول إلى خادم النموذج المحلي.' : 'Local model server is not reachable.',
    autoModel: IS_AR ? 'النموذج المحمَّل تلقائيًا' : 'Auto loaded model',
    contactFailed: IS_AR ? 'تعذّر الاتصال بخادم النموذج المحلي.' : 'Could not contact local model server.',
    previewFailed: IS_AR ? 'تعذّرت معاينة البيانات المتحقَّق منها، وقد تتضمن الإجابة الأدلة مع ذلك.' : 'The verified data could not be read first. The answer may still bring its evidence.',
    noAnswer: IS_AR ? 'تعذّر على المرشد المحلي الإجابة.' : 'The local advisor could not answer.',
    requestFailed: IS_AR ? 'تعذّر إرسال الطلب إلى المرشد المحلي. يُرجى التحقق من تشغيل LM Studio ثم إعادة المحاولة.' : 'The local advisor request failed. Check LM Studio and try again.',
  };
  const TAKEN = {
    passed: IS_AR ? 'مجتاز' : 'Passed',
    studying: IS_AR ? 'قيد الدراسة' : 'Studying',
    failed: IS_AR ? 'راسب' : 'Failed',
    not_taken: IS_AR ? 'لم يُدرس' : 'Not taken',
  };
  /* What each data tool reads (core/services/virtual_advisor_capabilities.py). */
  const TOOLS = {
    find_students: IS_AR ? 'الطلاب المطابقون' : 'Students found',
    get_student_context: IS_AR ? 'السجل الأكاديمي' : 'Academic record',
    lookup_course: IS_AR ? 'البحث عن مقرر' : 'Course search',
    recommend_courses: IS_AR ? 'المقررات الموصى بها' : 'Recommended courses',
    course_choice_comparison: IS_AR ? 'مقارنة المقررات' : 'Comparison of courses',
    feasible_course_replacements: IS_AR ? 'البدائل الممكنة' : 'Possible replacements',
    recommend_feasible_course_addition: IS_AR ? 'مقرر يمكن إضافته' : 'A course to add',
    rank_current_course_drop_impact: IS_AR ? 'أثر حذف مقرر' : 'Effect of dropping a course',
    improve_current_timetable: IS_AR ? 'تحسينات الجدول' : 'Improvements of the timetable',
    course_prerequisites: IS_AR ? 'متطلبات المقرر السابقة' : 'Course prerequisites',
    course_eligibility: IS_AR ? 'من يمكنه أخذ المقرر' : 'Who can take a course',
    graduation_shortfall: IS_AR ? 'الطلاب ذوو الساعات الناقصة' : 'Students short of hours',
    portfolio_triage: IS_AR ? 'طلاب يحتاجون إلى متابعة' : 'Students who need attention',
    aggregate_demand: IS_AR ? 'الطلب على المقررات' : 'Demand for courses',
    my_progress: IS_AR ? 'التقدم في الخطة' : 'Progress in the plan',
    why_course_locked: IS_AR ? 'سبب عدم إتاحة المقرر' : 'Why a course is locked',
    graduation_progress: IS_AR ? 'التقدم نحو التخرج' : 'Progress to graduation',
    my_timetable: IS_AR ? 'الجدول الأسبوعي' : 'Weekly timetable',
    my_plan_by_term: IS_AR ? 'الخطة حسب الفصول' : 'Plan by term',
    my_advisor: IS_AR ? 'المرشد الأكاديمي' : 'Academic advisor',
    my_clash_free_sections: IS_AR ? 'شعب من دون تعارض' : 'Sections without clashes',
    build_my_timetable: IS_AR ? 'جدول مقترح' : 'Proposed timetable',
    build_timetable_proposal: IS_AR ? 'جداول مقترحة' : 'Proposed timetables',
    policy_lookup: IS_AR ? 'لوائح الجامعة' : 'University regulations',
  };

  const words = window.advisorWords(IS_AR);
  const workEl = document.querySelector('.va-work');
  const messagesEl = q('vaMessages');
  const emptyEl = q('vaEmpty');
  const formEl = q('vaForm');
  const questionEl = q('vaQuestion');
  const sendBtn = q('vaSend');
  const studentEl = q('vaStudentId');
  const modelEl = q('vaModel');
  const resultsEl = q('vaToolResults');
  const history = [];
  let lastToolRows = [];
  /* The question being answered, until its answer is here or the session is over. */
  let asking = null;

  /* An element with its class and what stands in it: text, other elements, or nothing. */
  function el(tag, className, ...inside) {
    const node = document.createElement(tag);
    if (className) node.className = className;
    node.append(...inside.filter((one) => one != null));
    return node;
  }

  /* A code, a number or an address: left to right in any sentence. */
  function latin(value) {
    const node = el('bdi', '', String(value));
    node.dir = 'ltr';
    return node;
  }

  function icon(name, size) {
    const host = document.createElement('span');
    host.innerHTML = safeHtml`${uiIcon(name, size)}`;
    return host.firstElementChild;
  }

  function fact(name, ...value) {
    return el('div', '', el('dt', '', name), el('dd', '', ...value));
  }

  /* `detail` is a technical name (an exception class) that the server sends with an Arabic
     sentence: it stays Latin, after the sentence. */
  function sentence(text, detail) {
    const node = el('p', '', text);
    if (detail) node.append(' (', latin(detail), ').');
    return node;
  }

  /* An English name in capitals, as the pages write it (core/services/readable_names.py). */
  function personName(name) {
    const text = String(name ?? '').replace(/\s+/g, ' ').trim();
    if (!/[A-Z]/.test(text) || text !== text.toUpperCase()) return text;
    return text.replace(/[A-Z]+(?:['\u2019][A-Z]+)*/g, (part) => part[0] + part.slice(1).toLowerCase());
  }

  /* ── the conversation ── */
  function add(article) {
    emptyEl.remove();
    workEl.classList.add('has-messages');
    messagesEl.append(article);
    messagesEl.scrollTop = messagesEl.scrollHeight;
    return article;
  }

  function setBusy(busy) {
    sendBtn.disabled = busy;
    formEl.classList.toggle('is-busy', busy);
  }

  function waiting() {
    return add(el('article', 'va-message sa-thinking-message', el('div', 'va-bubble', el('span', '', T.checkingTools))));
  }

  /* The answer takes the place of the line that said it was coming. */
  function answer(article, body) {
    article.className = 'va-message va-message-assistant';
    article.querySelector('.va-bubble').replaceChildren(body);
    messagesEl.scrollTop = messagesEl.scrollHeight;
  }

  function failed(article, text, detail) {
    const said = sentence(text, detail);
    said.className = 'sa-para sa-error';
    answer(article, el('div', 'sa-body', said));
  }

  /* ── the evidence ── */
  function filterFacts(filters) {
    const plain = (name) => (value) => [[name, [].concat(value).join(', ')]];
    const word = (one, index) => (index ? (TAKEN[one] || one).toLowerCase() : TAKEN[one] || one);
    // One course in any of several states.
    const state = ({ course_code: code, statuses }) => [statuses.map(word).join(T.or), code];
    const WRITE = {
      name_contains: plain(T.name),
      program: plain(T.program),
      sections: plain(T.section),
      advisor_id: plain(T.advisor),
      min_earned_credits: plain(T.atLeast(T.earned)),
      max_earned_credits: plain(T.atMost(T.earned)),
      min_gpa: plain(T.atLeast(T.gpa)),
      max_gpa: plain(T.atMost(T.gpa)),
      passed_courses: plain(TAKEN.passed),
      studying_courses: plain(TAKEN.studying),
      missing_courses: plain(TAKEN.not_taken),
      course_status_any: (all) => all.map(state),
      // How many rows there are at most: said by how many are shown.
      limit: () => [],
    };
    return Object.entries(filters || {})
      .flatMap(([key, value]) => (WRITE[key] || plain(key))(value))
      .map(([name, value]) => fact(name, latin(value)));
  }

  function scopeOf(scope) {
    if (scope.scope === 'none') return [T.scopeNone];
    if (scope.departments) return [`${T.department} `, latin(scope.departments.join(', ') || '–')];
    if (scope.advisor_id) return [`${T.advisor} `, latin(scope.advisor_id)];
    return [scope.scope === 'own_area' ? T.scopeOwn : T.scopeAll];
  }

  /* The students that an answer found, with what was searched for and among whom. */
  function renderFound(result) {
    const students = result.students || [];
    const count = result.count ?? students.length;
    const facts = el('dl', '', fact(T.matched, latin(count)));
    if (students.length && students.length < count) facts.append(fact(T.shown, latin(result.returned ?? students.length)));
    facts.append(...filterFacts(result.filters), fact(T.scope, ...scopeOf(result.scope_applied || {})));
    const part = el('div', 'va-found', facts);
    if (!students.length) {
      part.append(sentence(T.noMatch));
      return part;
    }
    const cell = (name, value) => {
      const node = el('td', '', latin(value === null || value === undefined || value === '' ? '–' : value));
      if (name) node.dataset.name = name;
      return node;
    };
    const heads = [T.studentId, T.name, T.program, T.gpa, T.earned, T.termHours, T.advisor].map((name) => {
      const head = el('th', '', name);
      head.scope = 'col';
      return head;
    });
    const rows = students.map((student) => {
      const name = el('bdi', '', personName(student.name) || '–');
      return el('tr', '',
        cell('', student.student_id),
        el('td', 'va-found-name', name),
        cell('', `${student.program || ''} ${student.section || ''}`.trim()),
        cell(T.gpa, student.gpa),
        cell(T.earned, student.total_earned_credits),
        cell(T.termHours, student.current_registered_credits),
        cell(T.advisor, student.advisor_id));
    });
    const wrap = el('div', 'table-wrap', el('table', 'table', el('thead', '', el('tr', '', ...heads)), el('tbody', '', ...rows)));
    wrap.tabIndex = 0;
    wrap.setAttribute('role', 'region');
    wrap.setAttribute('aria-label', TOOLS.find_students);
    part.append(wrap);
    return part;
  }

  function csvRows(result) {
    if (result.tool !== 'find_students') return [];
    return (result.students || []).map((student) => ({
      student_id: student.student_id || '',
      name: student.name || '',
      program: student.program || '',
      section: student.section || '',
      status: student.status || '',
      gpa: student.gpa ?? '',
      total_earned_credits: student.total_earned_credits ?? '',
      current_registered_credits: student.current_registered_credits ?? '',
      advisor_id: student.advisor_id || '',
    }));
  }

  /* One thing that was read: its name, and behind it what it gave, as it was given. */
  function renderTool(result) {
    const name = TOOLS[result.tool] ? el('span', '', TOOLS[result.tool]) : el('span', '', latin(result.tool));
    if (result.tool === 'find_students') return el('li', '', el('div', 'va-tool', icon('check', 14), name));
    const raw = el('pre', 'va-tool-raw', JSON.stringify(result, null, 2));
    raw.dir = 'ltr';
    raw.tabIndex = 0;
    return el('li', '', el('details', 'sa-fold', el('summary', 'va-tool', icon('check', 14), name), raw));
  }

  /* `article`: the answer whose evidence it is. */
  function showEvidence(results, article) {
    const usable = (Array.isArray(results) ? results : []).filter((item) => item && item.ok);
    article.querySelectorAll('.va-found').forEach((part) => part.remove());
    article.append(...usable.filter((result) => result.tool === 'find_students').map(renderFound));
    lastToolRows = usable.flatMap(csvRows);
    q('vaEvidence').hidden = false;
    q('vaEvidenceCount').textContent = usable.length || '';
    resultsEl.replaceChildren(usable.length ? el('ul', 'va-tools', ...usable.map(renderTool)) : sentence(T.noTool));
    offerDownload();
  }

  function offerDownload() {
    q('vaDownload').hidden = !lastToolRows.length;
    q('vaDownloadResults').disabled = !lastToolRows.length;
  }

  function escCsv(value) {
    const text = String(value ?? '');
    if (!/[",\n]/.test(text)) return text;
    return `"${text.replace(/"/g, '""')}"`;
  }

  function downloadToolCsv() {
    if (!lastToolRows.length) return;
    const headers = Object.keys(lastToolRows[0]);
    const csv = [
      headers.join(','),
      ...lastToolRows.map((row) => headers.map((key) => escCsv(row[key])).join(',')),
    ].join('\n');
    const url = URL.createObjectURL(new Blob([csv], { type: 'text/csv;charset=utf-8' }));
    const link = el('a');
    link.href = url;
    link.download = 'virtual-advisor-results.csv';
    document.body.append(link);
    link.click();
    link.remove();
    URL.revokeObjectURL(url);
  }

  /* ── whose student it is about ── */
  const field = (id) => q(id).value.trim();

  function showFor() {
    q('vaFor').textContent = field('vaStudentId') || T.none;
  }

  function showWho(yes) {
    q('vaWho').hidden = !yes;
    q('vaStudentFields').hidden = yes;
  }

  /* What an answer knew of the student, unless another one has been named since. */
  function showStudent(summary, name, planned) {
    if (!summary || summary.mode !== 'student' || String(summary.student_id) !== field('vaStudentId')) return;
    q('vaWhoName').replaceChildren(...(name ? [el('bdi', '', personName(name))] : [`${T.student} `, latin(summary.student_id)]));
    q('vaWhoLine').replaceChildren(...[summary.student_id, summary.program, summary.section].filter(Boolean).map(latin));
    q('vaContextSummary').replaceChildren(
      ...[
        [T.gpa, summary.gpa],
        [T.earned, summary.total_earned_credits],
        [T.passed, summary.passed_count ?? 0],
        [T.registered, summary.current_registration_count ?? summary.studying_count ?? 0],
        [T.remaining, summary.remaining_requirement_count],
        [T.recommended, summary.recommendation_count ?? 0],
      ].map(([label, value]) => fact(label, latin(value ?? '–'))),
      ...(planned ? [fact(T.planned, planned)] : []),
    );
    showWho(true);
  }

  /* ── the model ── */
  function setStatus(tone, word) {
    const status = q('vaStatus');
    status.className = `pill-status ${tone}`;
    status.textContent = word;
  }

  function modelAway(text, detail) {
    setStatus('pill-r', T.unreachable);
    q('vaNoModelWhy').replaceChildren(sentence(text, detail));
    q('vaNoModel').hidden = false;
  }

  async function refreshModels() {
    setStatus('pill-muted', T.checking);
    try {
      const res = await fetch(cfg.healthUrl, { headers: { Accept: 'application/json' } });
      const data = await res.json();
      if (!data.ok) {
        modelAway(data.error_display || data.error || T.serverUnreachable, data.error_display ? data.error_detail : '');
        return;
      }
      q('vaNoModel').hidden = true;
      setStatus('pill-g', data.models.length === 1 ? T.oneModel : T.models(data.models.length));
      const current = modelEl.value;
      modelEl.replaceChildren(new Option(T.autoModel, ''), ...data.models.map((one) => new Option(one.id, one.id)));
      modelEl.value = current;
      if (modelEl.selectedIndex < 0) modelEl.value = '';
    } catch (err) {
      modelAway(T.contactFailed);
    }
  }

  /* ── a question ── */
  function post(url, body, signal) {
    return fetch(url, {
      method: 'POST',
      headers: {
        Accept: 'application/json',
        'Content-Type': 'application/json',
        'X-CSRFToken': cfg.csrfToken,
      },
      body: JSON.stringify(body),
      signal,
    });
  }

  async function submitQuestion(event) {
    event.preventDefault();
    const message = questionEl.value.trim();
    if (!message || asking) return;

    // The model answers in Arabic as soon as the question has an Arabic letter.
    const language = /[\u0600-\u06FF]/.test(message) ? 'ar' : 'en';
    const payload = {
      message,
      student_id: field('vaStudentId') || null,
      academic_year: field('vaAcademicYear') || null,
      term: field('vaTerm') || null,
      model: modelEl.value,
      history: history.slice(-8),
    };
    const turn = new AbortController();
    asking = turn;
    add(el('article', 'va-message va-message-user', el('div', 'va-bubble', words.renderBody(message, language))));
    history.push({ role: 'user', content: message });
    questionEl.value = '';
    fitQuestion();
    setBusy(true);
    const article = waiting();
    // The search may be later than the model. What it found is shown as long as no answer has brought
    // its own evidence, and no other question stands below it.
    let answered = false;
    const wanted = () => !answered && article === messagesEl.lastElementChild;

    post(cfg.toolPreviewUrl, { message }, turn.signal)
      .then((res) => res.json())
      .then((data) => {
        if (!wanted()) return;
        if (asking === turn) article.querySelector('.va-bubble > span').textContent = T.thinking;
        if (!data || !data.ok || !data.tool_results.length) return;
        // Who reads the end of the conversation goes on reading its end.
        const atEnd = messagesEl.scrollHeight - messagesEl.scrollTop - messagesEl.clientHeight < 8;
        showEvidence(data.tool_results, article);
        if (atEnd) messagesEl.scrollTop = messagesEl.scrollHeight;
      })
      .catch(() => {
        if (!wanted()) return;
        q('vaEvidence').hidden = false;
        q('vaEvidenceCount').textContent = '';
        resultsEl.replaceChildren(sentence(T.previewFailed));
      });

    try {
      const res = await post(cfg.chatUrl, payload, turn.signal);
      const data = await res.json();
      if (!res.ok || !data.ok) {
        failed(article, data.error_display || data.error || T.noAnswer, data.error_display ? data.error_detail : '');
        return;
      }
      answered = true;
      answer(article, words.renderBody(data.answer, language));
      history.push({ role: 'assistant', content: data.answer });
      const planned = payload.academic_year && payload.term
        ? (IS_AR ? `الفصل ${payload.term}، ${payload.academic_year}` : `Term ${payload.term}, ${payload.academic_year}`) : '';
      showStudent(data.context_summary, data.verified_context?.student?.name, planned);
      showEvidence(data.tool_results, article);
      messagesEl.scrollTop = messagesEl.scrollHeight;
    } catch (err) {
      if (asking === turn) failed(article, T.requestFailed);
    } finally {
      if (asking === turn) {
        asking = null;
        setBusy(false);
        // A button that is switched off gives the focus away.
        if (document.activeElement === document.body) questionEl.focus();
      }
    }
  }

  /* One line that grows with the question. */
  function fitQuestion() {
    questionEl.style.height = 'auto';
    const edges = questionEl.offsetHeight - questionEl.clientHeight;
    questionEl.style.height = `${Math.min(questionEl.scrollHeight + edges, 144)}px`;
  }

  function newSession() {
    asking?.abort();
    asking = null;
    setBusy(false);
    history.length = 0;
    lastToolRows = [];
    messagesEl.replaceChildren(emptyEl);
    workEl.classList.remove('has-messages');
    q('vaEvidence').hidden = true;
    resultsEl.replaceChildren();
    offerDownload();
    questionEl.focus();
  }

  /* ── the panel: beside the conversation, or a drawer over it ── */
  const panelEl = q('vaPanel');
  const openBtn = q('vaPanelOpen');
  const drawerView = window.matchMedia('(max-width: 1024px)');

  function showPanel(open, next) {
    const shown = drawerView.matches && open;
    if (drawerView.matches) panelEl.setAttribute('aria-hidden', String(!shown));
    else panelEl.removeAttribute('aria-hidden');
    openBtn.setAttribute('aria-expanded', String(shown));
    next?.focus();
  }

  showPanel(false);
  drawerView.addEventListener('change', () => showPanel(false));
  openBtn.addEventListener('click', () => showPanel(true, field('vaStudentId') ? q('vaPanelClose') : studentEl));
  for (const id of ['vaPanelClose', 'vaPanelBack']) q(id).addEventListener('click', () => showPanel(false, openBtn));
  panelEl.addEventListener('keydown', (event) => {
    if (event.defaultPrevented || !drawerView.matches) return;
    if (event.key === 'Escape') showPanel(false, openBtn);
    else if (event.key === 'Enter' && event.target.matches('.va-fields input')) showPanel(false, questionEl);
  });

  /* A phone has room for the first words of the hint only. */
  const narrowView = window.matchMedia('(max-width: 560px)');
  const longHint = questionEl.placeholder;
  function fitHint() {
    questionEl.placeholder = narrowView.matches ? questionEl.dataset.shortPlaceholder : longHint;
  }
  fitHint();
  narrowView.addEventListener('change', fitHint);

  studentEl.addEventListener('input', showFor);
  q('vaChange').addEventListener('click', () => {
    showWho(false);
    studentEl.focus();
    studentEl.select();
  });
  q('vaRefreshModels').addEventListener('click', refreshModels);
  q('vaTryModel').addEventListener('click', refreshModels);
  for (const id of ['vaClear', 'vaClearHere']) q(id).addEventListener('click', newSession);
  q('vaDownloadResults').addEventListener('click', downloadToolCsv);
  document.querySelectorAll('[data-va-example]').forEach((button) => {
    button.addEventListener('click', () => {
      questionEl.value = button.dataset.vaExample;
      fitQuestion();
      questionEl.focus();
    });
  });
  questionEl.addEventListener('input', fitQuestion);
  questionEl.addEventListener('keydown', (event) => {
    if (event.key !== 'Enter' || event.shiftKey || event.isComposing) return;
    event.preventDefault();
    formEl.requestSubmit(sendBtn);
  });
  formEl.addEventListener('submit', submitQuestion);
  showFor();
  fitQuestion();
  refreshModels();
})();
