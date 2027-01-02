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
  /* What hangs under a node of each kind. */
  const CHILD_KIND = {
    TTScenario: 'TTProgram',
    TTProgram: 'TTPlanTerm',
    TTPlanTerm: 'TTBoard',
    TTBoard: 'TTCourse',
    TTCourse: 'TTSection',
    TTSection: 'TTStudent',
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
  /* A drawing of the SVG kind has no `hidden` of its own. */
  const show = (element, on) => element?.toggleAttribute('hidden', !on);
  /* Facts in one line, with a dot between them. */
  const lineOf = parts => safeHtml`<p class="ux-meta">${parts.filter(Boolean).map(part => safeHtml`<span>${part}</span> `)}</p>`;
  /* "1 warning", "3 warnings": in Arabic the number follows its word. */
  const counted = (number, one, many, arabic) => say(
    `${number} ${Number(number) === 1 ? one : many}`, safeHtml`${arabic} ${bdi(number)}`);

  const T = IS_AR ? {
    type: 'النوع', id: 'المعرّف', source: 'المصدر', target: 'الهدف', treePath: 'المسار', parent: 'الأصل',
    noNodeSelected: 'لم يُحدد شيء', selectHint: 'اختر عقدة أو خطاً في المخطط لمعرفة تفاصيله.',
    selectedItem: 'العنصر المحدد', commonDemand: 'طلاب لديهم طلب مشترك على المقررين',
    openSplit: 'فتح في العرض المقسّم', relationshipEnds: 'طرفا العلاقة', treeNavigation: 'في الشجرة',
    connected: 'مرتبطة بـ', sectionOps: 'أوقات أخرى للشعبة', noPlacement: 'لا يوجد موضع مرتبط بهذه الشعبة.',
    loadSlots: 'عرض الأوقات الآمنة', loadingSlots: 'جارٍ البحث عن أوقات آمنة…', retry: 'إعادة المحاولة',
    now: 'الآن', noCandidates: 'لا توجد خيارات للنقل.', recalculate: 'إعادة الحساب', preview: 'معاينة',
    gain: 'المكسب', noEvidence: 'لا تعارض في هذا الوقت.', evidence: 'دليل', noCounts: 'لا توجد صفوف بعد.',
    noSamples: 'لا توجد علاقات بعد.', selectScenario: 'اختر جدولاً',
    allPrograms: 'كل البرامج', allTerms: 'كل المستويات',
    /* Metric names. */
    nodes: 'العقد', relationships: 'العلاقات', students: 'الطلاب', courses: 'المقررات', boards: 'اللوحات',
    placements: 'مواضع الشعب', hidden: 'المخفية',
  } : {
    type: 'Type', id: 'ID', source: 'From', target: 'To', treePath: 'Path', parent: 'Parent',
    noNodeSelected: 'Nothing selected', selectHint: 'Choose a node or a line in the graph to see what it is.',
    selectedItem: 'Selected item', commonDemand: 'Students with common course demand',
    openSplit: 'Open in split view', relationshipEnds: 'What it joins', treeNavigation: 'In the tree',
    connected: 'Connected to', sectionOps: 'Other times for this section', noPlacement: 'This section has no placement yet.',
    loadSlots: 'Show safe times', loadingSlots: 'Looking for safe times…', retry: 'Try again',
    now: 'Now', noCandidates: 'No other time was found.', recalculate: 'Work out again', preview: 'Preview',
    gain: 'Gain', noEvidence: 'Nothing clashes at this time.', evidence: 'Evidence', noCounts: 'No rows yet.',
    noSamples: 'No relationships yet.', selectScenario: 'Select a timetable',
    allPrograms: 'All programs', allTerms: 'All terms',
    nodes: 'Nodes', relationships: 'Relationships', students: 'Students', courses: 'Courses', boards: 'Boards',
    placements: 'Placements', hidden: 'Hidden',
  };

  /* The kinds of node, one and several, in the order of the tree. */
  const KINDS = {
    TTScenario: say(['Timetable', 'Timetables'], ['الجدول', 'الجداول']),
    TTProgram: say(['Program', 'Programs'], ['البرنامج', 'البرامج']),
    TTPlanTerm: say(['Term', 'Terms'], ['المستوى', 'المستويات']),
    TTGroup: say(['Group', 'Groups'], ['المجموعة', 'المجموعات']),
    TTBoard: say(['Board', 'Boards'], ['اللوحة', 'اللوحات']),
    TTCourse: say(['Course', 'Courses'], ['المقرر', 'المقررات']),
    TTSection: say(['Section', 'Sections'], ['الشعبة', 'الشعب']),
    TTStudent: say(['Student', 'Students'], ['الطالب', 'الطلاب']),
    TTSlot: say(['Time', 'Times'], ['الوقت', 'الأوقات']),
    TTRoom: say(['Room', 'Rooms'], ['القاعة', 'القاعات']),
    TTInstructor: say(['Teacher', 'Teachers'], ['المدرس', 'المدرسون']),
  };

  /* What the server writes in English, in the page's words. Anything not listed
     (a name, a code, a kind of relationship such as HAS_GROUP) is left as it is. */
  const EN_DAYS = { SUN: 'Sun', MON: 'Mon', TUE: 'Tue', WED: 'Wed', THU: 'Thu', FRI: 'Fri', SAT: 'Sat' };
  const EN_WORDS = {
    'Instructor': 'Teacher', 'Capacity': 'Max students', 'Credits earned': 'Hours earned', 'Current credits': 'Hours now',
    'plan_navigation': 'Plan tree', 'board_roster_course_match': 'Board roster matches the course',
    'overlaps': 'Overlap in time', 'instructor_clashes': 'Teacher clash', 'room_clashes': 'Room clash',
    'cross_board_student_clash': 'Course demand overlaps between boards', 'clean': 'Clean', 'risky': 'Risky', 'avoid': 'Avoid',
    'critical': 'Critical', 'warning': 'Warning', 'primary': 'Primary', 'visitor': 'Visitor',
  };
  const AR_DAYS = { SUN: 'الأحد', MON: 'الاثنين', TUE: 'الثلاثاء', WED: 'الأربعاء', THU: 'الخميس', FRI: 'الجمعة', SAT: 'السبت' };
  const AR_WORDS = {
    /* Names of details. */
    'Program': 'البرنامج', 'Group': 'المجموعة', 'Credits earned': 'الساعات المكتسبة', 'Current credits': 'الساعات المسجلة حالياً',
    'GPA': 'المعدل', 'Plan term': 'المستوى', 'Term': 'المستوى', 'Target students': 'العدد المستهدف من الطلاب',
    'Board type': 'نوع اللوحة', 'Course': 'المقرر', 'Name': 'الاسم', 'Section': 'الشعبة', 'Placement': 'موضع الشعبة',
    'Board': 'اللوحة', 'Day': 'اليوم', 'Time': 'الوقت', 'Room': 'القاعة', 'Instructor': 'المدرس', 'Capacity': 'السعة',
    'Registered': 'المسجلون', 'Locked': 'مقفل', 'Start': 'البداية', 'End': 'النهاية', 'Kind': 'الصنف', 'Severity': 'الشدة',
    'Shared students': 'الطلاب المشتركون', 'Students with common course demand': 'طلاب لديهم طلب مشترك على المقررين',
    'Visible below': 'الظاهر تحتها', 'Hidden below': 'المخفي تحتها',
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
    /* Move candidates. */
    'Best': 'الأفضل', 'Least bad': 'الأقل ضرراً', 'Clean': 'بلا تعارض', 'Risky': 'فيه مخاطرة', 'Avoid': 'يُتجنب',
    'clean': 'بلا تعارض', 'risky': 'فيه مخاطرة', 'avoid': 'يُتجنب', 'Candidate': 'خيار',
    'Best pattern': 'أفضل نمط', 'Least bad pattern': 'أقل الأنماط ضرراً', 'Clean pattern': 'نمط بلا تعارض',
    'Risky pattern': 'نمط فيه مخاطرة',
  };
  const DAYS = IS_AR ? AR_DAYS : EN_DAYS;
  const WORDS = {
    ...(IS_AR ? AR_WORDS : EN_WORDS), ...DAYS,
    ...Object.fromEntries(Object.entries(KINDS).map(([type, [one]]) => [type, one])),
  };
  const known = value => Object.prototype.hasOwnProperty.call(WORDS, value);
  /* For what only the server writes: a type, a status, the name of a detail. */
  const word = value => (known(value) ? WORDS[value] : String(value));
  /* Where a word of the server's or somebody's data can stand. */
  const wordOrData = value => (IS_AR && !known(value) ? bdi(value) : word(value));

  const hours = value => String(value).replace(/(\d\d:\d\d)-(\d\d:\d\d)/g, '$1–$2');
  const AR_WHEN = /\b(SUN|MON|TUE|WED|THU|FRI|SAT) (\d\d:\d\d(?:-\d\d:\d\d)?)/g;
  const enText = text => hours(text).replace(/\b(SUN|MON|TUE|WED|THU|FRI|SAT)(?= \d\d:\d\d)/g, day => EN_DAYS[day]);
  /* "SUN 08:00-09:00": the day in words, the hours kept left to right. */
  function arText(text) {
    const parts = String(text).split(AR_WHEN);
    const out = [];
    for (let i = 0; i < parts.length; i += 3) {
      /* The space and the bar beside a day stay outside the <bdi>, or they change sides. */
      const [, words, gap] = /^(.*?)([\s|]*)$/.exec(parts[i]);
      if (words) out.push(bdi(words), gap);
      if (i + 2 < parts.length) out.push(safeHtml`${AR_DAYS[parts[i + 1]]} ${ltr(hours(parts[i + 2]))}`);
    }
    return safeHtml`${out}`;
  }
  const timed = text => (IS_AR ? arText(text) : enText(text));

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
    if (known(value)) return WORDS[value];
    if (!IS_AR) return enText(value).replace(/^Instructor clash: /, 'Teacher clash: ');
    for (const [pattern, arabic] of AR_EVIDENCE) {
      const match = pattern.exec(value);
      if (match) return arabic(match);
    }
    return arText(value);
  }

  /* The server's line under a node's name, in its parts, by the kind of node. */
  function nodeDetail(node) {
    const value = String(node.detail);
    let match;
    if (node.type === 'TTBoard' && (match = /^Term (\d+|-) \| (.*)$/.exec(value))) {
      return [safeHtml`${say('Term', 'المستوى')} ${bdi(match[1])}`, match[2] && bdi(match[2])];
    }
    if (node.type === 'TTPlanTerm' && (match = new RegExp(`^Program (${CODES})$`).exec(value))) {
      return [safeHtml`${say('Program', 'البرنامج')} ${bdi(match[1])}`];
    }
    if (node.type === 'TTSection' && (match = new RegExp(`^(?:(.*) \\| )?(${WHEN})$`).exec(value))) {
      return [match[1] && bdi(courseDisplayName(courseName(match[1]))), timed(match[2])];
    }
    if (node.type === 'TTSlot') return [ltr(hours(value))];
    return [bdi(node.type === 'TTCourse' ? courseDisplayName(value) : value)];
  }

  /* "AI Term 3" and "Term 3" are labels the server makes; any other is a name. */
  const TERM_LABEL = new RegExp(`^(${CODES} )?Term (\\d+)$`);
  function boardName(label) {
    return IS_AR ? String(label).replace(TERM_LABEL, '$1المستوى $2') : String(label);
  }
  /* The name a person reads: a time with its day in words, and a course that comes
     as its key (CODE::ITS_NAME) as code and name. */
  function nodeName(node) {
    const label = String(node.label || node.id);
    if (node.type === 'TTBoard' || node.type === 'TTPlanTerm') return boardName(label);
    if (node.type === 'TTSlot') return label.replace(/^(SUN|MON|TUE|WED|THU|FRI|SAT)(?= \d\d:\d\d)/, day => DAYS[day]);
    return node.type === 'TTCourse' ? courseName(label) : label;
  }
  function courseName(key) {
    const [code, name] = key.split('::');
    return name ? `${code} ${courseDisplayName(name.replace(/_/g, ' '))}` : key;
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
    if (button) button.disabled = Boolean(busy);
  }

  function setScenarioStatus(label, tone = 'info') {
    const pill = $('tgScenarioStatus');
    if (!pill) return;
    pill.textContent = label;
    pill.dataset.tone = tone;
    show(pill, Boolean(label));
  }

  function setStatusMessage(message) {
    const target = $('tgNeo4jMessage');
    if (target) put(target, message);
  }

  /* The three parts of the panel beside the graph. */
  function openPane(name) {
    document.querySelectorAll('[data-tg-pane]').forEach(tab => {
      const chosen = tab.dataset.tgPane === name;
      tab.classList.toggle('active', chosen);
      show(document.getElementById(tab.getAttribute('aria-controls')), chosen);
    });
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
    if (workspace) workspace.href = workspaceContextUrl('/timetable-workspace/');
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
      pill.dataset.tone = connected ? 'ok' : configured ? 'warning' : '';
    }
    $('tgDriver').textContent = status.driver_installed ? say('Installed', 'مثبت') : say('Missing', 'غير موجود');
    put($('tgUri'), IS_AR && status.uri ? bdi(status.uri) : status.uri || '-');
    put($('tgDatabase'), IS_AR && status.database ? bdi(status.database) : status.database || '-');
    setStatusMessage(status.message ? problem(status.message) : say('Neo4j status checked.', safeHtml`تم فحص حالة <bdi>Neo4j</bdi>.`));
  }

  async function loadScenarios() {
    setBusy('tgLoadScenarios', true);
    setScenarioStatus(say('Loading', 'جارٍ التحميل'));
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
        renderEmpty(say('No timetables for this year and term.', 'لا توجد جداول لهذه السنة وهذا الفصل.'));
      }
    } catch (err) {
      renderEmpty(err.message ? problem(err.message) : say('The timetables could not be loaded.', 'تعذّر تحميل الجداول.'));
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
      renderEmpty(say('Select a timetable to see its graph.', 'اختر جدولاً لعرض مخططه.'));
      return;
    }
    setBusy('tgPreview', true);
    setScenarioStatus(say('Previewing', 'جارٍ المعاينة'));
    try {
      const data = await api(urlFor(cfg.summaryUrlTemplate, scenarioId));
      state.summary = data;
      resetPlanExplore();
      renderSummary(data);
      await loadGraphView(state.graphMode);
      setScenarioStatus(say('Preview ready', 'المعاينة جاهزة'), 'ok');
    } catch (err) {
      renderEmpty(err.message ? problem(err.message) : say('Could not preview graph.', 'تعذّرت معاينة المخطط.'));
      setScenarioStatus(say('Preview failed', 'فشلت المعاينة'), 'warning');
    } finally {
      setBusy('tgPreview', false);
    }
  }

  async function syncScenario() {
    const scenarioId = $('tgScenario').value;
    if (!scenarioId) {
      renderEmpty(say('Select a timetable before syncing Neo4j.', safeHtml`اختر جدولاً قبل المزامنة مع <bdi>Neo4j</bdi>.`));
      return;
    }
    openPane('neo4j');
    setBusy('tgSync', true);
    setScenarioStatus(say('Syncing', 'جارٍ المزامنة'));
    try {
      const data = await api(urlFor(cfg.syncUrlTemplate, scenarioId), { method: 'POST' });
      state.summary = data;
      renderSummary(data);
      setScenarioStatus(say('Synced to Neo4j', 'تمت المزامنة'), 'ok');
      setStatusMessage(say(`Neo4j sync completed at ${data.synced_at || 'now'}.`,
        safeHtml`اكتملت المزامنة مع <bdi>Neo4j</bdi>. الوقت: ${data.synced_at ? ltr(data.synced_at) : 'الآن'}.`));
      await checkStatus();
    } catch (err) {
      setScenarioStatus(say('Sync blocked', 'تعذّرت المزامنة'), 'warning');
      setStatusMessage(err.message ? problem(err.message) : say('Neo4j sync failed.', safeHtml`فشلت المزامنة مع <bdi>Neo4j</bdi>.`));
    } finally {
      setBusy('tgSync', false);
    }
  }

  const factRows = rows => rows.map(([name, value]) => safeHtml`<div><dt>${name}</dt><dd>${value}</dd></div>`);

  function renderEmpty(message) {
    $('tgMetrics').innerHTML = '';
    $('tgNodeCounts').innerHTML = '';
    $('tgRelCounts').innerHTML = '';
    $('tgSamples').innerHTML = '';
    $('tgSampleCount').textContent = '';
    clearGraphExplorer(message);
    setScenarioStatus('');
  }

  function renderSummary(data) {
    const summary = data.summary || {};
    renderMetrics(summary);
    renderCounts('tgNodeCounts', summary.node_counts || {});
    renderCounts('tgRelCounts', summary.relationship_counts || {});
    renderSamples(data.samples?.relationships || data.relationships || []);
  }

  function renderMetrics(summary) {
    $('tgMetrics').innerHTML = safeHtml`${factRows([
      [T.nodes, summary.node_count || 0],
      [T.relationships, summary.relationship_count || 0],
      [T.students, summary.students || 0],
      [T.courses, summary.courses || 0],
      [T.boards, summary.boards || 0],
      [T.placements, summary.placements || 0],
    ])}`;
  }

  /* A kind of node with its colour in the graph, or the code of a relationship. */
  const kindHtml = (type, name = word(type)) => (KINDS[type]
    ? safeHtml`<span class="tg-kind" data-type="${type}"><i class="tg-dot"></i>${name}</span>` : ltr(type));

  function renderCounts(targetId, counts) {
    const entries = Object.entries(counts).sort((a, b) => b[1] - a[1]);
    $(targetId).innerHTML = entries.length
      ? safeHtml`${factRows(entries.map(([type, value]) => [kindHtml(type, KINDS[type]?.[1]), value]))}`
      : safeHtml`<p>${T.noCounts}</p>`;
  }

  function renderSamples(relationships) {
    const rows = relationships.slice(0, 18);
    $('tgSampleCount').textContent = rows.length;
    if (!rows.length) {
      $('tgSamples').innerHTML = safeHtml`<p>${T.noSamples}</p>`;
      return;
    }
    $('tgSamples').innerHTML = safeHtml`${rows.map(rel => {
      const props = rel.props || {};
      const detail = props.kind || props.link_type || props.source || props.program || '';
      return safeHtml`
        <div class="tg-sample">
          <span>${kindHtml(rel.start_label)} ${ltr(rel.start_key)}</span>
          <b>${ltr(rel.type)}</b>
          <span>${kindHtml(rel.end_label)} ${ltr(rel.end_key)}</span>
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
      clearGraphExplorer(say('Select a timetable to see its graph.', 'اختر جدولاً لعرض مخططه.'));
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
      if (state.graphMode === 'plan') startPlanTree();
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
    show(controls, isPlan);
    show($('tgTreeTools'), isPlan);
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

  /* What the colours on the stage stand for, how many of each there are, and how many of the tree are
     still closed. */
  function renderTreeSummary(data) {
    const target = $('tgTreeSummary');
    if (!target) return;
    const tree = data?.tree || {};
    const counts = tree.visible_node_counts || countByType(data?.nodes || []);
    const all = tree.source_node_counts || counts;
    const total = of => Object.values(of).reduce((sum, value) => sum + Number(value || 0), 0);
    const hidden = Math.max(0, total(all) - total(counts));
    target.innerHTML = safeHtml`${Object.keys(KINDS).filter(type => counts[type]).map(type => safeHtml`
      <li data-type="${type}"><i class="tg-dot"></i>${KINDS[type][1]} <b>${counts[type]}</b></li>`)}${hidden
  ? safeHtml`<li>${T.hidden} <b>${hidden}</b></li>` : ''}`;
  }

  function resetPlanExplore() {
    state.planExplore.expanded = new Set();
    state.planExplore.selectedNodeId = '';
    state.planExplore.childrenByParent = new Map();
    state.planExplore.parentByChild = new Map();
    state.planExplore.preferredParentByChild = new Map();
  }

  /* The tree begins with what stands right under the timetable. */
  function startPlanTree() {
    resetPlanExplore();
    const { nodesById, parentByChild } = indexPlanTree(state.graphData);
    const root = getPlanRoot(state.graphData, nodesById, parentByChild);
    if (root) expandPlanNode(root.id);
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
    if (IS_AR && node.type === 'TTScenario') names.push('الجدول');  // the word on the canvas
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
      setGraphToolStatus(say('Type a node name, course, section, or student ID.', 'اكتب اسم عقدة أو مقرر أو شعبة أو رقم طالب.'), 'warning');
      return;
    }
    if (state.graphMode === 'plan') {
      const match = findPlanNode(query);
      if (!match) {
        setGraphToolStatus(say(`No plan node found for "${query.trim()}".`, safeHtml`لا توجد عقدة في الخطة تطابق ${bdi(query.trim())}.`), 'warning');
        return;
      }
      revealPlanNode(match.id);
      openPane('selection');
      setGraphToolStatus(say(`Found ${nodeName(match)}. Path opened.`, safeHtml`عُثر على ${bdi(nodeName(match))} وفُتح المسار إليه.`));
      return;
    }
    /* Not the viewer's own search: it knows a node only by the label it was given. */
    const match = findPlanNode(query);
    const found = match ? state.graphViewer?.focusNode?.(match.id, true) : null;
    if (!found) {
      state.graphViewer?.cy?.nodes().removeClass('is-search-result');  // the mark of the last search
      setGraphToolStatus(say(`No visible node found for "${query.trim()}".`, safeHtml`لا توجد عقدة ظاهرة تطابق ${bdi(query.trim())}.`), 'warning');
      return;
    }
    state.graphSelection = { item: found, isEdge: false };
    openPane('selection');
    renderGraphDetail(found);
    setGraphToolStatus(focused(found));
  }

  function clearGraphExplorer(message) {
    destroyGraphViewer();
    state.graphSelection = { item: null, isEdge: false };
    state.pendingFocusNodeId = '';
    $('tgExplorerNodes').innerHTML = '';
    $('tgExplorerEdges').innerHTML = '';
    const canvas = $('tgGraphCanvas');
    if (canvas) canvas.innerHTML = '';
    show(canvas, false);
    show($('tgExplorerSvg'), false);
    if ($('tgTreeSummary')) $('tgTreeSummary').innerHTML = '';
    const empty = $('tgExplorerEmpty');
    put(empty, message || say('No graph loaded.', 'لم يُحمَّل المخطط.'));
    show(empty, true);
    renderGraphDetail(null);
    renderGraphTools();
    setGraphToolStatus('');
  }

  function renderGraphExplorer(data) {
    const viewData = state.graphMode === 'plan' ? buildVisiblePlanGraph(data) : data;
    renderTreeSummary(viewData);
    const graph = {
      nodes: (viewData.nodes || []).map(node => ({ ...node, label: nodeName(node) })),
      edges: (viewData.edges || []).filter(edge => edge.source && edge.target),
    };
    if (!graph.nodes.length) {
      clearGraphExplorer(say('This view has nothing to show for the timetable.', 'لا شيء في هذا العرض للجدول المختار.'));
      return;
    }
    show($('tgExplorerEmpty'), false);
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
    if (!canvas) {
      renderGraphWithSvg(data, graph);
      return;
    }
    $('tgExplorerEdges').innerHTML = '';
    $('tgExplorerNodes').innerHTML = '';
    show(canvas, true);
    show($('tgExplorerSvg'), false);

    try {
      state.graphViewer = new window.TimetableCyGraphViewer(canvas, {
        onReady: counts => {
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
            renderGraphNote(
              state.graphMode === 'plan' ? say('Timetable loaded', 'تم تحميل الجدول') : say('Graph loaded', 'تم تحميل المخطط'),
              graphSize(counts.nodes, counts.edges),
            );
          }
          renderGraphTools();
        },
        onSelect: (item, kind) => handleGraphSelection(item, kind === 'edge'),
        onError: err => {
          console.warn('Cytoscape render failed; using SVG fallback.', err);
          renderGraphWithSvg(data, graph);
        },
      });
      const waiting = () => {
        const selected = getSelectedPlanNode();
        if (selected) renderGraphDetail(selected);
        else if (state.graphMode === 'plan') {
          renderGraphNote(say('The whole timetable', 'الجدول كله'), say('Click a node to open what is under it. Drag a node to move it.',
            'انقر على عقدة لفتح ما تحتها. واسحب أي عقدة لتحريكها.'));
        } else renderGraphNote(say('Loading graph', 'جارٍ تحميل المخطط'), '');
      };
      /* A small graph is ready inside render(), so "loading" is drawn before it or it stays.
         The plan's text is a hint on what to do next, and is meant to stay. */
      if (state.graphMode !== 'plan') waiting();
      state.graphViewer.render({ ...graph, mode: data.mode || state.graphMode, root: KINDS.TTScenario[0] });
      if (state.graphMode === 'plan') waiting();
    } catch (err) {
      console.warn('Cytoscape render failed; using SVG fallback.', err);
      renderGraphWithSvg(data, graph);
    }
  }

  function renderGraphWithSvg(data, graph) {
    destroyGraphViewer();
    show($('tgGraphCanvas'), false);
    show($('tgExplorerSvg'), true);
    seedGraphPositions(graph.nodes);
    relaxGraph(graph.nodes, graph.edges);
    drawGraph(graph);
    renderGraphNote(say('SVG graph loaded', safeHtml`تم تحميل مخطط <bdi>SVG</bdi>`), safeHtml`${
      graphSize(data.summary?.nodes || graph.nodes.length, data.summary?.edges || graph.edges.length)} ${
      say('Cytoscape is not available, so this is the simpler drawing.', safeHtml`تعذّر تشغيل <bdi>Cytoscape</bdi>، فتُستخدم الرسمة المبسطة.`)}`);
  }

  function graphSize(nodes, edges) {
    return say(`${nodes} nodes and ${edges} relationships.`, safeHtml`العقد: ${bdi(nodes)}، العلاقات: ${bdi(edges)}.`);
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
    openPane('selection');
    if (isEdge || state.graphMode !== 'plan') {
      renderGraphDetail(item, isEdge);
      renderGraphTools();
      setGraphToolStatus(isEdge ? say('Relationship focused.', 'تم تحديد العلاقة.') : focused(item));
      return;
    }
    state.planExplore.selectedNodeId = item.id;
    if (expandPlanNode(item.id)) {
      state.pendingFocusNodeId = item.id;
      renderGraphExplorer(state.graphData);
      setGraphToolStatus(expandedMessage(item));
      return;
    }
    renderGraphDetail(item);
    renderTreeSummary(buildVisiblePlanGraph(state.graphData));
    renderGraphTools();
    setGraphToolStatus(focused(item));
  }

  function focused(node) {
    return say(`Focused ${nodeName(node)}.`, safeHtml`العنصر المحدد الآن: ${bdi(nodeName(node))}.`);
  }

  function expandedMessage(node) {
    return say(`Expanded ${nodeName(node)}.`, safeHtml`تم توسيع ${bdi(nodeName(node))}.`);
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
    $('tgExplorerEdges').innerHTML = safeHtml`${visibleEdges.map(edge => {
      const source = state.graphLayout.get(edge.source);
      const target = state.graphLayout.get(edge.target);
      return safeHtml`
        <line class="tg-svg-edge" data-edge-id="${edge.id}" data-tone="${edge.tone || 'neutral'}"
          x1="${source.x.toFixed(1)}" y1="${source.y.toFixed(1)}"
          x2="${target.x.toFixed(1)}" y2="${target.y.toFixed(1)}">
          <title>${edge.label} ${word(edge.detail || '')}</title>
        </line>
      `;
    })}`;
    $('tgExplorerNodes').innerHTML = safeHtml`${graph.nodes.map(node => {
      const p = state.graphLayout.get(node.id);
      const label = String(node.label || '').slice(0, 18);
      return safeHtml`
        <g class="tg-svg-node" data-node-id="${node.id}" data-type="${node.type}"
          transform="translate(${p.x.toFixed(1)} ${p.y.toFixed(1)})">
          <circle r="${Number(node.size || 10) + 5}"></circle>
          <text x="${Number(node.size || 10) + 12}" y="4">${label}</text>
          <title>${word(node.type)} ${node.label} ${node.detail || ''}</title>
        </g>
      `;
    })}`;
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

  /* What the page says of the graph itself, while nothing in it is chosen. */
  function renderGraphNote(title, text) {
    $('tgExplorerDetail').innerHTML = safeHtml`<div class="side-sec"><h4 class="tg-name">${title}</h4><p>${text}</p></div>`;
  }

  function renderGraphDetail(item, isEdge = false) {
    const target = $('tgExplorerDetail');
    if (!item) {
      renderGraphNote(T.noNodeSelected, T.selectHint);
      return;
    }
    const viewItem = demandEvidenceView(!isEdge && state.graphMode === 'plan' ? enrichPlanDetail(item) : item);
    const title = viewItem.label || viewItem.type;
    const detail = !viewItem.detail ? [] : isEdge ? [wordOrData(viewItem.detail)] : nodeDetail(viewItem);
    const meta = viewItem.meta || {};
    /* Two sections that clash have the number both by itself and among their details. */
    const common = viewItem.shared_students != null && !('Students with common course demand' in meta);
    target.innerHTML = safeHtml`
      <div class="side-sec">
        <div class="tg-about">
          <h4 class="tg-name">${title ? bdi(isEdge || !viewItem.label ? word(title) : nodeName(viewItem)) : T.selectedItem}</h4>
          ${isEdge || !KINDS[viewItem.type] ? '' : kindHtml(viewItem.type)}
        </div>
        ${detail.length ? lineOf(detail) : ''}
        ${item.type === 'TTSection' ? safeHtml`<a class="btn btn-sm btn-neutral tg-detail-link" href="${
          workspaceContextUrl('/timetable-workspace/split/', graphBoardContext(item))}">${T.openSplit}</a>` : ''}
      </div>
      <div class="side-sec">
        <dl class="facts at-end">
          ${!isEdge && state.graphMode === 'plan' ? renderTreePath(viewItem) : ''}
          ${isEdge && viewItem.type !== title ? safeHtml`<div><dt>${T.type}</dt><dd>${ltr(viewItem.type)}</dd></div>` : ''}
          ${common ? safeHtml`<div><dt>${T.commonDemand}</dt><dd>${viewItem.shared_students}</dd></div>` : ''}
          ${renderMetaRows(meta)}
          <div><dt>${T.id}</dt><dd>${ltr(viewItem.id || '-')}</dd></div>
        </dl>
      </div>
      ${renderDetailEvidence(viewItem, isEdge)}
    `;
    bindDetailPanelActions(target);
  }

  function enrichPlanDetail(item) {
    const children = getPlanChildren(item.id);
    if (!children.length) return item;
    const [one, many] = KINDS[CHILD_KIND[item.type]] || KINDS[getNodeById(children[0].target)?.type] || ['', ''];
    return {
      ...item,
      meta: {
        ...(item.meta || {}),
        [state.planExplore.expanded.has(item.id) ? 'Visible below' : 'Hidden below']: counted(
          children.length, one.toLowerCase(), many.toLowerCase(), many),
      },
    };
  }

  /* The details whose values are the server's words. Any other value is data. */
  const WORD_DETAILS = new Set(['Locked', 'Board type', 'Kind', 'Severity', 'Day']);
  function metaValue(label, value) {
    if (safeHtml.isSafe(value)) return value;
    /* As text first: safeHtml shows nothing for `false` and joins a list without commas. */
    const text = Array.isArray(value) ? value.join(', ') : String(value ?? '');
    if (WORD_DETAILS.has(label)) return word(text);
    if (label === 'Name') return bdi(courseDisplayName(text));
    if (label === 'Course') return bdi(courseName(text));
    if (label === 'Board') return bdi(boardName(text));
    if (label === 'Room' && text === 'UNASSIGNED') return say('No room', 'بلا قاعة');
    if (['Time', 'Start', 'End'].includes(label)) return ltr(hours(text));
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

  function renderDetailEvidence(item, isEdge) {
    if (isEdge) return renderEdgeEvidence(item);
    if (state.graphMode === 'plan') return renderPlanEvidence(item);
    return renderNetworkEvidence(item);
  }

  /* A way to another node of the graph: its kind, or how it is connected, and its name. */
  const wayTo = (node, about, parentId = '') => safeHtml`
    <button type="button" class="tg-row" data-tg-focus-node="${node.id}" data-tg-parent-node="${parentId}">
      <strong>${bdi(nodeName(node))}</strong><span>${about}</span>
    </button>`;

  function detailSection(title, content) {
    return safeHtml`<section class="side-sec"><h5 class="side-h">${title}</h5>${content}</section>`;
  }

  function renderEdgeEvidence(edge) {
    const end = id => getNodeById(id) || { id, label: id };
    return detailSection(T.relationshipEnds, [wayTo(end(edge.source), T.source), wayTo(end(edge.target), T.target)]);
  }

  function renderPlanEvidence(item) {
    const parent = getPlanParent(item.id);
    const children = getPlanChildren(item.id).map(edge => getNodeById(edge.target)).filter(Boolean);
    const sectionOps = item.type === 'TTSection' ? renderSectionOperations(item) : '';
    if (!parent && !children.length) return sectionOps;
    return safeHtml`${detailSection(T.treeNavigation, [
      parent ? wayTo(parent, T.parent) : '',
      ...children.slice(0, 12).map(child => wayTo(child, kindHtml(child.type || ''), item.id)),
      children.length > 12 ? safeHtml`<p>${say(`${children.length - 12} more`, safeHtml`عناصر أخرى: ${bdi(children.length - 12)}`)}</p>` : '',
    ])}${sectionOps}`;
  }

  function renderNetworkEvidence(item) {
    const edges = connectedEdgesForNode(item.id);
    const sectionOps = item.type === 'TTSection' ? renderSectionOperations(item) : '';
    if (!edges.length) return sectionOps;
    const rows = edges.slice(0, 12).map(edge => {
      const label = demandEvidenceView(edge).label || edge.type || 'REL';
      const shared = edge.shared_students != null
        ? say(`, ${edge.shared_students} students with common course demand`,
          safeHtml`، طلاب لديهم طلب مشترك: ${bdi(edge.shared_students)}`)
        : '';
      return wayTo(counterpartForEdge(edge, item.id), safeHtml`${bdi(word(label))}${shared}`);
    });
    return safeHtml`${detailSection(T.connected, [
      ...rows,
      edges.length > 12 ? safeHtml`<p>${say(`${edges.length - 12} more relationships in this lens`,
        safeHtml`علاقات أخرى في هذا العرض: ${bdi(edges.length - 12)}`)}</p>` : '',
    ])}${sectionOps}`;
  }

  function placementIdForSection(item) {
    return item?.meta?.Placement || '';
  }

  function candidateKey(candidate) {
    return `${candidate.day}|${candidate.start}|${candidate.end}`;
  }

  /* "Sun 08:00–09:00" of a move. */
  function slotName(candidate) {
    const day = DAYS[candidate.day] || candidate.day;
    const time = `${candidate.start}–${candidate.end}`;
    return IS_AR ? safeHtml`${day} ${ltr(time)}` : `${day} ${time}`;
  }

  /* What clashes, now or after a move. */
  const impact = one => [
    counted(one.critical_count || 0, 'critical', 'critical', 'حرجة'),
    counted(one.warning_count || 0, 'warning', 'warnings', 'تحذيرات'),
    counted(one.student_affected_count || 0, 'student', 'students', 'الطلاب'),
  ];

  function badgeText(candidate) {
    const badge = candidate.badge || candidate.tone || 'Candidate';
    const many = IS_AR && /^(\d+) students$/.exec(badge);
    return many ? safeHtml`الطلاب: ${bdi(many[1])}` : word(badge);
  }

  const TONES = { clean: 'ok', risky: 'warning', avoid: 'critical' };

  /* The other times the server would allow, and what each of them would cost. */
  function renderSectionOperations(item) {
    const placementId = placementIdForSection(item);
    if (!placementId) return detailSection(T.sectionOps, safeHtml`<p>${T.noPlacement}</p>`);
    const ask = words => safeHtml`
      <button type="button" class="btn btn-sm btn-neutral" data-tg-placement-slots="${placementId}">${words}</button>`;
    const cached = state.sectionOps.get(String(placementId));
    if (!cached) return detailSection(T.sectionOps, ask(T.loadSlots));
    if (cached.loading) return detailSection(T.sectionOps, safeHtml`<p>${T.loadingSlots}</p>`);
    if (cached.error) return detailSection(T.sectionOps, [safeHtml`<p>${cached.error}</p>`, ask(T.retry)]);
    const answer = cached.data || {};
    const candidates = (answer.candidates || []).slice(0, 5);
    const selected = candidates.find(candidate => candidateKey(candidate) === cached.previewKey) || candidates[0];
    const rows = candidates.map(candidate => safeHtml`
      <div class="tg-slot">
        <div class="tg-candidate-head">
          <strong>${slotName(candidate)}</strong>
          <span class="pill-status" data-tone="${TONES[candidate.tone] || ''}">${badgeText(candidate)}</span>
          <button type="button" class="btn btn-sm btn-ghost" aria-pressed="${String(candidate === selected)}"
            data-tg-preview-slot="${candidateKey(candidate)}" data-tg-placement-id="${placementId}">${T.preview}</button>
        </div>
        ${lineOf([...impact(candidate), safeHtml`${T.gain} ${ltr(candidate.impact_improvement || 0)}`])}
        ${candidate === selected ? renderMovePreview(candidate) : ''}
      </div>
    `);
    return detailSection(T.sectionOps, [
      lineOf([T.now, ...impact(answer.current_impact || {})]),
      rows.length ? rows : safeHtml`<p>${T.noCandidates}</p>`,
      ask(T.recalculate),
    ]);
  }

  /* What speaks against the time that is looked at. */
  function renderMovePreview(candidate) {
    const evidence = (candidate.evidence || []).slice(0, 5);
    if (!evidence.length) return safeHtml`<p>${T.noEvidence}</p>`;
    return evidence.map(item => safeHtml`
      <div class="tg-preview-evidence" data-tone="${item.tone || ''}">
        <strong>${item.title || item.kind ? evidenceText(item.title || item.kind) : T.evidence}</strong>
        <span>${evidenceText(item.detail || '')}${item.student_count
          ? say(`, ${counted(item.student_count, 'student', 'students', '')}`, safeHtml`، الطلاب: ${bdi(item.student_count)}`) : ''}</span>
      </div>
    `);
  }

  function bindDetailPanelActions(target) {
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
      setGraphToolStatus(focused(node || { id: nodeId }));
      return;
    }
    const raw = state.graphViewer?.focusNode?.(nodeId, true);
    if (raw) {
      state.graphSelection = { item: raw, isEdge: false };
      renderGraphDetail(raw);
      setGraphToolStatus(focused(raw));
    }
  }

  async function loadSectionSlotCandidates(placementId) {
    if (!placementId) return;
    const key = String(placementId);
    state.sectionOps.set(key, { loading: true });
    renderGraphDetail(state.graphSelection.item, state.graphSelection.isEdge);
    setGraphToolStatus(T.loadingSlots);
    try {
      const data = await api(placementUrlFor(cfg.slotCandidatesUrlTemplate, placementId));
      const best = (data.candidates || [])[0];
      state.sectionOps.set(key, { loading: false, data, previewKey: best ? candidateKey(best) : '' });
      renderGraphDetail(state.graphSelection.item, state.graphSelection.isEdge);
      const clean = (data.candidates || []).filter(candidate => candidate.tone === 'clean').length;
      setGraphToolStatus(say(`${clean} clean ${clean === 1 ? 'time' : 'times'} found for this section.`, safeHtml`أوقات بلا تعارض لهذه الشعبة: ${bdi(clean)}.`), clean ? '' : 'warning');
    } catch (err) {
      state.sectionOps.set(key, { loading: false, error: err.message ? problem(err.message) : say('The safe times could not be loaded.', 'تعذّر تحميل الأوقات الآمنة.') });
      renderGraphDetail(state.graphSelection.item, state.graphSelection.isEdge);
      setGraphToolStatus(say('The safe times could not be loaded.', 'تعذّر تحميل الأوقات الآمنة.'), 'warning');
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
    if (candidate) setGraphToolStatus(say(`Previewing ${slotName(candidate)}.`, safeHtml`معاينة: ${slotName(candidate)}.`));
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
    /* The first step is called what the drawing calls it. */
    const path = labels.reverse().map(node => (node.type === 'TTScenario' ? KINDS.TTScenario[0] : nodeName(node)));
    return safeHtml`<div><dt>${T.treePath}</dt><dd>${IS_AR
      ? path.map((name, index) => safeHtml`${index ? ' ← ' : ''}${bdi(name)}`)
      : path.join(' → ')}</dd></div>`;
  }

  function expandSelectedGraphNode() {
    if (state.graphMode !== 'plan') {
      setGraphToolStatus(say('Expansion is available in Plan View.', 'التوسيع متاح في عرض الخطة.'), 'warning');
      return;
    }
    const nodeId = getSelectedGraphNodeId();
    if (!nodeId) {
      setGraphToolStatus(say('Select a plan node before expanding.', 'اختر عقدة في الخطة قبل التوسيع.'), 'warning');
      return;
    }
    const node = (state.graphData.nodes || []).find(item => item.id === nodeId);
    if (!expandPlanNode(nodeId)) {
      setGraphToolStatus(say(`${nodeName(node || { id: nodeId })} has no hidden children.`, safeHtml`لا عناصر مخفية تحت ${bdi(nodeName(node || { id: nodeId }))}.`), 'warning');
      return;
    }
    state.planExplore.selectedNodeId = nodeId;
    state.pendingFocusNodeId = nodeId;
    renderGraphExplorer(state.graphData);
    setGraphToolStatus(expandedMessage(node || { id: nodeId }));
  }

  function collapseSelectedGraphBranch() {
    if (state.graphMode !== 'plan') {
      setGraphToolStatus(say('Collapse branch is available in Plan View.', 'طي الفرع متاح في عرض الخطة.'), 'warning');
      return;
    }
    const nodeId = getSelectedGraphNodeId();
    if (!nodeId) {
      setGraphToolStatus(say('Select a plan node before collapsing.', 'اختر عقدة في الخطة قبل الطي.'), 'warning');
      return;
    }
    const node = (state.graphData.nodes || []).find(item => item.id === nodeId);
    if (!collapsePlanBranch(nodeId)) {
      setGraphToolStatus(say(`${nodeName(node || { id: nodeId })} is already collapsed.`, safeHtml`${bdi(nodeName(node || { id: nodeId }))} مطوية بالفعل.`), 'warning');
      return;
    }
    state.planExplore.selectedNodeId = nodeId;
    state.pendingFocusNodeId = nodeId;
    renderGraphExplorer(state.graphData);
    setGraphToolStatus(say(`Collapsed ${nodeName(node || { id: nodeId })}.`, safeHtml`تم طي ${bdi(nodeName(node || { id: nodeId }))}.`));
  }

  function fitted() {
    return say('Graph fitted to the stage.', 'تمت ملاءمة المخطط للمساحة.');
  }

  function runViewerCommand(command, ...args) {
    const viewer = state.graphViewer;
    if (!viewer || typeof viewer[command] !== 'function') {
      setGraphToolStatus(say('Graph renderer is not ready yet.', 'المخطط غير جاهز بعد.'), 'warning');
      return false;
    }
    const ok = viewer[command](...args);
    if (!ok) setGraphToolStatus(say('Graph command could not run.', 'تعذّر تنفيذ الأمر على المخطط.'), 'warning');
    return Boolean(ok);
  }

  function bind() {
    $('tgLoadScenarios').addEventListener('click', loadScenarios);
    $('tgPreview').addEventListener('click', () => previewScenario($('tgScenario').value));
    $('tgSync').addEventListener('click', syncScenario);
    $('tgCheck').addEventListener('click', checkStatus);
    document.querySelectorAll('[data-tg-mode]').forEach(button => {
      button.addEventListener('click', () => {
        document.querySelectorAll('[data-tg-mode]').forEach(item => item.setAttribute('aria-pressed', String(item === button)));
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
    document.querySelectorAll('[data-tg-pane]').forEach(tab => {
      tab.addEventListener('click', () => openPane(tab.dataset.tgPane));
    });
    $('tgPlanReset')?.addEventListener('click', () => {
      startPlanTree();
      renderGraphExplorer(state.graphData);
      setGraphToolStatus(say('The tree starts again at the timetable.', 'عادت الشجرة إلى بدايتها.'));
    });
    $('tgGraphFit')?.addEventListener('click', () => {
      if (runViewerCommand('fit')) setGraphToolStatus(fitted());
    });
    $('tgGraphZoomIn')?.addEventListener('click', () => {
      if (runViewerCommand('zoomBy', 1.22)) setGraphToolStatus(say('Zoomed in.', 'تم التكبير.'));
    });
    $('tgGraphZoomOut')?.addEventListener('click', () => {
      if (runViewerCommand('zoomBy', 0.82)) setGraphToolStatus(say('Zoomed out.', 'تم التصغير.'));
    });
    $('tgGraphLayout')?.addEventListener('click', () => {
      if (runViewerCommand('relayout')) setGraphToolStatus(say('Layout recalculated.', 'أُعيد ترتيب المخطط.'));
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
