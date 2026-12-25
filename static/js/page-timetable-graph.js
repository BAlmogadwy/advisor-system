(function () {
  const cfg = window.twGraphConfig || {};
  const $ = id => document.getElementById(id);
  const PLAN_EDGE_TYPES = new Set([
    'HAS_PROGRAM',
    'HAS_PLAN_TERM',
    'HAS_GROUP',
    'SCHEDULES_COURSE',
    'HAS_SECTION',
    'HAS_ENROLLED_STUDENT',
  ]);
  const PLAN_CHILD_LABELS = {
    TTScenario: 'programs',
    TTProgram: 'terms',
    TTPlanTerm: 'groups',
    TTBoard: 'courses',
    TTCourse: 'sections',
    TTSection: 'students',
  };
  const state = {
    scenarios: [],
    selectedScenarioId: String(cfg.initialScenario || ''),
    summary: null,
    graphMode: 'plan',
    graphData: { nodes: [], edges: [] },
    graphLayout: new Map(),
    graphDrag: null,
    graphViewer: null,
    graphSelection: { item: null, isEdge: false },
    pendingFocusNodeId: '',
    sectionOps: new Map(),
    planFilters: {
      program: '',
      planTerm: '',
      includeStudents: true,
      options: { programs: [], terms_by_program: {} },
    },
    planExplore: {
      expanded: new Set(),
      selectedNodeId: '',
      childrenByParent: new Map(),
      parentByChild: new Map(),
      preferredParentByChild: new Map(),
    },
  };

  /* The page's words. The Arabic ones are safeHtml where a number, a code or a
     Latin name stands inside them, so that it keeps its own direction (<bdi>). */
  const IS_AR = document.documentElement.lang === 'ar';
  const say = (en, ar) => (IS_AR ? ar : en);
  const bdi = value => safeHtml`<bdi>${value}</bdi>`;
  const ltr = value => safeHtml`<bdi dir="ltr">${value}</bdi>`;
  /* For an <option> or a tooltip, which hold no <bdi>: the same, in characters. */
  const isolate = value => (IS_AR ? `\u2068${value}\u2069` : String(value));
  function put(target, message) {
    /* One child, so that a flex box keeps the spaces around a <bdi>. */
    if (safeHtml.isSafe(message)) target.innerHTML = safeHtml`<span>${message}</span>`;
    else target.textContent = message;
  }

  const T = IS_AR ? {
    type: 'النوع', id: 'المعرّف', source: 'المصدر', target: 'الهدف', treePath: 'المسار في الشجرة',
    node: 'العقدة', relationship: 'العلاقة', parent: 'الأصل', selection: 'العنصر المحدد',
    noNodeSelected: 'لم تُحدد عقدة', selectHint: 'اختر عقدة أو علاقة لمعرفة سبب وجودها.',
    selectedItem: 'العنصر المحدد', edgeDefault: 'علاقة في مخطط السيناريو المختار.',
    nodeDefault: 'عقدة في مخطط السيناريو المختار.', commonDemand: 'طلاب لديهم طلب مشترك على المقررين',
    focusSource: 'الانتقال إلى المصدر', focusTarget: 'الانتقال إلى الهدف', focusParent: 'الانتقال إلى الأصل',
    expandNode: 'توسيع العقدة', collapseBranch: 'طي الفرع', fitGraph: 'ملاءمة المخطط', safeSlots: 'الأوقات الآمنة',
    openSplit: 'فتح المقارنة المقسومة', relationshipEnds: 'طرفا العلاقة', treeNavigation: 'التنقل في الشجرة',
    connected: 'الأدلة المرتبطة', sectionOps: 'إجراءات الشعبة', noPlacement: 'لا يوجد موضع مرتبط بهذه الشعبة.',
    section: 'الشعبة', readOnly: 'توصيات للقراءة فقط', loadSlots: 'تحميل أوقات النقل الآمنة',
    loadingSlots: 'جارٍ تحميل أوقات النقل الآمنة...', retry: 'إعادة المحاولة', currentImpact: 'الأثر الحالي',
    noCandidates: 'لا توجد خيارات للنقل.', refresh: 'تحديث', recalculate: 'إعادة حساب الأوقات الآمنة',
    preview: 'معاينة', critical: 'حرجة', warnings: 'تحذيرات', students: 'الطلاب', improves: 'التحسن',
    movePreview: 'معاينة النقل', current: 'الحالي', after: 'بعد النقل', gain: 'المكسب',
    noEvidence: 'لا توجد أدلة تعارض لهذا الخيار.', evidence: 'دليل', noCounts: 'لا توجد صفوف بعد.',
    noSamples: 'لا توجد عينات علاقات بعد.', selectScenario: 'اختر السيناريو',
    allPrograms: 'كل البرامج', allTerms: 'كل المستويات', unassigned: 'غير معيّنة',
    /* Metric names. */
    nodes: 'العقد', relationships: 'العلاقات', courses: 'المقررات', boards: 'اللوحات', placements: 'مواضع الشعب',
  } : {
    type: 'Type', id: 'ID', source: 'Source', target: 'Target', treePath: 'Tree path',
    node: 'Node', relationship: 'Relationship', parent: 'Parent', selection: 'Selection',
    noNodeSelected: 'No node selected', selectHint: 'Select a node or relationship to inspect why it exists.',
    selectedItem: 'Selected item', edgeDefault: 'Graph relationship from the selected scenario.',
    nodeDefault: 'Graph node from the selected scenario.', commonDemand: 'Students with common course demand',
    focusSource: 'Focus Source', focusTarget: 'Focus Target', focusParent: 'Focus Parent',
    expandNode: 'Expand Node', collapseBranch: 'Collapse Branch', fitGraph: 'Fit Graph', safeSlots: 'Safe Slots',
    openSplit: 'Open Split Workspace', relationshipEnds: 'Relationship Ends', treeNavigation: 'Tree Navigation',
    connected: 'Connected Evidence', sectionOps: 'Section Operations', noPlacement: 'No placement id is attached to this section.',
    section: 'Section', readOnly: 'Read-only recommender', loadSlots: 'Load safe move slots',
    loadingSlots: 'Loading safe move slots...', retry: 'Retry', currentImpact: 'Current impact',
    noCandidates: 'No move candidates returned.', refresh: 'Refresh', recalculate: 'Recalculate safe slots',
    preview: 'Preview', critical: 'Critical', warnings: 'Warnings', students: 'Students', improves: 'Improves',
    movePreview: 'Move Preview', current: 'Current', after: 'After', gain: 'Gain',
    noEvidence: 'No conflict evidence for this candidate.', evidence: 'Evidence', noCounts: 'No rows yet.',
    noSamples: 'No relationship samples yet.', selectScenario: 'Select scenario',
    allPrograms: 'All programs', allTerms: 'All terms', unassigned: 'UNASSIGNED',
    nodes: 'Nodes', relationships: 'Relationships', courses: 'Courses', boards: 'Boards', placements: 'Placements',
  };

  /* What the server writes in English, in the page's words. Anything not listed
     (a name, a code, a graph type such as TTSection in a list) is left as it is. */
  const AR_DAYS = { SUN: 'الأحد', MON: 'الاثنين', TUE: 'الثلاثاء', WED: 'الأربعاء', THU: 'الخميس', FRI: 'الجمعة', SAT: 'السبت' };
  const AR_WORDS = {
    /* Names of details. */
    'Program': 'البرنامج', 'Group': 'المجموعة', 'Credits earned': 'الساعات المكتسبة', 'Current credits': 'الساعات المسجلة حالياً',
    'GPA': 'المعدل', 'Plan term': 'المستوى', 'Term': 'المستوى', 'Target students': 'العدد المستهدف من الطلاب',
    'Board type': 'نوع اللوحة', 'Course': 'المقرر', 'Name': 'الاسم', 'Section': 'الشعبة', 'Placement': 'موضع الشعبة',
    'Board': 'اللوحة', 'Day': 'اليوم', 'Time': 'الوقت', 'Room': 'القاعة', 'Instructor': 'المدرس', 'Capacity': 'السعة',
    'Registered': 'المسجلون', 'Locked': 'مقفل', 'Start': 'البداية', 'End': 'النهاية', 'Kind': 'الصنف', 'Severity': 'الشدة',
    'Shared students': 'الطلاب المشتركون', 'Students with common course demand': 'طلاب لديهم طلب مشترك على المقررين',
    'Visible children': 'العناصر التابعة الظاهرة', 'Hidden children': 'العناصر التابعة المخفية', 'Expanded': 'موسّعة',
    /* Values. */
    'Yes': 'نعم', 'No': 'لا', 'true': 'نعم', 'false': 'لا', 'critical': 'حرجة', 'warning': 'تحذير', 'standard': 'عادية',
    'primary': 'أساسي', 'visitor': 'زائر', 'plan_navigation': 'تنقل في الخطة',
    'board_roster_course_match': 'تطابق قائمة اللوحة مع المقرر', 'overlaps': 'تداخل زمني',
    'instructor_clashes': 'تعارض مدرس', 'room_clashes': 'تعارض قاعة',
    'cross_board_student_clash': 'تداخل طلب المقررات بين اللوحات', 'draft': 'مسودة', 'published': 'منشور',
    'board roster + student course evidence': 'قائمة اللوحة وبيانات مقررات الطلاب',
    'Potential cross-board course-demand overlap': 'تداخل محتمل في طلب المقررات بين اللوحات',
    'Potential course-demand overlap': 'تداخل محتمل في طلب المقررات',
    'Common course demand overlaps in time across boards. Assignment to both sections has not been confirmed.':
      'يتداخل في الوقت طلب مشترك على المقررين بين اللوحات. ولم يتأكد تسجيل الطلاب في الشعبتين.',
    /* Kinds of node, and the two renderers. */
    'TTScenario': 'السيناريو', 'TTProgram': 'البرنامج', 'TTPlanTerm': 'المستوى', 'TTGroup': 'المجموعة',
    'TTBoard': 'اللوحة', 'TTCourse': 'المقرر', 'TTSection': 'الشعبة', 'TTStudent': 'الطالب', 'TTSlot': 'الوقت',
    'TTRoom': 'القاعة', 'TTInstructor': 'المدرس', 'plan': 'عرض الخطة', 'clashes': 'التعارضات',
    'students': 'الطلاب', 'placements': 'مواضع الشعب',
    /* Move candidates. */
    'Best': 'الأفضل', 'Least bad': 'الأقل ضرراً', 'Clean': 'بلا تعارض', 'Risky': 'فيه مخاطرة', 'Avoid': 'يُتجنب',
    'clean': 'بلا تعارض', 'risky': 'فيه مخاطرة', 'avoid': 'يُتجنب', 'Candidate': 'خيار',
    'Best pattern': 'أفضل نمط', 'Least bad pattern': 'أقل الأنماط ضرراً', 'Clean pattern': 'نمط بلا تعارض',
    'Risky pattern': 'نمط فيه مخاطرة',
  };
  Object.assign(AR_WORDS, AR_DAYS);
  const known = value => Object.prototype.hasOwnProperty.call(AR_WORDS, value);
  /* For what only the server writes: a type, a status, the name of a detail. */
  const word = value => (IS_AR && known(value) ? AR_WORDS[value] : String(value));
  /* Where a word of the server's or somebody's data can stand. */
  const wordOrData = value => (IS_AR && !known(value) ? bdi(value) : word(value));

  /* "SUN 08:00-09:00": the day in words, the hours kept left to right. */
  const AR_WHEN = /\b(SUN|MON|TUE|WED|THU|FRI|SAT) (\d\d:\d\d(?:-\d\d:\d\d)?)/g;
  function arText(text) {
    const parts = String(text).split(AR_WHEN);
    const out = [];
    for (let i = 0; i < parts.length; i += 3) {
      /* The space and the bar beside a day stay outside the <bdi>, or they change sides. */
      const [, words, gap] = /^(.*?)([\s|]*)$/.exec(parts[i]);
      if (words) out.push(bdi(words), gap);
      if (i + 2 < parts.length) out.push(safeHtml`${AR_DAYS[parts[i + 1]]} ${ltr(parts[i + 2])}`);
    }
    return safeHtml`${out}`;
  }

  /* A programme's code, or several with commas: never the name of a course. */
  const CODES = '[A-Z]{2,4}\\d?(?:, ?[A-Z]{2,4}\\d?)*';
  const WHEN = '(?:SUN|MON|TUE|WED|THU|FRI|SAT) \\d\\d:\\d\\d(?:-\\d\\d:\\d\\d)?';

  /* What the server says about a move. Only for that: a name is data. */
  const AR_EVIDENCE = [
    [/^Same course section (.+)$/, m => safeHtml`شعبة من المقرر نفسه: ${bdi(m[1])}`],
    [/^(\d+) students also need (.+)$/, m => safeHtml`طلاب يحتاجون أيضاً إلى ${bdi(m[2])}: ${bdi(m[1])}`],
    [/^Instructor clash: (.+)$/, m => safeHtml`تعارض مدرس: ${bdi(m[1])}`],
    [/^Room clash: (.+)$/, m => safeHtml`تعارض قاعة: ${bdi(m[1])}`],
    [/^Room occupied on (.+): (.+)$/, m => safeHtml`القاعة ${bdi(m[2])} مشغولة في اللوحة ${bdi(boardName(m[1]))}`],
    [/^Same-board overlap at (.+)$/, m => safeHtml`تداخل في اللوحة نفسها: ${arText(m[1])}`],
    [new RegExp(`^(.+) is at (${WHEN})$`), m => safeHtml`موعد ${bdi(m[1])}: ${arText(m[2])}`],
    [/^(.+) already uses this room$/, m => safeHtml`هذه القاعة تستخدمها ${bdi(m[1])}`],
    [new RegExp(`^(.+) at (${WHEN})$`), m => safeHtml`${bdi(boardName(m[1]))}: ${arText(m[2])}`],
  ];
  function evidenceText(text) {
    const value = String(text);
    if (!IS_AR) return value;
    if (known(value)) return AR_WORDS[value];
    for (const [pattern, arabic] of AR_EVIDENCE) {
      const match = pattern.exec(value);
      if (match) return arabic(match);
    }
    return arText(value);
  }

  /* The server's line under a node's name, by the kind of node. */
  function nodeDetail(node) {
    const value = String(node.detail);
    if (!IS_AR) return value;
    let match;
    if (node.type === 'TTBoard' && (match = /^Term (\d+|-) \| (.*)$/.exec(value))) {
      return safeHtml`المستوى ${bdi(match[1])} | ${bdi(match[2])}`;
    }
    if (node.type === 'TTPlanTerm' && (match = new RegExp(`^Program (${CODES})$`).exec(value))) {
      return safeHtml`البرنامج ${bdi(match[1])}`;
    }
    if (node.type === 'TTSection' && (match = new RegExp(`^(?:(.*) \\| )?(${WHEN})$`).exec(value))) {
      return match[1] ? safeHtml`${bdi(match[1])} | ${arText(match[2])}` : arText(match[2]);
    }
    return bdi(value);
  }

  /* "AI Term 3" and "Term 3" are labels the server makes; any other is a name. */
  const TERM_LABEL = new RegExp(`^(${CODES} )?Term (\\d+)$`);
  function boardName(label) {
    return IS_AR ? String(label).replace(TERM_LABEL, '$1المستوى $2') : String(label);
  }
  function nodeName(node) {
    const label = node.label || node.id;
    return node.type === 'TTBoard' || node.type === 'TTPlanTerm' ? boardName(label) : label;
  }

  /* A failed request: the reasons the server is known to give, else what it sent. */
  const AR_PROBLEMS = {
    'Python neo4j driver is not installed.': safeHtml`برنامج تشغيل <bdi>neo4j</bdi> غير مثبت.`,
    'Set NEO4J_PASSWORD to enable graph sync.': safeHtml`اضبط <bdi>NEO4J_PASSWORD</bdi> لتفعيل مزامنة المخطط.`,
    'Install the neo4j Python driver to enable graph sync.': safeHtml`ثبّت برنامج تشغيل <bdi>neo4j</bdi> لتفعيل مزامنة المخطط.`,
    'Neo4j connection is ready.': safeHtml`الاتصال مع <bdi>Neo4j</bdi> جاهز.`,
  };
  function problem(text) {
    if (!IS_AR) return text;
    return AR_PROBLEMS[text] || safeHtml`تعذّر تنفيذ الطلب: ${ltr(text)}`;
  }

  function esc(value) {
    return String(value ?? '').replace(/[&<>"']/g, ch => ({
      '&': '&amp;',
      '<': '&lt;',
      '>': '&gt;',
      '"': '&quot;',
      "'": '&#39;',
    }[ch]));
  }

  async function api(url, options = {}) {
    const headers = {
      'X-CSRFToken': cfg.csrfToken || '',
      ...(options.headers || {}),
    };
    const res = await fetch(url, { ...options, headers });
    const data = await res.json().catch(() => ({}));
    if (!res.ok || data.ok === false) {
      const message = data.error?.message || `${res.status} ${res.statusText}`;
      throw new Error(message);
    }
    return data;
  }

  function setBusy(buttonId, busy) {
    const button = $(buttonId);
    if (!button) return;
    button.disabled = Boolean(busy);
    button.classList.toggle('is-busy', Boolean(busy));
  }

  function setScenarioStatus(label, tone = 'idle') {
    const pill = $('tgScenarioStatus');
    if (!pill) return;
    pill.textContent = label;
    pill.dataset.tone = tone;
  }

  function setStatusMessage(message) {
    const target = $('tgNeo4jMessage');
    if (target) put(target, message);
  }

  function setGraphToolStatus(message, tone = '') {
    const target = $('tgGraphToolStatus');
    if (!target) return;
    put(target, message);
    if (tone) {
      target.dataset.tone = tone;
    } else {
      delete target.dataset.tone;
    }
  }

  function urlFor(template, scenarioId) {
    return String(template || '').replace('__SCENARIO_ID__', encodeURIComponent(scenarioId));
  }

  function workspaceContextUrl(path, boardId = '') {
    const params = new URLSearchParams();
    if (state.selectedScenarioId) params.set('scenario', state.selectedScenarioId);
    if (boardId) params.set('board', String(boardId));
    return `${path}${params.size ? '?' + params.toString() : ''}`;
  }

  function updateWorkspaceContextLinks() {
    const workspace = $('tgWorkspaceLink');
    const mri = $('tgMriLink');
    if (workspace) workspace.href = workspaceContextUrl('/timetable-workspace/');
    if (mri) mri.href = workspaceContextUrl('/timetable-workspace/mri/');
  }

  function graphBoardContext(item) {
    const explicit = item?.board_id || item?.meta?.['Board ID'];
    if (explicit) return String(explicit);
    const edge = (state.graphData.edges || []).find(row => row.type === 'ON_BOARD' && row.source === item?.id);
    const attachedBoard = String(edge?.target || '').match(/^board:(\d+)$/)?.[1];
    if (attachedBoard) return attachedBoard;
    const seen = new Set();
    let node = item;
    while (node && !seen.has(node.id)) {
      seen.add(node.id);
      if (node.type === 'TTBoard') return String(node.id || '').match(/^board:(\d+)$/)?.[1] || '';
      node = getPlanParent(node.id);
    }
    return '';
  }

  function placementUrlFor(template, placementId) {
    return String(template || '').replace('__PLACEMENT_ID__', encodeURIComponent(placementId));
  }

  async function checkStatus() {
    try {
      const data = await api(cfg.statusUrl);
      renderStatus(data.neo4j || {});
    } catch (err) {
      renderStatus({
        configured: false,
        driver_installed: false,
        connected: false,
        uri: '-',
        database: '-',
        message: err.message,
      });
    }
  }

  function renderStatus(status) {
    const connected = Boolean(status.connected);
    const configured = Boolean(status.configured);
    const pill = $('tgNeo4jPill');
    if (pill) {
      pill.textContent = connected ? say('Connected', 'متصل')
        : configured ? say('Not connected', 'غير متصل') : say('Not configured', 'غير مهيأ');
      pill.dataset.tone = connected ? 'good' : configured ? 'warn' : 'idle';
    }
    $('tgDriver').textContent = status.driver_installed ? say('Installed', 'مثبت') : say('Missing', 'غير موجود');
    put($('tgUri'), IS_AR && status.uri ? bdi(status.uri) : status.uri || '-');
    put($('tgDatabase'), IS_AR && status.database ? bdi(status.database) : status.database || '-');
    setStatusMessage(status.message ? problem(status.message) : say('Neo4j status checked.', safeHtml`تم فحص حالة <bdi>Neo4j</bdi>.`));
  }

  async function loadScenarios() {
    setBusy('tgLoadScenarios', true);
    setScenarioStatus(say('Loading', 'جارٍ التحميل'), 'idle');
    const year = $('tgYear').value.trim();
    const term = $('tgTerm').value.trim();
    try {
      const params = new URLSearchParams();
      if (year) params.set('year', year);
      if (term) params.set('term', term);
      const data = await api(`${cfg.scenariosUrl}?${params.toString()}`);
      // One the person's roles cover only partly has a page of its own, and no graph.
      state.scenarios = (data.scenarios || []).filter(scenario => !scenario.part_url);
      renderScenarioOptions();
      if (state.selectedScenarioId) {
        await previewScenario(state.selectedScenarioId);
      } else if (state.scenarios.length) {
        state.selectedScenarioId = String(state.scenarios[0].id);
        $('tgScenario').value = state.selectedScenarioId;
        await previewScenario(state.selectedScenarioId);
      } else {
        renderEmpty(say('No scenarios found for this year and term.', 'لا توجد سيناريوهات لهذه السنة وهذا الفصل.'));
      }
    } catch (err) {
      renderEmpty(err.message ? problem(err.message) : say('Could not load scenarios.', 'تعذّر تحميل السيناريوهات.'));
    } finally {
      setBusy('tgLoadScenarios', false);
    }
  }

  function renderScenarioOptions() {
    const select = $('tgScenario');
    select.innerHTML = safeHtml`<option value="">${T.selectScenario}</option>`;
    state.scenarios.forEach(scenario => {
      const option = document.createElement('option');
      option.value = scenario.id;
      option.textContent = `${isolate(scenario.name)} (${word(scenario.status)})`;
      select.appendChild(option);
    });
    if (
      state.selectedScenarioId &&
      state.scenarios.some(scenario => String(scenario.id) === state.selectedScenarioId)
    ) {
      select.value = state.selectedScenarioId;
    } else {
      state.selectedScenarioId = '';
    }
  }

  async function previewScenario(scenarioId) {
    state.selectedScenarioId = String(scenarioId || '');
    updateWorkspaceContextLinks();
    if (!scenarioId) {
      renderEmpty(say('Select a scenario to preview its graph twin.', 'اختر سيناريو لمعاينة مخططه.'));
      return;
    }
    setBusy('tgPreview', true);
    setScenarioStatus(say('Previewing', 'جارٍ المعاينة'), 'idle');
    try {
      const data = await api(urlFor(cfg.summaryUrlTemplate, scenarioId));
      state.summary = data;
      resetPlanExplore();
      renderSummary(data);
      await loadGraphView(state.graphMode);
      setScenarioStatus(say('Preview ready', 'المعاينة جاهزة'), 'good');
    } catch (err) {
      renderEmpty(err.message ? problem(err.message) : say('Could not preview graph.', 'تعذّرت معاينة المخطط.'));
      setScenarioStatus(say('Preview failed', 'فشلت المعاينة'), 'warn');
    } finally {
      setBusy('tgPreview', false);
    }
  }

  async function syncScenario() {
    const scenarioId = $('tgScenario').value;
    if (!scenarioId) {
      renderEmpty(say('Select a scenario before syncing Neo4j.', safeHtml`اختر سيناريو قبل المزامنة مع <bdi>Neo4j</bdi>.`));
      return;
    }
    setBusy('tgSync', true);
    setScenarioStatus(say('Syncing', 'جارٍ المزامنة'), 'idle');
    try {
      const data = await api(urlFor(cfg.syncUrlTemplate, scenarioId), { method: 'POST' });
      state.summary = data;
      renderSummary(data);
      setScenarioStatus(say('Synced to Neo4j', 'تمت المزامنة'), 'good');
      setStatusMessage(say(`Neo4j sync completed at ${data.synced_at || 'now'}.`,
        safeHtml`اكتملت المزامنة مع <bdi>Neo4j</bdi>. الوقت: ${data.synced_at ? ltr(data.synced_at) : 'الآن'}.`));
      await checkStatus();
    } catch (err) {
      setScenarioStatus(say('Sync blocked', 'تعذّرت المزامنة'), 'warn');
      setStatusMessage(err.message ? problem(err.message) : say('Neo4j sync failed.', safeHtml`فشلت المزامنة مع <bdi>Neo4j</bdi>.`));
    } finally {
      setBusy('tgSync', false);
    }
  }

  function renderEmpty(message) {
    $('tgScenarioName').textContent = say('No scenario selected', 'لم يُختر سيناريو');
    $('tgMetrics').innerHTML = '';
    $('tgNodeCounts').innerHTML = '';
    $('tgRelCounts').innerHTML = '';
    $('tgSamples').innerHTML = safeHtml`<div class="tg-empty">${message}</div>`;
    put($('tgSampleCount'), say('0 rows', safeHtml`عدد الصفوف: <bdi>0</bdi>`));
    clearGraphExplorer(message);
    setScenarioStatus(say('Idle', 'في الانتظار'), 'idle');
  }

  function renderSummary(data) {
    const scenario = data.scenario || {};
    const summary = data.summary || {};
    put($('tgScenarioName'), scenario.name ? (IS_AR ? bdi(scenario.name) : scenario.name)
      : say(`Scenario ${scenario.id || ''}`, safeHtml`السيناريو ${bdi(scenario.id || '')}`));
    renderMetrics(summary);
    renderCounts('tgNodeCounts', summary.node_counts || {});
    renderCounts('tgRelCounts', summary.relationship_counts || {});
    renderSamples(data.samples?.relationships || data.relationships || []);
  }

  function renderMetrics(summary) {
    const metrics = [
      [T.nodes, summary.node_count || 0],
      [T.relationships, summary.relationship_count || 0],
      [T.students, summary.students || 0],
      [T.courses, summary.courses || 0],
      [T.boards, summary.boards || 0],
      [T.placements, summary.placements || 0],
    ];
    $('tgMetrics').innerHTML = safeHtml`${metrics.map(([label, value]) => safeHtml`
      <div class="tg-metric">
        <span>${label}</span>
        <strong>${value}</strong>
      </div>
    `)}`;
  }

  function renderCounts(targetId, counts) {
    const entries = Object.entries(counts).sort((a, b) => b[1] - a[1]);
    const target = $(targetId);
    if (!entries.length) {
      target.innerHTML = safeHtml`<div class="tg-empty small">${T.noCounts}</div>`;
      return;
    }
    target.innerHTML = safeHtml`${entries.map(([label, value]) => safeHtml`
      <div class="tg-count">
        <span>${bdi(word(label))}</span>
        <strong>${value}</strong>
      </div>
    `)}`;
  }

  function renderSamples(relationships) {
    const rows = relationships.slice(0, 18);
    put($('tgSampleCount'), say(`${rows.length} rows`, safeHtml`عدد الصفوف: ${bdi(rows.length)}`));
    if (!rows.length) {
      $('tgSamples').innerHTML = safeHtml`<div class="tg-empty">${T.noSamples}</div>`;
      return;
    }
    $('tgSamples').innerHTML = safeHtml`${rows.map(rel => {
      const props = rel.props || {};
      const detail = props.kind || props.link_type || props.source || props.program || '';
      return safeHtml`
        <div class="tg-sample-row">
          <span>${word(rel.start_label)}<b>${ltr(rel.start_key)}</b></span>
          <strong>${bdi(rel.type)}</strong>
          <span>${word(rel.end_label)}<b>${ltr(rel.end_key)}</b></span>
          ${detail ? safeHtml`<em>${wordOrData(detail)}</em>` : ''}
        </div>
      `;
    })}`;
  }

  async function loadGraphView(mode) {
    const scenarioId = $('tgScenario').value || state.selectedScenarioId;
    state.selectedScenarioId = String(scenarioId || '');
    updateWorkspaceContextLinks();
    if (!scenarioId) {
      clearGraphExplorer(say('Select a scenario to load a graph view.', 'اختر سيناريو لتحميل المخطط.'));
      return;
    }
    state.graphMode = mode || 'clashes';
    try {
      const limit = state.graphMode === 'plan' ? 900 : 90;
      const params = new URLSearchParams({
        mode: state.graphMode,
        limit: String(limit),
      });
      if (state.graphMode === 'plan') {
        params.set('progressive', '1');
        if (state.planFilters.program) params.set('program', state.planFilters.program);
        if (state.planFilters.planTerm) params.set('plan_term', state.planFilters.planTerm);
        params.set('include_students', state.planFilters.includeStudents ? '1' : '0');
      }
      const url = `${urlFor(cfg.viewUrlTemplate, scenarioId)}?${params.toString()}`;
      const data = await api(url);
      state.graphData = { ...data, nodes: data.nodes || [], edges: data.edges || [] };
      state.graphSelection = { item: null, isEdge: false };
      state.pendingFocusNodeId = '';
      if (state.graphMode === 'plan') resetPlanExplore();
      renderPlanControls(data);
      renderGraphExplorer(data);
    } catch (err) {
      clearGraphExplorer(err.message ? problem(err.message) : say('Could not load graph view.', 'تعذّر تحميل المخطط.'));
    }
  }

  function renderPlanControls(data) {
    const controls = $('tgPlanControls');
    if (!controls) return;
    const isPlan = (data?.mode || state.graphMode) === 'plan';
    controls.classList.toggle('is-hidden', !isPlan);
    renderGraphTools();
    if (!isPlan) return;

    state.planFilters.options = data.filters || state.planFilters.options;
    const programs = state.planFilters.options.programs || [];
    const termsByProgram = state.planFilters.options.terms_by_program || {};
    const programSelect = $('tgPlanProgram');
    const termSelect = $('tgPlanTerm');
    if (programSelect) {
      programSelect.innerHTML = safeHtml`<option value="">${T.allPrograms}</option>${programs.map(program => (
        safeHtml`<option value="${program}" ${program === state.planFilters.program ? 'selected' : ''}>${program}</option>`
      ))}`;
    }
    if (termSelect) {
      const termSet = new Set();
      if (state.planFilters.program) {
        (termsByProgram[state.planFilters.program] || []).forEach(term => termSet.add(term));
      } else {
        Object.values(termsByProgram).forEach(terms => terms.forEach(term => termSet.add(term)));
      }
      const terms = Array.from(termSet).sort((a, b) => Number(a) - Number(b));
      termSelect.innerHTML = safeHtml`<option value="">${T.allTerms}</option>${terms.map(term => (
        safeHtml`<option value="${term}" ${term === state.planFilters.planTerm ? 'selected' : ''}>${say('Term', 'المستوى')} ${term}</option>`
      ))}`;
    }
    const studentsToggle = $('tgPlanStudents');
    if (studentsToggle) studentsToggle.checked = state.planFilters.includeStudents;
    renderTreeSummary(data);
    renderGraphTools();
  }

  function renderGraphTools() {
    const isPlan = state.graphMode === 'plan';
    const hasNodeSelection = Boolean(state.graphSelection.item && !state.graphSelection.isEdge);
    const selectedId = hasNodeSelection ? state.graphSelection.item.id : state.planExplore.selectedNodeId;
    const canExpand = isPlan && selectedId && getPlanChildren(selectedId).length && !state.planExplore.expanded.has(selectedId);
    const canCollapse = isPlan && selectedId && state.planExplore.expanded.has(selectedId);
    const expandButton = $('tgGraphExpand');
    const collapseButton = $('tgGraphCollapse');
    if (expandButton) expandButton.disabled = !canExpand;
    if (collapseButton) collapseButton.disabled = !canCollapse;
  }

  function renderTreeSummary(data) {
    const target = $('tgTreeSummary');
    if (!target) return;
    const tree = data?.tree || {};
    const counts = tree.visible_node_counts || tree.node_counts || {};
    const fullCounts = tree.source_node_counts || tree.node_counts || {};
    const parts = [
      [say('Scenarios', 'السيناريوهات'), counts.TTScenario],
      [say('Programs', 'البرامج'), counts.TTProgram],
      [say('Terms', 'المستويات'), counts.TTPlanTerm],
      [say('Groups', 'المجموعات'), counts.TTBoard],
      [say('Courses', 'المقررات'), counts.TTCourse],
      [say('Sections', 'الشعب'), counts.TTSection],
      [say('Students', 'الطلاب'), counts.TTStudent],
    ].filter(([, value]) => value);
    const totalVisible = Object.values(counts).reduce((sum, value) => sum + Number(value || 0), 0);
    const totalFull = Object.values(fullCounts).reduce((sum, value) => sum + Number(value || 0), 0);
    const hidden = Math.max(0, totalFull - totalVisible);
    const selected = state.planExplore.selectedNodeId
      ? (state.graphData.nodes || []).find(node => node.id === state.planExplore.selectedNodeId)
      : null;
    const nextCount = selected ? getPlanChildren(selected.id).length : 0;
    if (!parts.length) {
      target.textContent = say('Scenario', 'السيناريو');
      return;
    }
    if (IS_AR) {
      const list = parts.map(([label, value], index) => safeHtml`${index ? ' ← ' : ''}${label}: ${bdi(value)}`);
      put(target, safeHtml`${list}${hidden ? safeHtml` · المخفية: ${bdi(hidden)}` : ''}${selected && nextCount
        ? safeHtml` · التالي: ${childWord(selected.type)} ${bdi(nextCount)}` : ''}`);
      return;
    }
    const nextText = selected && nextCount
      ? ` · next ${nextCount} ${PLAN_CHILD_LABELS[selected.type] || 'nodes'}`
      : '';
    target.textContent = `${parts.map(([label, value]) => `${value} ${label}`).join(' -> ')}${hidden ? ` · ${hidden} hidden` : ''}${nextText}`;
  }

  /* What hangs under a node of this kind, as a plural. */
  function childWord(type) {
    const english = PLAN_CHILD_LABELS[type];
    const arabic = { programs: 'البرامج', terms: 'المستويات', groups: 'المجموعات', courses: 'المقررات', sections: 'الشعب', students: 'الطلاب' };
    return say(english, arabic[english] || 'العناصر');
  }

  function resetPlanExplore() {
    state.planExplore.expanded = new Set();
    state.planExplore.selectedNodeId = '';
    state.planExplore.childrenByParent = new Map();
    state.planExplore.parentByChild = new Map();
    state.planExplore.preferredParentByChild = new Map();
  }

  function countByType(nodes) {
    return nodes.reduce((counts, node) => {
      counts[node.type] = (counts[node.type] || 0) + 1;
      return counts;
    }, {});
  }

  function indexPlanTree(data) {
    const nodesById = new Map((data.nodes || []).map(node => [node.id, node]));
    const childrenByParent = new Map();
    const parentByChild = new Map();
    (data.edges || []).forEach(edge => {
      if (!PLAN_EDGE_TYPES.has(edge.type) || !nodesById.has(edge.source) || !nodesById.has(edge.target)) return;
      if (!childrenByParent.has(edge.source)) childrenByParent.set(edge.source, []);
      childrenByParent.get(edge.source).push(edge);
      if (!parentByChild.has(edge.target)) parentByChild.set(edge.target, edge.source);
    });
    childrenByParent.forEach(edges => {
      edges.sort((a, b) => {
        const nodeA = nodesById.get(a.target);
        const nodeB = nodesById.get(b.target);
        return String(nodeA?.label || a.target).localeCompare(String(nodeB?.label || b.target));
      });
    });
    state.planExplore.childrenByParent = childrenByParent;
    state.planExplore.parentByChild = parentByChild;
    return { nodesById, childrenByParent, parentByChild };
  }

  function getPlanRoot(data, nodesById, parentByChild) {
    return (data.nodes || []).find(node => node.type === 'TTScenario')
      || (data.nodes || []).find(node => !parentByChild.has(node.id))
      || (data.nodes || [])[0]
      || null;
  }

  function getPlanChildren(nodeId) {
    return state.planExplore.childrenByParent.get(nodeId) || [];
  }

  function buildVisiblePlanGraph(data) {
    const { nodesById, childrenByParent, parentByChild } = indexPlanTree(data);
    const root = getPlanRoot(data, nodesById, parentByChild);
    if (!root) return data;

    const visibleNodes = new Map();
    const visibleEdges = new Map();

    function addNode(nodeId) {
      const node = nodesById.get(nodeId);
      if (!node) return;
      const children = childrenByParent.get(nodeId) || [];
      visibleNodes.set(nodeId, {
        ...node,
        expanded: state.planExplore.expanded.has(nodeId),
        expandable: Boolean(children.length),
        selected: state.planExplore.selectedNodeId === nodeId,
      });
    }

    function visit(parentId) {
      if (!state.planExplore.expanded.has(parentId)) return;
      (childrenByParent.get(parentId) || []).forEach(edge => {
        visibleEdges.set(edge.id, edge);
        addNode(edge.target);
        visit(edge.target);
      });
    }

    addNode(root.id);
    visit(root.id);

    const nodes = Array.from(visibleNodes.values());
    const edges = Array.from(visibleEdges.values());
    const fullCounts = data.tree?.node_counts || countByType(data.nodes || []);
    return {
      ...data,
      nodes,
      edges,
      tree: {
        ...(data.tree || {}),
        visible_root: root.id,
        visible_node_counts: countByType(nodes),
        source_node_counts: fullCounts,
      },
    };
  }

  function expandPlanNode(nodeId) {
    const children = getPlanChildren(nodeId);
    if (!children.length || state.planExplore.expanded.has(nodeId)) return false;
    state.planExplore.expanded.add(nodeId);
    return true;
  }

  function collectPlanDescendants(nodeId, descendants = new Set()) {
    getPlanChildren(nodeId).forEach(edge => {
      if (descendants.has(edge.target)) return;
      descendants.add(edge.target);
      collectPlanDescendants(edge.target, descendants);
    });
    return descendants;
  }

  function collapsePlanBranch(nodeId) {
    if (!nodeId) return false;
    const affected = collectPlanDescendants(nodeId);
    affected.add(nodeId);
    let changed = false;
    affected.forEach(id => {
      if (state.planExplore.expanded.delete(id)) changed = true;
    });
    return changed;
  }

  function getSelectedGraphNodeId() {
    if (state.graphSelection.item && !state.graphSelection.isEdge) return state.graphSelection.item.id;
    return state.graphMode === 'plan' ? state.planExplore.selectedNodeId : '';
  }

  /* What a node is called: as the server sent it, and as this page shows it. */
  function nodeNames(node) {
    const names = [node.label || '', nodeName(node) || ''];
    if (IS_AR && node.type === 'TTScenario') names.push('السيناريو');  // the word on the canvas
    return names.map(name => String(name).toLowerCase());
  }

  function searchablePlanText(node) {
    const meta = node.meta || {};
    return [
      ...nodeNames(node),
      node.id,
      node.type,
      ...Object.values(meta),
    ].join(' ').toLowerCase();
  }

  function findPlanNode(query) {
    const needle = String(query || '').trim().toLowerCase();
    if (!needle) return null;
    const score = node => Math.min(...nodeNames(node).map(name => (
      name === needle ? 0 : name.startsWith(needle) ? 1 : name.includes(needle) ? 2 : 3)));
    const matches = (state.graphData.nodes || [])
      .filter(node => searchablePlanText(node).includes(needle))
      .sort((a, b) => score(a) - score(b)
        || String(a.label || '').toLowerCase().localeCompare(String(b.label || '').toLowerCase()));
    return matches[0] || null;
  }

  function revealPlanNode(nodeId) {
    const { parentByChild } = indexPlanTree(state.graphData);
    let current = state.planExplore.preferredParentByChild.get(nodeId) || parentByChild.get(nodeId);
    const seen = new Set();
    while (current && !seen.has(current)) {
      seen.add(current);
      state.planExplore.expanded.add(current);
      current = state.planExplore.preferredParentByChild.get(current) || parentByChild.get(current);
    }
    state.planExplore.selectedNodeId = nodeId;
    state.graphSelection = {
      item: (state.graphData.nodes || []).find(node => node.id === nodeId) || null,
      isEdge: false,
    };
    state.pendingFocusNodeId = nodeId;
    renderGraphExplorer(state.graphData);
  }

  function searchGraph() {
    const query = $('tgGraphSearch')?.value || '';
    if (!query.trim()) {
      state.graphViewer?.clearFocus?.();
      setGraphToolStatus(say('Type a node name, course, section, or student ID.', 'اكتب اسم عقدة أو مقرر أو شعبة أو رقم طالب.'), 'warn');
      return;
    }
    if (state.graphMode === 'plan') {
      const match = findPlanNode(query);
      if (!match) {
        setGraphToolStatus(say(`No plan node found for "${query.trim()}".`, safeHtml`لا توجد عقدة في الخطة تطابق ${bdi(query.trim())}.`), 'warn');
        return;
      }
      revealPlanNode(match.id);
      setGraphToolStatus(say(`Found ${match.label || match.id}. Path opened.`, safeHtml`عُثر على ${bdi(nodeName(match))} وفُتح المسار إليه.`), 'good');
      return;
    }
    /* Not the viewer's own search: it knows a node only by the label it was given. */
    const match = findPlanNode(query);
    const found = match ? state.graphViewer?.focusNode?.(match.id, true) : null;
    if (!found) {
      state.graphViewer?.cy?.nodes().removeClass('is-search-result');  // the mark of the last search
      setGraphToolStatus(say(`No visible node found for "${query.trim()}".`, safeHtml`لا توجد عقدة ظاهرة تطابق ${bdi(query.trim())}.`), 'warn');
      return;
    }
    state.graphSelection = { item: found, isEdge: false };
    renderGraphDetail(found);
    setGraphToolStatus(focused(found), 'good');
  }

  function clearGraphExplorer(message) {
    destroyGraphViewer();
    state.graphSelection = { item: null, isEdge: false };
    state.pendingFocusNodeId = '';
    $('tgExplorerNodes').innerHTML = '';
    $('tgExplorerEdges').innerHTML = '';
    const canvas = $('tgGraphCanvas');
    const svg = $('tgExplorerSvg');
    if (canvas) {
      canvas.innerHTML = '';
      canvas.classList.add('is-hidden');
    }
    if (svg) {
      svg.classList.remove('is-hidden');
    }
    const empty = $('tgExplorerEmpty');
    const shown = message || say('No graph loaded.', 'لم يُحمَّل المخطط.');
    put(empty, shown);
    empty.classList.remove('is-hidden');
    renderGraphDetail(null);
    renderGraphTools();
    setGraphToolStatus(shown, 'warn');
  }

  function renderGraphExplorer(data) {
    const viewData = state.graphMode === 'plan' ? buildVisiblePlanGraph(data) : data;
    if (state.graphMode === 'plan') renderTreeSummary(viewData);
    const graph = {
      nodes: (viewData.nodes || []).map(node => ({ ...node, label: nodeName(node) })),
      edges: (viewData.edges || []).filter(edge => edge.source && edge.target),
    };
    const empty = $('tgExplorerEmpty');
    if (!graph.nodes.length) {
      clearGraphExplorer(say('This graph lens has no rows for the selected scenario.', 'لا توجد صفوف في هذا العرض للسيناريو المختار.'));
      return;
    }
    empty.classList.add('is-hidden');
    renderGraphTools();
    if (window.TimetableCyGraphViewer && $('tgGraphCanvas')) {
      renderGraphWithCytoscape(viewData, graph);
      return;
    }
    renderGraphWithSvg(viewData, graph);
  }

  function renderGraphWithCytoscape(data, graph) {
    destroyGraphViewer();
    const canvas = $('tgGraphCanvas');
    const svg = $('tgExplorerSvg');
    if (!canvas) {
      renderGraphWithSvg(data, graph);
      return;
    }
    $('tgExplorerEdges').innerHTML = '';
    $('tgExplorerNodes').innerHTML = '';
    canvas.classList.remove('is-hidden');
    if (svg) svg.classList.add('is-hidden');

    try {
      state.graphViewer = new window.TimetableCyGraphViewer(canvas, {
        onReady: counts => {
          /* The bundle writes the root node's word itself. */
          if (IS_AR) state.graphViewer?.cy?.nodes('[type = "TTScenario"]').data('label', 'السيناريو');
          if (state.pendingFocusNodeId) {
            const focused = state.graphViewer?.focusNode?.(state.pendingFocusNodeId);
            if (focused) {
              renderGraphDetail(focused);
              state.pendingFocusNodeId = '';
              renderGraphTools();
              return;
            }
            state.pendingFocusNodeId = '';
          }
          const selected = getSelectedPlanNode();
          if (selected) {
            renderGraphDetail(selected);
          } else {
            renderGraphDetail({
              label: state.graphMode === 'plan' ? say('Scenario root loaded', 'تم تحميل جذر السيناريو') : say('Graph loaded', 'تم تحميل المخطط'),
              type: data.mode || state.graphMode,
              detail: say(`Cytoscape explorer with ${counts.nodes} native-labelled nodes and ${counts.edges} relationships.`,
                safeHtml`مستكشف <bdi>Cytoscape</bdi>. العقد: ${bdi(counts.nodes)}، العلاقات: ${bdi(counts.edges)}.`),
              id: data.scenario?.name || '',
            });
          }
          renderGraphTools();
        },
        onSelect: (item, kind) => handleGraphSelection(item, kind === 'edge'),
        onError: err => {
          console.warn('Cytoscape render failed; using SVG fallback.', err);
          renderGraphWithSvg(data, graph);
        },
      });
      const waiting = () => renderGraphDetail(getSelectedPlanNode() || {
        label: state.graphMode === 'plan' ? say('Scenario root', 'جذر السيناريو') : say('Loading graph', 'جارٍ تحميل المخطط'),
        type: data.mode || state.graphMode,
        detail: state.graphMode === 'plan'
          ? say('Click a labelled node to expand the timetable tree. Drag any node to adjust the view.',
            'انقر على عقدة لتوسيع شجرة الجدول. واسحب أي عقدة لتعديل العرض.')
          : say('The graph renderer is arranging the timetable relationships.', 'يجري ترتيب علاقات الجدول في المخطط.'),
        id: data.scenario?.name || '',
      });
      /* A small graph is ready inside render(), so "loading" is drawn before it or it stays.
         The plan's text is a hint on what to do next, and is meant to stay. */
      if (state.graphMode !== 'plan') waiting();
      state.graphViewer.render({ ...graph, mode: data.mode || state.graphMode });
      if (state.graphMode === 'plan') waiting();
    } catch (err) {
      console.warn('Cytoscape render failed; using SVG fallback.', err);
      renderGraphWithSvg(data, graph);
    }
  }

  function renderGraphWithSvg(data, graph) {
    destroyGraphViewer();
    const canvas = $('tgGraphCanvas');
    const svg = $('tgExplorerSvg');
    if (canvas) canvas.classList.add('is-hidden');
    if (svg) svg.classList.remove('is-hidden');
    seedGraphPositions(graph.nodes);
    relaxGraph(graph.nodes, graph.edges);
    drawGraph(graph);
    renderGraphDetail({
      label: say('SVG graph loaded', safeHtml`تم تحميل مخطط <bdi>SVG</bdi>`),
      type: data.mode || state.graphMode,
      detail: say(`${data.summary?.nodes || graph.nodes.length} nodes and ${data.summary?.edges || graph.edges.length} relationships. Cytoscape was unavailable, so this screen is using the built-in fallback.`,
        safeHtml`العقد: ${bdi(data.summary?.nodes || graph.nodes.length)}، العلاقات: ${bdi(data.summary?.edges || graph.edges.length)}. تعذّر تشغيل <bdi>Cytoscape</bdi>، فتُستخدم الرسمة البديلة.`),
      id: data.scenario?.name || '',
    });
  }

  function destroyGraphViewer() {
    if (state.graphViewer && typeof state.graphViewer.destroy === 'function') {
      state.graphViewer.destroy();
    }
    state.graphViewer = null;
  }

  function getSelectedPlanNode() {
    if (state.graphMode !== 'plan' || !state.planExplore.selectedNodeId) return null;
    return (state.graphData.nodes || []).find(node => node.id === state.planExplore.selectedNodeId) || null;
  }

  function handleGraphSelection(item, isEdge = false) {
    if (!item) {
      state.graphSelection = { item: null, isEdge: false };
      if (state.graphMode === 'plan') state.planExplore.selectedNodeId = '';
      renderGraphDetail(null);
      if (state.graphMode === 'plan') renderTreeSummary(buildVisiblePlanGraph(state.graphData));
      renderGraphTools();
      setGraphToolStatus(say('Selection cleared.', 'أُلغي التحديد.'));
      return;
    }
    state.graphSelection = { item, isEdge };
    if (isEdge || state.graphMode !== 'plan') {
      renderGraphDetail(item, isEdge);
      renderGraphTools();
      setGraphToolStatus(isEdge ? say('Relationship focused.', 'تم تحديد العلاقة.') : focused(item), 'good');
      return;
    }
    state.planExplore.selectedNodeId = item.id;
    if (expandPlanNode(item.id)) {
      state.pendingFocusNodeId = item.id;
      renderGraphExplorer(state.graphData);
      setGraphToolStatus(expandedMessage(item), 'good');
      return;
    }
    renderGraphDetail(item);
    renderTreeSummary(buildVisiblePlanGraph(state.graphData));
    renderGraphTools();
    setGraphToolStatus(focused(item), 'good');
  }

  function focused(node) {
    return say(`Focused ${node.label || node.id}.`, safeHtml`العنصر المحدد الآن: ${bdi(nodeName(node))}.`);
  }

  function expandedMessage(node) {
    return say(`Expanded ${node.label || node.id}.`, safeHtml`تم توسيع ${bdi(nodeName(node))}.`);
  }

  function seedGraphPositions(nodes) {
    const typeAnchors = {
      TTStudent: [170, 230],
      TTProgram: [180, 110],
      TTGroup: [190, 350],
      TTCourse: [390, 115],
      TTSection: [475, 240],
      TTSlot: [690, 245],
      TTBoard: [735, 115],
      TTRoom: [740, 340],
      TTInstructor: [615, 355],
      TTScenario: [460, 60],
    };
    nodes.forEach((node, index) => {
      if (state.graphLayout.has(node.id)) return;
      const [ax, ay] = typeAnchors[node.type] || [460, 230];
      const ring = 24 + (index % 7) * 8;
      const angle = index * 2.399;
      state.graphLayout.set(node.id, {
        x: ax + Math.cos(angle) * ring,
        y: ay + Math.sin(angle) * ring,
        vx: 0,
        vy: 0,
      });
    });
  }

  function relaxGraph(nodes, edges) {
    const nodeIds = new Set(nodes.map(node => node.id));
    const links = edges.filter(edge => nodeIds.has(edge.source) && nodeIds.has(edge.target));
    for (let tick = 0; tick < 110; tick += 1) {
      for (let i = 0; i < nodes.length; i += 1) {
        const a = state.graphLayout.get(nodes[i].id);
        for (let j = i + 1; j < nodes.length; j += 1) {
          const b = state.graphLayout.get(nodes[j].id);
          const dx = a.x - b.x;
          const dy = a.y - b.y;
          const distSq = Math.max(80, dx * dx + dy * dy);
          const force = 650 / distSq;
          const dist = Math.sqrt(distSq);
          const fx = (dx / dist) * force;
          const fy = (dy / dist) * force;
          a.vx += fx; a.vy += fy;
          b.vx -= fx; b.vy -= fy;
        }
      }
      links.forEach(edge => {
        const a = state.graphLayout.get(edge.source);
        const b = state.graphLayout.get(edge.target);
        if (!a || !b) return;
        const dx = b.x - a.x;
        const dy = b.y - a.y;
        const dist = Math.max(1, Math.sqrt(dx * dx + dy * dy));
        const target = edge.type === 'CLASHES_WITH' ? 145 : 118;
        const force = (dist - target) * 0.012;
        const fx = (dx / dist) * force;
        const fy = (dy / dist) * force;
        a.vx += fx; a.vy += fy;
        b.vx -= fx; b.vy -= fy;
      });
      nodes.forEach(node => {
        const p = state.graphLayout.get(node.id);
        const anchor = node.type === 'TTSection' ? [480, 235] : [460, 230];
        p.vx += (anchor[0] - p.x) * 0.002;
        p.vy += (anchor[1] - p.y) * 0.002;
        p.x = Math.max(28, Math.min(892, p.x + p.vx));
        p.y = Math.max(28, Math.min(432, p.y + p.vy));
        p.vx *= 0.72;
        p.vy *= 0.72;
      });
    }
  }

  function drawGraph(graph) {
    const nodesById = new Map(graph.nodes.map(node => [node.id, node]));
    const visibleEdges = graph.edges.filter(edge => nodesById.has(edge.source) && nodesById.has(edge.target));
    $('tgExplorerEdges').innerHTML = visibleEdges.map(edge => {
      const source = state.graphLayout.get(edge.source);
      const target = state.graphLayout.get(edge.target);
      return `
        <line class="tg-svg-edge" data-edge-id="${esc(edge.id)}" data-tone="${esc(edge.tone || 'neutral')}"
          x1="${source.x.toFixed(1)}" y1="${source.y.toFixed(1)}"
          x2="${target.x.toFixed(1)}" y2="${target.y.toFixed(1)}">
          <title>${esc(edge.label)} ${esc(word(edge.detail || ''))}</title>
        </line>
      `;
    }).join('');
    $('tgExplorerNodes').innerHTML = graph.nodes.map(node => {
      const p = state.graphLayout.get(node.id);
      const label = String(node.label || '').slice(0, 18);
      return `
        <g class="tg-svg-node" data-node-id="${esc(node.id)}" data-type="${esc(node.type)}"
          transform="translate(${p.x.toFixed(1)} ${p.y.toFixed(1)})">
          <circle r="${Number(node.size || 10) + 5}"></circle>
          <text x="${Number(node.size || 10) + 12}" y="4">${esc(label)}</text>
          <title>${esc(word(node.type))} ${esc(node.label)} ${esc(node.detail || '')}</title>
        </g>
      `;
    }).join('');
    bindGraphSvg(graph);
  }

  function bindGraphSvg(graph) {
    const svg = $('tgExplorerSvg');
    const nodesById = new Map(graph.nodes.map(node => [node.id, node]));
    svg.querySelectorAll('.tg-svg-node').forEach(nodeEl => {
      nodeEl.addEventListener('pointerdown', event => {
        const nodeId = nodeEl.dataset.nodeId;
        const point = svgPoint(svg, event);
        const current = state.graphLayout.get(nodeId);
        state.graphDrag = { nodeId, dx: current.x - point.x, dy: current.y - point.y };
        nodeEl.setPointerCapture(event.pointerId);
        renderGraphDetail(nodesById.get(nodeId));
      });
      nodeEl.addEventListener('pointermove', event => {
        if (!state.graphDrag || state.graphDrag.nodeId !== nodeEl.dataset.nodeId) return;
        const point = svgPoint(svg, event);
        const current = state.graphLayout.get(state.graphDrag.nodeId);
        current.x = Math.max(28, Math.min(892, point.x + state.graphDrag.dx));
        current.y = Math.max(28, Math.min(432, point.y + state.graphDrag.dy));
        drawGraph(graph);
      });
      nodeEl.addEventListener('pointerup', () => {
        state.graphDrag = null;
      });
      nodeEl.addEventListener('click', () => handleGraphSelection(nodesById.get(nodeEl.dataset.nodeId)));
    });
    svg.querySelectorAll('.tg-svg-edge').forEach(edgeEl => {
      edgeEl.addEventListener('click', () => {
        const edge = graph.edges.find(item => item.id === edgeEl.dataset.edgeId);
        handleGraphSelection(edge, true);
      });
    });
  }

  function svgPoint(svg, event) {
    const point = svg.createSVGPoint();
    point.x = event.clientX;
    point.y = event.clientY;
    const matrix = svg.getScreenCTM();
    return matrix ? point.matrixTransform(matrix.inverse()) : { x: event.offsetX, y: event.offsetY };
  }

  function demandEvidenceView(item) {
    const crossDemand = item?.detail === 'cross_board_student_clash' || item?.meta?.Kind === 'cross_board_student_clash';
    const meta = Object.fromEntries(Object.entries(item?.meta || {}).map(([label, value]) => [
      label === 'Shared students' ? 'Students with common course demand' : label,
      label === 'Kind' && value === 'cross_board_student_clash' ? 'Potential cross-board course-demand overlap' : value,
    ]));
    return {
      ...item,
      meta,
      label: crossDemand ? 'Potential course-demand overlap' : item.label,
      detail: crossDemand ? 'Common course demand overlaps in time across boards. Assignment to both sections has not been confirmed.' : item.detail,
    };
  }

  function renderGraphDetail(item, isEdge = false) {
    const target = $('tgExplorerDetail');
    if (!item) {
      target.innerHTML = safeHtml`
        <div class="tg-kicker">${T.selection}</div>
        <h4>${T.noNodeSelected}</h4>
        <p>${T.selectHint}</p>
      `;
      return;
    }
    const viewItem = demandEvidenceView(!isEdge && state.graphMode === 'plan' ? enrichPlanDetail(item) : item);
    const metaHtml = renderMetaRows(viewItem.meta || {});
    const pathHtml = !isEdge && state.graphMode === 'plan' ? renderTreePath(viewItem) : '';
    const actionsHtml = renderDetailActions(viewItem, isEdge);
    const evidenceHtml = renderDetailEvidence(viewItem, isEdge);
    const title = viewItem.label || viewItem.type;
    /* A detail this page wrote itself is already in its words. */
    const detail = safeHtml.isSafe(viewItem.detail) || !viewItem.detail ? viewItem.detail
      : isEdge ? wordOrData(viewItem.detail) : nodeDetail(viewItem);
    target.innerHTML = safeHtml`
      <div class="tg-kicker">${isEdge ? T.relationship : T.node}</div>
      <h4>${title ? (safeHtml.isSafe(title) ? title
        : bdi(isEdge || !viewItem.label ? word(title) : nodeName(viewItem))) : T.selectedItem}</h4>
      <p>${detail || (isEdge ? T.edgeDefault : T.nodeDefault)}</p>
      ${actionsHtml}
      <dl>
        ${pathHtml}
        <div><dt>${T.type}</dt><dd>${word(viewItem.type || '-')}</dd></div>
        <div><dt>${T.id}</dt><dd>${bdi(viewItem.id || '-')}</dd></div>
        ${viewItem.shared_students != null ? safeHtml`<div><dt>${T.commonDemand}</dt><dd>${viewItem.shared_students}</dd></div>` : ''}
        ${viewItem.source ? safeHtml`<div><dt>${T.source}</dt><dd>${bdi(viewItem.source)}</dd></div>` : ''}
        ${viewItem.target ? safeHtml`<div><dt>${T.target}</dt><dd>${bdi(viewItem.target)}</dd></div>` : ''}
        ${metaHtml}
      </dl>
      ${evidenceHtml}
    `;
    bindDetailPanelActions(target);
  }

  function enrichPlanDetail(item) {
    const children = getPlanChildren(item.id);
    if (!children.length) return item;
    const childLabel = childWord(item.type);
    const expanded = state.planExplore.expanded.has(item.id);
    const counted = IS_AR ? `${childLabel}: ${children.length}` : `${children.length} ${childLabel || 'neighbors'}`;
    return {
      ...item,
      detail: item.detail || say(`${counted} connected to this node.`, safeHtml`العناصر المرتبطة بهذه العقدة، ${childLabel}: ${bdi(children.length)}.`),
      meta: {
        ...(item.meta || {}),
        [expanded ? 'Visible children' : 'Hidden children']: counted,
        Expanded: expanded ? 'Yes' : 'No',
      },
    };
  }

  /* The details whose values are the server's words. Any other value is data. */
  const WORD_DETAILS = new Set(['Locked', 'Expanded', 'Board type', 'Kind', 'Severity', 'Day']);
  function metaValue(label, value) {
    /* As text first: safeHtml shows nothing for `false` and joins a list without commas. */
    const text = String(value ?? '');
    if (!IS_AR) return text;
    if (WORD_DETAILS.has(label)) return word(text);
    return text ? bdi(text) : '';
  }

  function renderMetaRows(meta) {
    return Object.entries(meta || {}).map(([label, value]) => safeHtml`
      <div><dt>${word(label)}</dt><dd>${metaValue(label, value)}</dd></div>
    `);
  }

  function getNodeById(nodeId) {
    return (state.graphData.nodes || []).find(node => node.id === nodeId) || null;
  }

  function getPlanParentId(nodeId) {
    return state.planExplore.preferredParentByChild.get(nodeId)
      || state.planExplore.parentByChild.get(nodeId)
      || '';
  }

  function getPlanParent(nodeId) {
    const parentId = getPlanParentId(nodeId);
    return parentId ? getNodeById(parentId) : null;
  }

  function connectedEdgesForNode(nodeId) {
    return (state.graphData.edges || []).filter(edge => edge.source === nodeId || edge.target === nodeId);
  }

  function counterpartForEdge(edge, nodeId) {
    const otherId = edge.source === nodeId ? edge.target : edge.source;
    return getNodeById(otherId) || { id: otherId, label: otherId, type: edge.source === nodeId ? edge.target_label : edge.source_label };
  }

  function renderDetailActions(item, isEdge) {
    if (isEdge) {
      return safeHtml`
        <div class="tg-detail-actions">
          ${item.source ? safeHtml`<button type="button" data-tg-focus-node="${item.source}">${T.focusSource}</button>` : ''}
          ${item.target ? safeHtml`<button type="button" data-tg-focus-node="${item.target}">${T.focusTarget}</button>` : ''}
        </div>
      `;
    }
    const isPlan = state.graphMode === 'plan';
    const children = isPlan ? getPlanChildren(item.id) : [];
    const expanded = isPlan && state.planExplore.expanded.has(item.id);
    const parent = isPlan ? getPlanParent(item.id) : null;
    const sectionLink = item.type === 'TTSection'
      ? safeHtml`<a href="${workspaceContextUrl('/timetable-workspace/split/', graphBoardContext(item))}" class="tg-detail-link">${T.openSplit}</a>`
      : '';
    const sectionOps = item.type === 'TTSection'
      ? safeHtml`<button type="button" data-tg-detail-action="safe-slots">${T.safeSlots}</button>`
      : '';
    return safeHtml`
      <div class="tg-detail-actions">
        ${isPlan && children.length && !expanded ? safeHtml`<button type="button" data-tg-detail-action="expand">${T.expandNode}</button>` : ''}
        ${isPlan && expanded ? safeHtml`<button type="button" data-tg-detail-action="collapse">${T.collapseBranch}</button>` : ''}
        ${parent ? safeHtml`<button type="button" data-tg-focus-node="${parent.id}">${T.focusParent}</button>` : ''}
        <button type="button" data-tg-detail-action="fit">${T.fitGraph}</button>
        ${sectionOps}
        ${sectionLink}
      </div>
    `;
  }

  function renderDetailEvidence(item, isEdge) {
    if (isEdge) return renderEdgeEvidence(item);
    if (state.graphMode === 'plan') return renderPlanEvidence(item);
    return renderNetworkEvidence(item);
  }

  function renderEdgeEvidence(edge) {
    const source = getNodeById(edge.source) || { id: edge.source, label: edge.source };
    const target = getNodeById(edge.target) || { id: edge.target, label: edge.target };
    return safeHtml`
      <section class="tg-detail-section">
        <div class="tg-detail-title">${T.relationshipEnds}</div>
        <button type="button" class="tg-detail-row" data-tg-focus-node="${source.id}">
          <span>${T.source}</span><strong>${bdi(nodeName(source))}</strong>
        </button>
        <button type="button" class="tg-detail-row" data-tg-focus-node="${target.id}">
          <span>${T.target}</span><strong>${bdi(nodeName(target))}</strong>
        </button>
      </section>
    `;
  }

  function renderPlanEvidence(item) {
    const parent = getPlanParent(item.id);
    const childEdges = getPlanChildren(item.id);
    const children = childEdges.map(edge => getNodeById(edge.target)).filter(Boolean);
    const childRows = children.slice(0, 12).map(child => safeHtml`
      <button type="button" class="tg-detail-row" data-tg-focus-node="${child.id}" data-tg-parent-node="${item.id}">
        <span>${IS_AR ? word(child.type || T.node) : child.type?.replace('TT', '') || T.node}</span><strong>${bdi(nodeName(child))}</strong>
      </button>
    `);
    const more = children.length > 12
      ? safeHtml`<div class="tg-detail-more">${say(`${children.length - 12} more hidden from this list`,
        safeHtml`عناصر أخرى غير ظاهرة في القائمة: ${bdi(children.length - 12)}`)}</div>`
      : '';
    const parentRow = parent ? safeHtml`
      <button type="button" class="tg-detail-row" data-tg-focus-node="${parent.id}">
        <span>${T.parent}</span><strong>${bdi(nodeName(parent))}</strong>
      </button>
    ` : '';
    const sectionOps = item.type === 'TTSection' ? renderSectionOperations(item) : '';
    if (!parentRow && !childRows.length) return sectionOps;
    return safeHtml`
      <section class="tg-detail-section">
        <div class="tg-detail-title">${T.treeNavigation}</div>
        ${parentRow}
        ${childRows}
        ${more}
      </section>
      ${sectionOps}
    `;
  }

  function renderNetworkEvidence(item) {
    const edges = connectedEdgesForNode(item.id);
    const sectionOps = item.type === 'TTSection' ? renderSectionOperations(item) : '';
    if (!edges.length) return sectionOps;
    const rows = edges.slice(0, 12).map(edge => {
      const other = counterpartForEdge(edge, item.id);
      const shared = edge.shared_students != null
        ? say(` | ${edge.shared_students} students with common course demand`,
          safeHtml` | طلاب لديهم طلب مشترك: ${bdi(edge.shared_students)}`)
        : '';
      const evidence = demandEvidenceView(edge);
      return safeHtml`
        <button type="button" class="tg-detail-row" data-tg-focus-node="${other.id}">
          <span>${bdi(word(evidence.label || edge.type || 'REL'))}${shared}</span><strong>${bdi(nodeName(other))}</strong>
        </button>
      `;
    });
    const more = edges.length > 12
      ? safeHtml`<div class="tg-detail-more">${say(`${edges.length - 12} more relationships in this lens`,
        safeHtml`علاقات أخرى في هذا العرض: ${bdi(edges.length - 12)}`)}</div>`
      : '';
    return safeHtml`
      <section class="tg-detail-section">
        <div class="tg-detail-title">${T.connected}</div>
        ${rows}
        ${more}
      </section>
      ${sectionOps}
    `;
  }

  function placementIdForSection(item) {
    return item?.meta?.Placement || '';
  }

  function candidateKey(candidate) {
    return `${candidate.day}|${candidate.start}|${candidate.end}`;
  }

  /* "SUN 08:00-09:00" of a move. */
  function slotName(candidate) {
    const hours = `${candidate.start}-${candidate.end}`;
    return IS_AR ? safeHtml`${AR_DAYS[candidate.day] || candidate.day} ${ltr(hours)}` : `${candidate.day} ${hours}`;
  }

  /* "0C / 1W / 3S": critical, warnings, students. */
  function impactShort(critical, warnings, students) {
    return say(`${critical}C / ${warnings}W / ${students}S`,
      safeHtml`حرجة ${bdi(critical)} / تحذيرات ${bdi(warnings)} / طلاب ${bdi(students)}`);
  }

  function badgeText(candidate) {
    const badge = candidate.badge || candidate.tone || 'Candidate';
    const many = IS_AR && /^(\d+) students$/.exec(badge);
    return many ? safeHtml`الطلاب: ${bdi(many[1])}` : word(badge);
  }

  function renderSectionOperations(item) {
    const placementId = placementIdForSection(item);
    if (!placementId) {
      return safeHtml`
        <section class="tg-detail-section">
          <div class="tg-detail-title">${T.sectionOps}</div>
          <div class="tg-detail-more">${T.noPlacement}</div>
        </section>
      `;
    }
    const cached = state.sectionOps.get(String(placementId));
    if (!cached) {
      return safeHtml`
        <section class="tg-detail-section">
          <div class="tg-detail-title">${T.sectionOps}</div>
          <div class="tg-section-current">
            <strong>${item.label ? bdi(item.label) : T.section}</strong>
            <span>${word(item.meta?.Day || '-')} ${ltr(item.meta?.Time || '-')} | ${bdi(item.meta?.Room || T.unassigned)}</span>
          </div>
          <button type="button" class="tg-detail-row tg-detail-command" data-tg-placement-slots="${placementId}">
            <span>${T.readOnly}</span><strong>${T.loadSlots}</strong>
          </button>
        </section>
      `;
    }
    if (cached.loading) {
      return safeHtml`
        <section class="tg-detail-section">
          <div class="tg-detail-title">${T.sectionOps}</div>
          <div class="tg-detail-more">${T.loadingSlots}</div>
        </section>
      `;
    }
    if (cached.error) {
      return safeHtml`
        <section class="tg-detail-section">
          <div class="tg-detail-title">${T.sectionOps}</div>
          <div class="tg-detail-more">${cached.error}</div>
          <button type="button" class="tg-detail-row tg-detail-command" data-tg-placement-slots="${placementId}">
            <span>${T.retry}</span><strong>${T.loadSlots}</strong>
          </button>
        </section>
      `;
    }
    const preview = cached.data || {};
    const current = preview.current_impact || {};
    const candidates = (preview.candidates || []).slice(0, 5);
    const selectedKey = cached.previewKey || (candidates[0] ? candidateKey(candidates[0]) : '');
    const selected = candidates.find(candidate => candidateKey(candidate) === selectedKey) || candidates[0] || null;
    const rows = candidates.map(candidate => {
      const key = candidateKey(candidate);
      const selectedAttr = selected && candidateKey(selected) === key ? 'true' : 'false';
      return safeHtml`
      <div class="tg-candidate-row" data-tone="${candidate.tone || 'neutral'}" data-selected="${selectedAttr}">
        <div class="tg-candidate-head">
          <div>
            <strong>${slotName(candidate)}</strong>
            <span>${badgeText(candidate)}</span>
          </div>
          <button type="button" data-tg-preview-slot="${key}" data-tg-placement-id="${placementId}">${T.preview}</button>
        </div>
        <dl>
          <div><dt>${T.critical}</dt><dd>${candidate.critical_count || 0}</dd></div>
          <div><dt>${T.warnings}</dt><dd>${candidate.warning_count || 0}</dd></div>
          <div><dt>${T.students}</dt><dd>${candidate.student_affected_count || 0}</dd></div>
          <div><dt>${T.improves}</dt><dd>${ltr(candidate.impact_improvement || 0)}</dd></div>
        </dl>
      </div>
    `;
    });
    const selectedPreview = selected ? renderMovePreview(selected) : '';
    return safeHtml`
      <section class="tg-detail-section">
        <div class="tg-detail-title">${T.sectionOps}</div>
        <div class="tg-section-current">
          <strong>${T.currentImpact}</strong>
          <span>${say(`${current.critical_count || 0} critical | ${current.warning_count || 0} warnings | ${current.student_affected_count || 0} students`,
            safeHtml`حرجة: ${bdi(current.critical_count || 0)} | تحذيرات: ${bdi(current.warning_count || 0)} | الطلاب: ${bdi(current.student_affected_count || 0)}`)}</span>
        </div>
        ${selectedPreview}
        ${rows.length ? rows : safeHtml`<div class="tg-detail-more">${T.noCandidates}</div>`}
        <button type="button" class="tg-detail-row tg-detail-command" data-tg-placement-slots="${placementId}">
          <span>${T.refresh}</span><strong>${T.recalculate}</strong>
        </button>
      </section>
    `;
  }

  function renderMovePreview(candidate) {
    const evidenceRows = (candidate.evidence || []).slice(0, 5).map(item => safeHtml`
      <div class="tg-preview-evidence" data-tone="${item.tone || 'neutral'}">
        <strong>${item.title || item.kind ? evidenceText(item.title || item.kind) : T.evidence}</strong>
        <span>${evidenceText(item.detail || '')}${item.student_count
          ? say(` | ${item.student_count} students`, safeHtml` | الطلاب: ${bdi(item.student_count)}`) : ''}</span>
      </div>
    `);
    const currentCritical = candidate.current_critical_count ?? 0;
    const currentWarning = candidate.current_warning_count ?? 0;
    const currentStudents = candidate.current_student_affected_count ?? 0;
    return safeHtml`
      <div class="tg-move-preview" data-tone="${candidate.tone || 'neutral'}">
        <div class="tg-detail-title">${T.movePreview}</div>
        <div class="tg-move-preview-head">
          <strong>${slotName(candidate)}</strong>
          <span>${badgeText(candidate)}</span>
        </div>
        <div class="tg-before-after">
          <div>
            <span>${T.current}</span>
            <strong>${impactShort(currentCritical, currentWarning, currentStudents)}</strong>
          </div>
          <div>
            <span>${T.after}</span>
            <strong>${impactShort(candidate.critical_count || 0, candidate.warning_count || 0, candidate.student_affected_count || 0)}</strong>
          </div>
          <div>
            <span>${T.gain}</span>
            <strong>${ltr(candidate.impact_improvement || 0)}</strong>
          </div>
        </div>
        ${evidenceRows.length ? evidenceRows : safeHtml`<div class="tg-detail-more">${T.noEvidence}</div>`}
      </div>
    `;
  }

  function bindDetailPanelActions(target) {
    target.querySelectorAll('[data-tg-detail-action]').forEach(button => {
      button.addEventListener('click', () => {
        const action = button.dataset.tgDetailAction;
        if (action === 'expand') expandSelectedGraphNode();
        if (action === 'collapse') collapseSelectedGraphBranch();
        if (action === 'safe-slots') {
          const placementId = placementIdForSection(state.graphSelection.item);
          if (placementId) loadSectionSlotCandidates(placementId);
        }
        if (action === 'fit' && runViewerCommand('fit')) {
          setGraphToolStatus(fitted(), 'good');
        }
      });
    });
    target.querySelectorAll('[data-tg-focus-node]').forEach(button => {
      button.addEventListener('click', () => (
        focusNodeFromDetail(button.dataset.tgFocusNode, button.dataset.tgParentNode || '')
      ));
    });
    target.querySelectorAll('[data-tg-placement-slots]').forEach(button => {
      button.addEventListener('click', () => loadSectionSlotCandidates(button.dataset.tgPlacementSlots));
    });
    target.querySelectorAll('[data-tg-preview-slot]').forEach(button => {
      button.addEventListener('click', () => previewCandidateSlot(
        button.dataset.tgPlacementId,
        button.dataset.tgPreviewSlot,
      ));
    });
  }

  function focusNodeFromDetail(nodeId, parentId = '') {
    if (!nodeId) return;
    if (state.graphMode === 'plan') {
      if (parentId) state.planExplore.preferredParentByChild.set(nodeId, parentId);
      revealPlanNode(nodeId);
      const node = getNodeById(nodeId);
      setGraphToolStatus(focused(node || { id: nodeId }), 'good');
      return;
    }
    const raw = state.graphViewer?.focusNode?.(nodeId, true);
    if (raw) {
      state.graphSelection = { item: raw, isEdge: false };
      renderGraphDetail(raw);
      setGraphToolStatus(focused(raw), 'good');
    }
  }

  async function loadSectionSlotCandidates(placementId) {
    if (!placementId) return;
    const key = String(placementId);
    state.sectionOps.set(key, { loading: true });
    renderGraphDetail(state.graphSelection.item, state.graphSelection.isEdge);
    setGraphToolStatus(say('Loading section safe-slot recommender...', 'جارٍ تحميل توصيات الأوقات الآمنة للشعبة...'), 'good');
    try {
      const data = await api(placementUrlFor(cfg.slotCandidatesUrlTemplate, placementId));
      const best = (data.candidates || [])[0];
      state.sectionOps.set(key, { loading: false, data, previewKey: best ? candidateKey(best) : '' });
      renderGraphDetail(state.graphSelection.item, state.graphSelection.isEdge);
      const clean = (data.candidates || []).filter(candidate => candidate.tone === 'clean').length;
      setGraphToolStatus(say(`${clean} clean safe slots found for this section.`, safeHtml`أوقات آمنة بلا تعارض لهذه الشعبة: ${bdi(clean)}.`), clean ? 'good' : 'warn');
    } catch (err) {
      state.sectionOps.set(key, { loading: false, error: err.message ? problem(err.message) : say('Could not load safe slots.', 'تعذّر تحميل الأوقات الآمنة.') });
      renderGraphDetail(state.graphSelection.item, state.graphSelection.isEdge);
      setGraphToolStatus(say('Safe-slot preview failed.', 'تعذّرت معاينة الأوقات الآمنة.'), 'warn');
    }
  }

  function previewCandidateSlot(placementId, slotKey) {
    if (!placementId || !slotKey) return;
    const key = String(placementId);
    const cached = state.sectionOps.get(key);
    if (!cached || !cached.data) return;
    state.sectionOps.set(key, { ...cached, previewKey: slotKey });
    renderGraphDetail(state.graphSelection.item, state.graphSelection.isEdge);
    const candidate = (cached.data.candidates || []).find(item => candidateKey(item) === slotKey);
    setGraphToolStatus(
      candidate
        ? say(`Previewing ${candidate.day} ${candidate.start}-${candidate.end}.`, safeHtml`معاينة: ${slotName(candidate)}.`)
        : say('Preview selected.', 'تم اختيار المعاينة.'),
      'good',
    );
  }

  function renderTreePath(item) {
    const nodesById = new Map((state.graphData.nodes || []).map(node => [node.id, node]));
    const parentByChild = new Map();
    const planEdgeTypes = new Set([
      'HAS_PROGRAM',
      'HAS_PLAN_TERM',
      'HAS_GROUP',
      'SCHEDULES_COURSE',
      'HAS_SECTION',
      'HAS_ENROLLED_STUDENT',
    ]);
    (state.graphData.edges || []).forEach(edge => {
      if (planEdgeTypes.has(edge.type) && !parentByChild.has(edge.target)) {
        parentByChild.set(edge.target, edge.source);
      }
    });
    const labels = [];
    let current = item.id;
    const seen = new Set();
    while (current && !seen.has(current)) {
      seen.add(current);
      const node = nodesById.get(current);
      if (node) labels.push(node);
      current = state.planExplore.preferredParentByChild.get(current) || parentByChild.get(current);
    }
    if (labels.length < 2) return '';
    const path = labels.reverse();
    return safeHtml`<div><dt>${T.treePath}</dt><dd>${IS_AR
      ? path.map((node, index) => safeHtml`${index ? ' ← ' : ''}${bdi(nodeName(node))}`)
      : path.map(node => node.label || node.id).join(' -> ')}</dd></div>`;
  }

  function expandSelectedGraphNode() {
    if (state.graphMode !== 'plan') {
      setGraphToolStatus(say('Expansion is available in Plan View.', 'التوسيع متاح في عرض الخطة.'), 'warn');
      return;
    }
    const nodeId = getSelectedGraphNodeId();
    if (!nodeId) {
      setGraphToolStatus(say('Select a plan node before expanding.', 'اختر عقدة في الخطة قبل التوسيع.'), 'warn');
      return;
    }
    const node = (state.graphData.nodes || []).find(item => item.id === nodeId);
    if (!expandPlanNode(nodeId)) {
      setGraphToolStatus(say(`${node?.label || nodeId} has no hidden children.`, safeHtml`لا عناصر مخفية تحت ${bdi(nodeName(node || { id: nodeId }))}.`), 'warn');
      return;
    }
    state.planExplore.selectedNodeId = nodeId;
    state.pendingFocusNodeId = nodeId;
    renderGraphExplorer(state.graphData);
    setGraphToolStatus(expandedMessage(node || { id: nodeId }), 'good');
  }

  function collapseSelectedGraphBranch() {
    if (state.graphMode !== 'plan') {
      setGraphToolStatus(say('Collapse branch is available in Plan View.', 'طي الفرع متاح في عرض الخطة.'), 'warn');
      return;
    }
    const nodeId = getSelectedGraphNodeId();
    if (!nodeId) {
      setGraphToolStatus(say('Select a plan node before collapsing.', 'اختر عقدة في الخطة قبل الطي.'), 'warn');
      return;
    }
    const node = (state.graphData.nodes || []).find(item => item.id === nodeId);
    if (!collapsePlanBranch(nodeId)) {
      setGraphToolStatus(say(`${node?.label || nodeId} is already collapsed.`, safeHtml`${bdi(nodeName(node || { id: nodeId }))} مطوية بالفعل.`), 'warn');
      return;
    }
    state.planExplore.selectedNodeId = nodeId;
    state.pendingFocusNodeId = nodeId;
    renderGraphExplorer(state.graphData);
    setGraphToolStatus(say(`Collapsed ${node?.label || nodeId}.`, safeHtml`تم طي ${bdi(nodeName(node || { id: nodeId }))}.`), 'good');
  }

  function fitted() {
    return say('Graph fitted to the stage.', 'تمت ملاءمة المخطط للمساحة.');
  }

  function runViewerCommand(command, ...args) {
    const viewer = state.graphViewer;
    if (!viewer || typeof viewer[command] !== 'function') {
      setGraphToolStatus(say('Graph renderer is not ready yet.', 'المخطط غير جاهز بعد.'), 'warn');
      return false;
    }
    const ok = viewer[command](...args);
    if (!ok) setGraphToolStatus(say('Graph command could not run.', 'تعذّر تنفيذ الأمر على المخطط.'), 'warn');
    return Boolean(ok);
  }

  function bind() {
    $('tgLoadScenarios').addEventListener('click', loadScenarios);
    $('tgPreview').addEventListener('click', () => previewScenario($('tgScenario').value));
    $('tgSync').addEventListener('click', syncScenario);
    $('tgCheck').addEventListener('click', checkStatus);
    document.querySelectorAll('[data-tg-mode]').forEach(button => {
      button.addEventListener('click', () => {
        document.querySelectorAll('[data-tg-mode]').forEach(item => item.classList.remove('active'));
        button.classList.add('active');
        loadGraphView(button.dataset.tgMode);
      });
    });
    $('tgPlanProgram')?.addEventListener('change', event => {
      state.planFilters.program = event.target.value;
      const validTerms = state.planFilters.program
        ? state.planFilters.options.terms_by_program?.[state.planFilters.program] || []
        : Object.values(state.planFilters.options.terms_by_program || {}).flat();
      if (state.planFilters.planTerm && !validTerms.includes(state.planFilters.planTerm)) {
        state.planFilters.planTerm = '';
      }
      loadGraphView('plan');
    });
    $('tgPlanTerm')?.addEventListener('change', event => {
      state.planFilters.planTerm = event.target.value;
      loadGraphView('plan');
    });
    $('tgPlanStudents')?.addEventListener('change', event => {
      state.planFilters.includeStudents = Boolean(event.target.checked);
      loadGraphView('plan');
    });
    $('tgPlanReset')?.addEventListener('click', () => {
      resetPlanExplore();
      renderGraphExplorer(state.graphData);
      setGraphToolStatus(say('Tree reset to scenario root.', 'أُعيدت الشجرة إلى جذر السيناريو.'));
    });
    $('tgGraphFit')?.addEventListener('click', () => {
      if (runViewerCommand('fit')) setGraphToolStatus(fitted(), 'good');
    });
    $('tgGraphZoomIn')?.addEventListener('click', () => {
      if (runViewerCommand('zoomBy', 1.22)) setGraphToolStatus(say('Zoomed in.', 'تم التكبير.'), 'good');
    });
    $('tgGraphZoomOut')?.addEventListener('click', () => {
      if (runViewerCommand('zoomBy', 0.82)) setGraphToolStatus(say('Zoomed out.', 'تم التصغير.'), 'good');
    });
    $('tgGraphLayout')?.addEventListener('click', () => {
      if (runViewerCommand('relayout')) setGraphToolStatus(say('Layout recalculated.', 'أُعيد ترتيب المخطط.'), 'good');
    });
    $('tgGraphExpand')?.addEventListener('click', expandSelectedGraphNode);
    $('tgGraphCollapse')?.addEventListener('click', collapseSelectedGraphBranch);
    $('tgGraphSearch')?.addEventListener('keydown', event => {
      if (event.key === 'Enter') {
        event.preventDefault();
        searchGraph();
      }
    });
    $('tgGraphSearch')?.addEventListener('search', searchGraph);
    $('tgScenario').addEventListener('change', event => {
      state.selectedScenarioId = event.target.value;
      previewScenario(state.selectedScenarioId);
    });
  }

  bind();
  updateWorkspaceContextLinks();
  checkStatus();
  loadScenarios();
})();
