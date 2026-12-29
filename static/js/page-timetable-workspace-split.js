/* ══════════════════════════════════════════════════════════════════
   Timetable Workspace — Split-Pane Host (direct render)
   ────────────────────────────────────────────────────────────────
   Renders four independent compact workspace panes into one screen.
   Each pane shows a lecture grid + lab grid for the currently
   selected term + group, sized to fit without scroll. Talks to the
   same /ops/tw/ API surface the main page uses for placement
   mutation, board fetch, scenario publish/export/optimise.
   ══════════════════════════════════════════════════════════════════ */

const IS_AR = LANGUAGE_CODE === 'ar';
const CSRF = document.querySelector('[name=csrfmiddlewaretoken]')?.value || djCsrfToken;
const $ = id => document.getElementById(id);

const T = {
  selectScenario: IS_AR ? 'اختر سيناريو' : 'Select scenario',
  selectBoard: IS_AR ? 'اختر لوحة' : 'Select a board',
  publishConfirm: IS_AR ? 'نشر هذا السيناريو؟' : 'Publish this scenario?',
  optimiseConfirm: IS_AR ? 'تشغيل التحسين (بدون إعادة توليد)؟ قد يستغرق عدة دقائق.' : 'Run Optimise Current (no regenerate)? This can take several minutes.',
  noScenario: IS_AR ? 'لا يوجد سيناريو' : 'No scenario selected',
  group: IS_AR ? 'مج' : 'G',
  courses: IS_AR ? 'مقررات' : 'courses',
  placed: IS_AR ? 'موضوعة' : 'Placed',
  clashShort: IS_AR ? 'تعارضات' : 'clash',
  noClash: IS_AR ? 'نظيفة' : 'Clean',
  labs: IS_AR ? 'المعامل' : 'Labs',
  noLab: IS_AR ? 'لا معامل لهذه المجموعة' : 'No labs for this group',
  moveFail: IS_AR ? 'تعذّر النقل' : 'Move failed',
  moveOk: IS_AR ? 'تم النقل' : 'Moved',
  reloadPane: IS_AR ? 'إعادة تحميل اللوحة' : 'Reload pane',
  maximisePane: IS_AR ? 'تكبير اللوحة' : 'Maximise pane',
  restorePanes: IS_AR ? 'استعادة العرض المقسّم' : 'Restore split layout',
  search: IS_AR ? 'بحث' : 'Search',
  students: IS_AR ? 'طالب' : 'st',
  hiddenByLens: IS_AR ? 'مخفية بالعدسة' : 'hidden by lens',
  hiddenBySearch: IS_AR ? 'مخفية بالبحث' : 'hidden by search',
};

/* The server's refusals of a write that this page says in its own words
   (stage 3, B1), for a caller with no handler of its own (a create, a
   remove, an undo or a redo; a move too), where they used to reach the
   console only: a section another scenario owns, and a section label already
   placed in the scenario, named with the first free label the server found.
   The words are classic's (serverRefusalWords in
   page-timetable-workspace.js), copied: the test "classic and split say the
   same words…" pins the two copies together until stage 3 gives them one
   home (E2's timetable-section-labels.js, D5's timetable-remove-flow.js),
   which deletes both copies and that test. '' for any other refusal, which
   api() says with the server's own words. */
const TEACHER_RULE_KIND = IS_AR ? 'المدرّس غير متاح في هذا الوقت' : 'Teacher not available at this time';
const ltrIsolate = text => `${String.fromCharCode(0x2066)}${text}${String.fromCharCode(0x2069)}`;
/* The room as the page says it. A class without one is stored with the placer's mark UNASSIGNED (or with
   nothing): the Arabic page says so in words, the English one shows what is stored. */
const roomSaid = room => (IS_AR && String(room || '').trim().toUpperCase() === 'UNASSIGNED' ? 'بلا قاعة' : room);
function serverRefusalWords(error) {
  const code = error && typeof error === 'object' ? error.code : '';
  if (code === 'PLACEMENT_EXTERNALLY_OWNED') {
    return IS_AR ? 'يملك سيناريو آخر وقت هذه الشعبة وقاعتها؛ عدّلها هناك.' : "Another scenario owns this section's time and room; change it there.";
  }
  if (code !== 'SECTION_LABEL_IN_USE') return '';
  const { course_code: course = '', label = '', next_free: next = '' } = error.details || {};
  // One isolate around the pair, so Arabic never shows it as “S1 CS112”.
  const pair = [course, label].filter(Boolean).join(' ');
  const name = pair ? ltrIsolate(pair) : '';
  if (IS_AR) {
    const placed = name ? `الشعبة ${name} موضوعة بالفعل في هذا السيناريو.` : 'هذه الشعبة موضوعة بالفعل في هذا السيناريو.';
    return next ? `${placed} أول شعبة متاحة: ${ltrIsolate(next)}.` : placed;
  }
  const placed = `${name || 'This section'} is already placed in this scenario.`;
  return next ? `${placed} The next free section is ${ltrIsolate(next)}.` : placed;
}
/* Says such a refusal (a warning: a rule refused the write, nothing failed).
   A label in use reads the budget again, so the list counts it. True when it
   spoke: api() then tells a caller that asked (`_worded`), so the caller does
   not say its own "failed" over it.

   A create of a section in a weekly shape its course is no longer taught in
   (FULL_SECTION_PATTERN_REQUIRED: the course's weekly meetings were changed,
   here or in another tab, after its targets were read) is said here too,
   never in serverRefusalWords, which stays classic's copy: classic says it
   in its Place dialog, which reads the patterns again. Here the budget is
   read again and the section being placed, if any, starts again from its
   course's row, so its targets are the shape it is taught in now. */
function sayServerRefusal(body) {
  if (body?.error?.code === 'FULL_SECTION_PATTERN_REQUIRED') {
    notify.warning(shapeRefusalWords(body.error));
    const assist = S.createAssist.active ? S.createAssist.requestToken : null;
    loadSidebarBudget().then(() => {
      // Only the placing it refused: not one ended or started meanwhile.
      if (assist !== null && S.createAssist.active && S.createAssist.requestToken === assist) restartCreateSectionAssist();
    });
    return true;
  }
  const words = serverRefusalWords(body?.error);
  if (!words) return false;
  notify.warning(words);
  if (body.error.code === 'SECTION_LABEL_IN_USE') loadSidebarBudget();
  return true;
}
/* FULL_SECTION_PATTERN_REQUIRED in the page's language: in English the
   server's words, which name the course's shape and the minutes refused
   ("STAT103 meets 2 × 100 min a week in this scenario; …"); in Arabic the
   shape's minutes (`details.expected_durations`) in the digits of the
   server's shape labels, or, for a refused number of meetings, which names
   no shape, that the section needs its whole weekly pattern. */
function shapeRefusalWords(error) {
  if (!IS_AR) return error.message || 'Nothing was placed: this course meets another way a week now.';
  const { course_code: code = '', expected_durations: minutes } = error.details || {};
  const course = code ? ltrIsolate(code) : 'هذا المقرر';
  const lengths = (Array.isArray(minutes) ? minutes : []).map(Number).filter(n => n > 0).sort((a, b) => a - b);
  if (!lengths.length) return `لم يُوضع شيء: يحتاج ${course} الآن إلى نمطه الأسبوعي كاملاً.`;
  const text = lengths.length > 1 && lengths.every(n => n === lengths[0]) ? `${lengths.length} × ${lengths[0]}` : lengths.join(' + ');
  return `لم يُوضع شيء: يجتمع ${course} في هذا السيناريو بواقع ${text.replace(/\d/g, digit => '٠١٢٣٤٥٦٧٨٩'[digit])} دقيقة أسبوعياً.`;
}

const DAYS = ['SUN', 'MON', 'TUE', 'WED', 'THU'];
const DAY_LABELS = IS_AR
  ? ['الأحد', 'الاثنين', 'الثلاثاء', 'الأربعاء', 'الخميس']
  : ['Sun', 'Mon', 'Tue', 'Wed', 'Thu'];

/* The columns a board's scenario really uses: the server's effective config
   (its own, or the defaults). The page keeps no defaults of its own — its old
   ones had neither the online windows nor the workspace's Lab 6. */
function boardLectureSlots(data) {
  return (data && (data.effective_slot_config || data.slot_config)) || [];
}
function boardLabSlots(data) {
  return (data && (data.effective_lab_slot_config || data.lab_slot_config)) || [];
}

/* ── State ── */
const S = {
  scenarios: [],
  scenarioId: null,
  scenarioMeta: null,
  scenarioSummary: null,
  boards: [],
  crossBoardClashCount: 0,
  // Up to 16 pane slots (a 4×4 matrix is the max the picker exposes).
  // The current layout (cols × rows) decides how many are visible; the
  // rest carry `hidden` on their DOM node and no boardId.
  panes: Array.from({ length: 16 }, () => ({ boardId: null, group: 0, groupKey: null, boardData: null, loadRevision: 0 })),
  // Global undo/redo stacks shared across panes, matching the main page's
  // single-stack model. Each action has enough state to fully revert.
  undoStack: [],
  redoStack: [],
  selectedPaneIdx: null,
  selectedPlacementId: null,
  search: '',
  // When on, clicking an empty grid cell toggles it as an institutionally
  // blocked slot (scenario.blocked_slots) — enforced by the planner + publish.
  // A day name blocks the whole day, a period number the whole period.
  blockMode: false,
  protections: {
    instructors: new Set(),
    rooms: new Set(),
    times: new Set(),
  },
  // Data-driven grid shape. Anything from 1×1 up to 4×4 is allowed;
  // the actual upper bound at runtime is also gated by viewport fit.
  cols: 2,
  rows: 2,
  maximised: null,
  dragSource: null,
  slotAssist: {
    active: false,
    paneIdx: null,
    placementId: null,
    kind: null,
    candidates: new Map(),
    requestToken: 0,
    pendingMove: null,
    deepRepairRun: null,
    deepRepairLoading: false,
    analysis: null, // a promise of the newest one (slotAnalysisBack)
  },
  createAssist: {
    active: false,
    payload: null,
    targetPaneIdxs: [],
    candidates: new Map(),
    requestToken: 0,
    loading: false,
  },
  planLens: {
    plans: [],
    courses: {},
    sections: {},
    active: 'ALL',
    loaded: false,
  },
  // Programme lanes (owner 2026-12-01; display only): the panes group their
  // sections by programme or by section number (one choice with the main
  // workspace, kept in this browser), and by the lanes of a snapshot that
  // never moves while the user edits (takeSplitLanes).
  groupBy: splitGroupBy(),
  lanes: null,
  // The student groups read (readSplitGroups).
  studentGroups: noSplitGroups(),
};
/* Student groups until the user chooses another view, on this page or on the
   main workspace (its readGroupBy: `tw.groupBy` is the choice from before there
   were student groups). */
function splitGroupBy() {
  try {
    const chosen = localStorage.getItem('tw.boardGrouping');
    if (['groups', 'programme', 'section'].includes(chosen)) return chosen;
    return localStorage.getItem('tw.groupBy') === 'section' ? 'section' : 'groups';
  } catch (_) { return 'groups'; }
}

// 16 pane labels (A..P) so every visible pane has a stable, readable name
// in the board-bar and status ribbon.
const POS_LABELS = Array.from('ABCDEFGHIJKLMNOP', letter => (IS_AR ? `اللوحة ${ltrIsolate(letter)}` : `Pane ${letter}`));

/* Number of panes currently visible = cols × rows. */
function paneCount() {
  return S.cols * S.rows;
}

// Minimum pane footprint for readable cell content. Matches the CSS
// grid measurements (5-day ruler + min 80px cell + padding).
const MIN_PANE_W = 440;
const MIN_PANE_H = 240;
// Chrome reserved for .tws-body side panels + .tws-quad gaps/padding.
const QUAD_CHROME_X = 16; // 6px padding × 2 + a few px gap buffer
const QUAD_CHROME_Y = 16;
// Vertical space consumed by topbar + boards-bar + ctrls + status below .tws-quad.
const TWS_CHROME_Y = 112;

/* Maximum cols/rows that fit the current viewport without squishing cells. */
function viewportMaxCols() {
  const body = document.getElementById('twsBody');
  const sb = body && body.classList.contains('sb-open') ? 240 : 0;
  const rp = body && body.classList.contains('rp-open') ? 300 : 0;
  const avail = window.innerWidth - sb - rp - QUAD_CHROME_X;
  return Math.max(1, Math.min(4, Math.floor(avail / MIN_PANE_W)));
}
function viewportMaxRows() {
  const avail = window.innerHeight - TWS_CHROME_Y - QUAD_CHROME_Y;
  return Math.max(1, Math.min(4, Math.floor(avail / MIN_PANE_H)));
}

// Right inspector panel state
const RP = {
  open: false,
  tab: 'issues',
  drawn: null, // the tab that began the panel's content (startTab)
  capacity: {}, // boardId -> capacity response
  studentBlockers: {
    token: 0,
    scenarioId: null,
    data: null,
    activeCourse: null,
  },
  fixQueue: {
    token: 0,
    cache: {},
    unread: {}, // how often a class gave no answer
    items: [],
    exact: {}, // by class, what the exact analysis has found of its times (keepExactVerdicts)
    changing: 0, // writes under way that may change the timetable (lastLook)
    applying: false,
    unjudgedMove: null, // the suggested move just made, if it could not be fully checked
  },
  builder: {
    token: 0,
    resolverToken: 0,
    readiness: null,
    actions: [],
    activeAction: null,
    resolver: null,
    roomCache: {},
    studentCache: {},
  },
  repair: {
    token: 0,
    placementId: null,
    run: null,
    mode: 'conservative',
    moveScope: 'single_session',
    blockedIdsText: '',
    busy: false,
  },
  globalRepair: {
    plan: null,
    busy: false,
    token: 0,
    mode: 'conservative',
    maxPlacements: 8,
    maxSolverSeconds: 5,
    courseKeysText: '',
  },
};

// Bottom panel state
const BP = {
  open: false,
  tab: 'demand',
  drawn: null,
};

// Left sidebar state
// `budgetFor`: the scenario `budget` was read for (null while nothing of the
// scenario shown is read). `budgetReads`: changed when the page starts on
// another scenario, so a sidebar read still in flight for the previous one is
// dropped when it answers.
const SB = {
  open: false,
  budget: [],
  budgetFor: null,
  budgetReads: 0,
  search: '',
};

/* ── API helpers ── */
const REQUEST_FAILURE = window.TimetableRequestFailure;
const failureWords = answer => [answer.error?.message, answer.error, answer.message].find(text => text && typeof text === 'string');
/* A refusal in the page's language; one with no Arabic (serverArabic) goes on as
   it came, and who shows it sets it apart. */
const refusalSaid = text => (IS_AR && text && serverArabic(text)) || text;
// Copy needs a stable, loaded source. Keep the scenario picker on that
// source during a save so its completion updates the correct board and undo history.
const COPY_ACTIVITY = { pending: null, writes: 0, loading: 0, optimising: false,
  copiedScenarioId: window.history.state?.timetableCopiedScenario || null };
/* Published, or a timetable this person may only view (timetable-access.js). */
function splitViewOnly() {
  return Boolean(globalThis.TimetableAccess?.viewOnly(S.scenarioMeta));
}
function splitReadOnly() {
  return S.scenarioMeta?.status === 'published' || splitViewOnly();
}
function splitReadOnlyWords() {
  if (S.scenarioMeta?.status !== 'published' && splitViewOnly()) return globalThis.TimetableAccess.viewOnlyWords();
  return IS_AR ? 'السيناريو منشور' : 'Published scenarios are read-only';
}
/* A change is not even started on a timetable this person may only view: says why. */
function heldBack() {
  if (!splitViewOnly()) return false;
  notify.warning(splitReadOnlyWords());
  return true;
}
function splitCanCopyScenario() {
  return Boolean(S.scenarioId && S.scenarioMeta && !splitViewOnly() && String($('twsScenario')?.value) === String(S.scenarioId)
    && !COPY_ACTIVITY.pending && !COPY_ACTIVITY.writes && !COPY_ACTIVITY.loading && !COPY_ACTIVITY.optimising
    && !pendingLockPlacements.size && !$('twsGenSubmit')?.disabled);
}
function syncCopyScenarioControl() {
  if ($('twsCopyScenario')) $('twsCopyScenario').disabled = !splitCanCopyScenario();
  const selector = $('twsScenario');
  if (selector) selector.disabled = Boolean(COPY_ACTIVITY.pending || COPY_ACTIVITY.writes);
  OWN_TIME?.sync();
}
/* Heavy previews (rooms, outcomes, slot candidates, move analysis) share a
   small server lane that keeps threads free for saves and the health check.
   A full lane answers 503 SERVER_BUSY with Retry-After at once: the newest
   request of a kind waits that long and asks again, so a panel keeps its
   loading state instead of going blank. A newer request of the same kind
   aborts the older one, and a burst of clicks waits PREVIEW_DEBOUNCE_MS so
   only the last selection is sent. */
const PREVIEW_DEBOUNCE_MS = 280;
const PREVIEW_BUSY_RETRIES = 6;
const PREVIEW = { inflight: new Map(), lastStart: new Map() };
function previewWait(ms, signal) {
  return new Promise(resolve => {
    if (signal?.aborted) { resolve(); return; }
    const timer = setTimeout(resolve, ms);
    signal?.addEventListener('abort', () => { clearTimeout(timer); resolve(); }, { once: true });
  });
}
function abortPreview(kind) {
  const controller = PREVIEW.inflight.get(kind);
  if (controller) controller.abort();
  PREVIEW.inflight.delete(kind);
}
function serverBusy(response, body) {
  return response.status === 503 && (body?.code === 'SERVER_BUSY' || body?.error?.code === 'SERVER_BUSY');
}
async function previewFetch(url, options, { kind = '', debounce = false } = {}) {
  const controller = new AbortController();
  if (kind) {
    const burst = PREVIEW.inflight.has(kind) || Date.now() - (PREVIEW.lastStart.get(kind) || 0) < PREVIEW_DEBOUNCE_MS;
    abortPreview(kind);
    PREVIEW.inflight.set(kind, controller);
    PREVIEW.lastStart.set(kind, Date.now());
    if (debounce || burst) await previewWait(PREVIEW_DEBOUNCE_MS, controller.signal);
  }
  try {
    for (let attempt = 0; ; attempt++) {
      if (controller.signal.aborted) return { superseded: true };
      const response = await fetch(url, { ...options, signal: controller.signal });
      if (controller.signal.aborted) return { superseded: true };
      if (response.ok || response.status !== 503) return { response };
      let body = null;
      try { body = await response.json(); } catch {}
      if (!serverBusy(response, body) || attempt >= PREVIEW_BUSY_RETRIES) return { response, body };
      const seconds = Number(response.headers?.get?.('Retry-After')) || 2;
      await previewWait(Math.min(30, Math.max(1, seconds)) * 1000, controller.signal);
    }
  } catch (e) {
    if (controller.signal.aborted) return { superseded: true };
    throw e;
  } finally {
    if (kind && PREVIEW.inflight.get(kind) === controller) PREVIEW.inflight.delete(kind);
  }
}
/* `_worded(code)`: told when a write with no onError was refused for a rule
   the page says in its own words (sayServerRefusal, B1), so a caller that
   says its own "failed" on null stays quiet instead of repeating it.

   A failure no caller speaks for is said here (timetable-request-failure.js:
   the server's words or a sentence, never a bare status). `_quiet`: the
   caller says its own, or can do without the answer. A preview the server
   refuses (a 4xx) offers nothing and stays in the console: nobody asked for
   it by hand. The end of the session is always said, with the way back in.

   `_search`: a POST that only looks for something. Any other may change the
   timetable: once it is back, what the exact analysis has found counts no
   more, nor does what was asked for meanwhile. Once it is made, the note
   about the move before it goes as well. */
async function api(url, opts = {}, onError = null) {
  const { _copyToken, _preview, _search, _worded, ...requestOptions } = opts;
  const writes = !['GET', 'HEAD'].includes((opts.method || 'GET').toUpperCase());
  const held = writes ? globalThis.TimetableAccess?.holdsBack(S.scenarioMeta, url) : '';
  if (held) {
    if (onError) onError(held); else notify.warning(held);
    return null;
  }
  if (_preview) {
    // A preview reads: it neither waits for nor blocks a scenario copy.
    const o = Object.assign({ credentials: 'same-origin', headers: {} }, requestOptions);
    if (opts.method && opts.method !== 'GET') o.headers['X-CSRFToken'] = CSRF;
    const previewOptions = typeof _preview === 'object' ? _preview : { kind: typeof _preview === 'string' ? _preview : '' };
    try {
      const { response: r, body, superseded } = await previewFetch(url, o, previewOptions);
      if (superseded) return null;
      if (!r.ok) {
        let msg = REQUEST_FAILURE?.sentence(r.status) || `${r.status}`;
        let answer = body;
        try { answer ||= await r.json(); msg = refusalSaid(failureWords(answer)) || msg; } catch {}
        console.error('api error', url, msg);
        const failure = REQUEST_FAILURE?.read(r, answer);
        if (onError) onError(failure?.ended ? failure.text : msg);
        else if (failure && !failure.ended && !opts._quiet && r.status >= 500) REQUEST_FAILURE.say(msg);
        return null;
      }
      return await r.json();
    } catch (e) {
      console.error(e);
      const failure = REQUEST_FAILURE?.read(null, null, e);
      if (onError) onError(failure?.text || e.message || String(e));
      else if (failure && !failure.ended && !opts._quiet) REQUEST_FAILURE.say(failure.text);
      return null;
    }
  }
  if (writes && COPY_ACTIVITY.pending && _copyToken !== COPY_ACTIVITY.pending) {
    const message = IS_AR ? 'انتظر انتهاء نسخ السيناريو.' : 'Wait for the scenario copy to finish.';
    if (onError) onError(message); else notify.warning(message);
    return null;
  }
  const changes = writes && !_search;
  if (writes) { COPY_ACTIVITY.writes++; syncCopyScenarioControl(); }
  if (changes) RP.fixQueue.changing += 1;
  const o = Object.assign({ credentials: 'same-origin', headers: {} }, requestOptions);
  if (opts.method && opts.method !== 'GET') {
    o.headers['X-CSRFToken'] = CSRF;
  }
  try {
    const r = await fetch(url, o);
    if (!r.ok) {
      let msg = REQUEST_FAILURE?.sentence(r.status) || `${r.status}`;
      let body = null;
      try {
        const d = await r.json(); body = d; msg = refusalSaid(failureWords(d)) || msg;
        const seedLabel = runSeedText(d.error?.details || d);
        if (seedLabel) msg += ` · ${seedLabel}`;
      } catch {}
      console.error('api error', url, msg);
      const failure = REQUEST_FAILURE?.read(r, body);
      // The body and status too, for a caller that can say more than the message.
      if (onError) onError(failure?.ended ? failure.text : msg, body, r.status);
      else if (sayServerRefusal(body)) _worded?.(body.error.code);
      else if (failure && !failure.ended && !_worded && !opts._quiet) REQUEST_FAILURE.say(msg, writes);
      return null;
    }
    const answer = await r.json();
    if (changes) keepUnjudgedMove(null);
    return answer;
  } catch (e) {
    console.error(e);
    const failure = REQUEST_FAILURE?.read(null, null, e);
    if (onError) onError(failure?.text || e.message || String(e));
    else if (failure && !failure.ended && !_worded && !opts._quiet) REQUEST_FAILURE.say(failure.text, writes);
    return null;
  } finally {
    if (writes) { COPY_ACTIVITY.writes--; syncCopyScenarioControl(); }
    if (changes) { RP.fixQueue.changing -= 1; forgetExactVerdicts(); }
  }
}

/* Resolve after `ms` — used by the planner-job poll loop. */
const sleep = ms => new Promise(r => setTimeout(r, ms));

/* Poll an async planner job until it reaches a terminal status. Calls
   `onTick(job, elapsedMs)` each poll for progress UI. Returns the terminal job
   object, or a synthetic { status:'failed' } only when contact is genuinely
   lost or the safety ceiling is hit.

   A full rebuild (the whole reason this path is async) can legitimately run
   several minutes — and while it pins the CPU a single status poll can blip.
   So we do NOT abandon a healthy job on the first failed poll or a tight
   wall-clock: we tolerate a run of consecutive poll failures, and the ceiling
   is generous (30 min) purely as a runaway backstop. The server-side job is
   the source of truth; we follow it to its terminal state. */
/* Abandoning a poll does NOT stop the job — it keeps running and keeps
   PERSISTING to the scenario. So whenever we give up (timeout or lost contact)
   ask the server to cancel, otherwise the registrar sees a failure while the
   board silently changes underneath them minutes later. Best-effort. */
async function cancelPlannerJob(jobId) {
  try {
    await api(`/planner-jobs/${jobId}/cancel/`, { method: 'POST', _quiet: true });
  } catch { /* best-effort */ }
}

async function pollPlannerJob(jobId, onTick, { intervalMs = 2000, maxMs = 1800000, maxConsecutiveErrors = 8 } = {}) {
  const start = Date.now();
  let consecutiveErrors = 0;
  while (Date.now() - start < maxMs) {
    const job = await api(`/planner-jobs/${jobId}/`, { _quiet: true });
    if (!job) {
      // Transient poll failure (server busy under a CPU-heavy solve, brief
      // blip). The job itself may be perfectly healthy — tolerate a run of
      // these before giving up.
      if (++consecutiveErrors >= maxConsecutiveErrors) {
        await cancelPlannerJob(jobId);
        return { status: 'failed', error_message: IS_AR ? 'انقطع الاتصال بعملية الجدولة' : 'lost contact with the planner job' };
      }
    } else {
      consecutiveErrors = 0;
      onTick && onTick(job, Date.now() - start);
      if (job.status === 'succeeded' || job.status === 'failed' || job.status === 'cancelled') {
        return job;
      }
    }
    // Sleep AFTER checking, so an already-finished job returns without paying a
    // full interval of latency.
    await sleep(intervalMs);
  }
  await cancelPlannerJob(jobId);
  return { status: 'failed', error_message: IS_AR ? 'انتهت مدة الانتظار قبل انتهاء التحسين' : 'optimisation timed out while polling' };
}

/* Timetable outcome helpers — pure renderers, also used by the split workspace. */
function runSeedText(result) {
  const seed = result?.seed;
  return Number.isInteger(seed) && seed >= 0 && seed <= 2147483647
    ? `${IS_AR ? 'بذرة التشغيل' : 'Run seed'}: ${seed}` : '';
}

function renderRunSeed(result) {
  const label = runSeedText(result);
  return label ? `<div class="tw-run-seed" style="margin-bottom:12px"><b>${label}</b><div style="font-size:var(--text-xs);color:var(--t3)">${IS_AR ? 'احتفظ بهذه البذرة لإعادة استخدام نقطة بدء البحث. قد تختلف النتائج بسبب حدود الوقت.' : 'Keep this seed to reuse the search starting point. Time limits may still change the outcome.'}</div></div>` : '';
}

function instructorScheduleOf(result) {
  return result.instructor_schedule_metric || result.instructor_schedule || {};
}

function instructorScheduleImproved(result) {
  const { before, after } = instructorScheduleOf(result);
  return !result.safety_blocked && before && after && (
    (Number.isFinite(before.working_days) && Number.isFinite(after.working_days)
      && after.working_days < before.working_days)
    || (Number.isFinite(before.idle_minutes) && Number.isFinite(after.idle_minutes)
      && after.idle_minutes < before.idle_minutes)
  );
}

function secondaryRecoveryImproved(result) {
  const recovery = result.secondary_recovery;
  return !result.safety_blocked && recovery?.applied && (
    recovery.soft_unresolved_after < recovery.soft_unresolved_before
    || recovery.room_shortages_after < recovery.room_shortages_before
  );
}

function renderSecondaryRecoveryOutcome(result) {
  if (!secondaryRecoveryImproved(result)) return '';
  const recovery = result.secondary_recovery;
  const number = value => Number.isFinite(value) ? value.toLocaleString('en-US') : '—';
  return `<div style="padding:10px 12px;margin-bottom:12px;border:1px solid var(--line);border-radius:8px">
    <b>${IS_AR ? 'تحسين المقاعد والقاعات' : 'Seat and room recovery'}</b>
    <div>${IS_AR ? 'مقاعد المقررات المرنة غير المعينة' : 'Soft-course unresolved seats'}: ${number(recovery.soft_unresolved_before)} → ${number(recovery.soft_unresolved_after)}</div>
    <div>${IS_AR ? 'الاجتماعات دون قاعة مناسبة' : 'Meetings without a suitable room'}: ${number(recovery.room_shortages_before)} → ${number(recovery.room_shortages_after)}</div>
    <div style="font-size:var(--text-xs);color:var(--t3)">${IS_AR ? 'يشمل نقص القاعات القاعات الأصغر من السعة المطلوبة. تمت حماية أيام وفراغات كل مدرس.' : 'Room shortages include undersized rooms. Each instructor’s days and gaps were protected.'}</div>
  </div>`;
}

/* One teacher per section: who teaches what, beside the days and idle — a
 * section left without a teacher must never make those numbers look better
 * unseen. Present only with the rule on. */
function teacherCoverageOf(result) {
  return instructorScheduleOf(result).coverage?.after || result.section_teachers?.coverage || null;
}

function teacherCoverageText(coverage) {
  const number = value => Number.isFinite(value) ? value.toLocaleString('en-US') : '—';
  const assigned = number(coverage.assigned);
  const needing = number((coverage.assigned || 0) + (coverage.tbd || 0));
  return IS_AR
    ? `شعب لها مدرس: ${assigned} / ${needing} · لم يُحدَّد بعد: ${number(coverage.tbd)} (D10: ${number(coverage.tbd_d10_floor)})`
    : `Sections with a teacher: ${assigned} / ${needing} · to be decided: ${number(coverage.tbd)} (D10: ${number(coverage.tbd_d10_floor)})`;
}

function renderInstructorOutcome(result) {
  const metric = instructorScheduleOf(result);
  const after = metric.after || result.quality_score?.instructor_schedule;
  const before = metric.before || result.baseline_instructor_schedule;
  const priority = result.optimisation_policy === 'instructor_first';
  const coverage = teacherCoverageOf(result);
  if (!after && !priority && !coverage) return '';
  const number = value => Number.isFinite(value) ? value.toLocaleString('en-US') : '—';
  const row = (label, key) => `<div>${label}: <b>${before ? `${number(before[key])} → ` : ''}${number(after?.[key])}</b></div>`;
  return `<div style="padding:10px 12px;margin-bottom:12px;border:1px solid var(--line);border-radius:8px">
    <div style="font-weight:700;color:var(--text-brand)">${IS_AR ? 'جدول المدرسين' : 'Instructor schedule'}</div>
    ${row(IS_AR ? 'مجموع أيام العمل' : 'Total working days', 'working_days')}
    ${row(IS_AR ? 'دقائق الانتظار' : 'Idle minutes', 'idle_minutes')}
    ${coverage ? `<div>${esc(teacherCoverageText(coverage))}</div>` : ''}
    ${priority ? `<div style="font-size:var(--text-xs);color:var(--t3);margin-top:5px">${IS_AR ? 'الأولوية لتقليل أيام المدرسين ثم الانتظار، مع حماية التسجيل والقيود الأساسية. قد تتغير فراغات الطلاب.' : 'Priority: fewer instructor days, then less idle time, with hard enrolment and operational constraints protected. Student gaps may change.'}</div>` : ''}
  </div>`;
}

function schedulerSeatingText(result) {
  const seating = result.student_seating;
  if (!seating || !seating.solution_found) {
    return IS_AR ? 'تعيين الطلاب الفعلي لم يُؤكد؛ المقاعد الناقصة والتعارضات غير معروفة.'
      : 'Actual student seating not confirmed; missing seats and clashes are unknown.';
  }
  const number = value => Number.isFinite(value) ? value.toLocaleString('en-US') : (IS_AR ? 'غير معروف' : 'unknown');
  const proof = seating.proven_optimal
    ? (IS_AR ? 'الحل الأمثل مثبت' : 'optimum proven')
    : (IS_AR ? 'حل ممكن؛ المثالية غير مثبتة' : 'feasible solution; optimality not proven');
  return (IS_AR ? 'تعيين الطلاب الفعلي: ' : 'Actual student seating: ')
    + `${proof}; ${IS_AR ? 'الطلاب المعينون بالكامل' : 'fully seated students'} ${number(seating.students_fully_seated)}/${number(seating.students)}; `
    + `${IS_AR ? 'المقاعد الناقصة' : 'missing seats'} ${number(seating.unseated_demands)}; `
    + `${IS_AR ? 'التعارضات' : 'clashes'} ${number(seating.total_clashes)}.`;
}

function schedulerOutcomeText(result) {
  const bits = [];
  if (runSeedText(result)) bits.push(runSeedText(result));
  if (result.instructor_days != null) bits.push((IS_AR ? 'مجموع أيام المدرسين: ' : 'Total instructor working days: ') + result.instructor_days);
  if (result.instructor_idle_minutes != null) bits.push((IS_AR ? 'دقائق الانتظار: ' : 'Instructor idle minutes: ') + result.instructor_idle_minutes);
  if (result.unroomed != null) bits.push((IS_AR ? 'بلا قاعة: ' : 'Unroomed: ') + result.unroomed
    + (result.unroomed_floor != null ? (IS_AR ? ' (الحد الأدنى: ' : ' (floor: ') + result.unroomed_floor + ')' : ''));
  if (result.sections_on_the_same_hour_percent != null) bits.push((IS_AR ? 'نفس التوقيت طوال الأسبوع: ' : 'Same hour all week: ') + result.sections_on_the_same_hour_percent + '%');
  bits.push(schedulerSeatingText(result));
  if (result.expected_clashes != null) bits.push((IS_AR ? 'تقدير التعارضات (تقريبي): ' : 'Estimated overlaps (proxy): ') + result.expected_clashes);
  return bits.join(' | ');
}
/* End timetable outcome helpers. */

/* ── Utilities ── */
function esc(s) {
  return String(s == null ? '' : s).replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
}

function normaliseCourseCode(code) {
  return String(code || '').replace(/\u00a0/g, ' ').trim().toUpperCase().replace(/\s+/g, '');
}

function courseKeyOf(item) {
  return String(item?.course_key || item?.course_code || '').trim();
}

function activePlanFilter() {
  return S.planLens.active || 'ALL';
}

// The exact analysis leaves out what the lens hides: what it found counts for that lens only.
function setPlanLens(plan) {
  S.planLens.active = plan;
  forgetExactVerdicts();
}

function sectionLensForPlacement(placement) {
  const sid = placement?.term_section_id == null ? '' : String(placement.term_section_id);
  return S.planLens.sections[sid] || null;
}

function courseLensForItem(item) {
  return S.planLens.courses[courseKeyOf(item)] || null;
}

function itemMatchesPlanLens(item) {
  const filter = activePlanFilter();
  if (filter === 'ALL') return true;
  const sectionLens = sectionLensForPlacement(item);
  if (sectionLens) {
    if (filter === 'SHARED') return !!sectionLens.shared || sectionLens.role === 'shared';
    return (sectionLens.filter_plans || []).includes(filter);
  }
  const courseLens = courseLensForItem(item);
  if (!courseLens) return true;
  if (filter === 'SHARED') return !!courseLens.shared_overflow;
  const plans = courseLens.plans || {};
  const allocation = courseLens.allocation || {};
  return Number(plans[filter] || 0) > 0 || Number(allocation[filter] || 0) > 0;
}

function activeSplitSearch() {
  return (S.search || '').trim().toUpperCase();
}

function splitPlacementSearchText(placement) {
  const lens = sectionLensForPlacement(placement);
  const lensBits = lens
    ? [lens.owner, lens.owner_label, lens.role, ...(lens.filter_plans || [])].filter(Boolean).join(' ')
    : '';
  const meetingBits = (placement?.meetings || [])
    .map(m => [m.instructor, m.room, m.day, m.start_time, m.end_time].filter(Boolean).join(' '))
    .join(' ');
  return [
    placement?.course_code,
    placement?.course_key,
    placement?.course_name,
    placement?.section,
    placement?.department,
    placement?.day,
    placement?.start_time,
    placement?.end_time,
    placement?.regular_slot?.start,
    placement?.regular_slot?.end,
    placement?.room,
    placement?.instructor,
    meetingBits,
    lensBits,
  ].filter(Boolean).join(' ').toUpperCase();
}

function itemMatchesSplitSearch(item) {
  const q = activeSplitSearch();
  return !q || splitPlacementSearchText(item).includes(q);
}

function budgetMatchesSplitSearch(item, search) {
  if (!search) return true;
  const courseLens = courseLensForItem(item);
  const lensBits = courseLens
    ? Object.entries(courseLens.plans || {})
        .filter(([, count]) => Number(count) > 0)
        .map(([plan, count]) => `${plan} ${count}`)
        .join(' ')
    : '';
  return [
    item?.course_code,
    item?.course_key,
    item?.course_name,
    item?.department,
    item?.programme_term,
    lensBits,
  ].filter(v => v != null).join(' ').toUpperCase().includes(search);
}

function refreshSplitSearch() {
  const q = activeSplitSearch();
  let total = 0;
  let matched = 0;
  S.panes.slice(0, paneCount()).forEach(p => {
    const placements = p.boardData?.placements || [];
    total += placements.length;
    matched += placements.filter(itemMatchesSplitSearch).length;
  });
  const input = $('twsSearch');
  if (input) {
    input.title = q ? (IS_AR ? `نتائج البحث في الجدول: ${matched}/${total}` : `${matched}/${total} timetable matches`) : (IS_AR ? 'بحث في الجدول' : 'Search timetable');
  }
  const status = $('twsStatusHover');
  if (status) {
    status.textContent = q
      ? `${T.search} ${matched}/${total}: ${S.search}`
      : (IS_AR ? 'أُلغي البحث' : 'Search cleared');
  }
}

function planLensLabelForPlacement(placement) {
  const lens = sectionLensForPlacement(placement);
  if (!lens) return '';
  if (lens.shared) return LANE_WORDS.shared;
  if (lens.owner && lens.owner !== 'UNALLOCATED') return planLensName(lens.owner);
  return '';
}

function planLensActualEntries(placement) {
  const lens = sectionLensForPlacement(placement);
  if (!lens) return [];
  const counts = lens.actual_plans || {};
  return Object.entries(counts)
    .filter(([, count]) => Number(count) > 0)
    .sort((a, b) => Number(b[1]) - Number(a[1]) || String(a[0]).localeCompare(String(b[0])));
}

function planLensPlanLabels(placement) {
  const labels = planLensActualEntries(placement).map(([plan]) => planLensName(plan));
  if (labels.length) return labels;
  const label = planLensLabelForPlacement(placement);
  return label ? [label] : [];
}

function planLensCountsText(placement) {
  return planLensActualEntries(placement)
    .map(([plan, count]) => repairCode(`${planLensName(plan)} ${count}`))
    .join(' · ');
}

function planLensDetailsFieldsHtml(placement, fieldClass = 'tws-sel-field') {
  const lens = sectionLensForPlacement(placement);
  if (!lens) return '';
  const labels = planLensPlanLabels(placement);
  const plans = labels.length ? labels.map(SPLIT_MOVE_WORDS.evidence).join(' · ') : '—';
  const counts = planLensCountsText(placement) || '—';
  const total = Number(lens.actual_total || 0);
  const countText = total > 0 && counts !== '—' ? `${counts} · ${IS_AR ? 'المجموع' : 'total'} ${total}` : counts;
  return `
    <div class="${fieldClass}"><span class="label">${IS_AR ? 'الخطط' : 'Plans'}</span><span class="value">${safeHtml`${saidHtml(plans)}`}</span></div>
    <div class="${fieldClass}"><span class="label">${IS_AR ? 'الطلاب حسب الخطة' : 'Plan counts'}</span><span class="value${IS_AR ? '' : ' mono'}">${safeHtml`${saidHtml(countText)}`}</span></div>
  `;
}

function planLensBadgesHtml(placement) {
  const lens = sectionLensForPlacement(placement);
  if (!lens) return '';
  const labels = planLensPlanLabels(placement);
  // The small badge has no room for the words "no programme": it names programmes only (a class with
  // none has no badge), and its title and the panels say the rest.
  const label = labels.filter(name => !IS_AR || name !== planLensName('UNKNOWN')).slice(0, 3).join(' ');
  if (!label) return '';
  const cls = lens.shared ? ' shared' : '';
  const roles = { core: 'أساسية', shared: LANE_WORDS.shared, overflow: 'للعدد الزائد', extra: 'زائدة' };
  const role = (IS_AR && roles[lens.role]) || lens.role;
  const title = `${labels.join(PAGE_WORDS.comma)}${role ? ` | ${role}` : ''}`;
  return safeHtml`<span class="plan-badges${cls}" title="${title}"><span>${label}</span></span>`;
}

const planLensName = plan => (plan === 'ALL' ? (IS_AR ? 'الكل' : 'All') : plan === 'SHARED' ? LANE_WORDS.shared : IS_AR && plan === 'UNKNOWN' ? 'بلا برنامج' : plan);
function renderPlanLensControls() {
  const wrap = $('twsPlanLens');
  if (!wrap) return;
  const plans = S.planLens.plans || [];
  const active = activePlanFilter();
  const buttons = ['ALL']
    .concat(plans)
    .concat(['SHARED'])
    .map(plan => {
      const label = planLensName(plan);
      return `<button type="button" class="tws-plan-chip${active === plan ? ' on' : ''}" data-plan="${esc(plan)}">${esc(label)}</button>`;
    })
    .join('');
  wrap.innerHTML = buttons;
  wrap.querySelectorAll('[data-plan]').forEach(btn => {
    btn.addEventListener('click', () => {
      setPlanLens(btn.dataset.plan || 'ALL');
      renderPlanLensControls();
      for (let i = 0; i < paneCount(); i++) renderPane(i);
      if (SB.open) renderSidebar();
      $('twsStatusHover').textContent = `${IS_AR ? 'عدسة الخطط:' : 'Plan lens'} ${planLensName(activePlanFilter())}`;
    });
  });
}

/* The lens runs a full seating evaluation on the server, so it is a heavy
   preview: it goes through the preview lane (a newer request cancels the
   older one, a burst is debounced, a busy answer is retried after
   Retry-After). A token keeps a superseded, failed or empty answer from
   clearing a lens that is already loaded. */
const PLAN_LENS_LOAD = { token: 0 };

function resetPlanLens() {
  PLAN_LENS_LOAD.token++;
  S.planLens = { plans: [], courses: {}, sections: {}, active: 'ALL', loaded: false, loading: false };
  // The lanes and the student groups describe the same data: read anew.
  S.lanes = null;
  S.studentGroups = noSplitGroups();
  renderPlanLensControls();
}

async function loadPlanLens({ rerender = false, resort = false } = {}) {
  if (!S.scenarioId) {
    resetPlanLens();
    return;
  }
  const scenarioId = S.scenarioId;
  const token = ++PLAN_LENS_LOAD.token;
  S.planLens.loading = true;
  planLensChanged();
  // The lens brings the boards' lanes from its seating (a board without student
  // groups shows them too: splitGrouping).
  const lanes = S.groupBy !== 'section';
  const data = await api(`/ops/tw/scenarios/${scenarioId}/plan-lens/${lanes ? '?lanes=1' : ''}`, { _preview: 'plan-lens' });
  if (token !== PLAN_LENS_LOAD.token || S.scenarioId !== scenarioId) return;
  S.planLens.loading = false;
  if (!data || !data.plan_lens) {
    renderPlanLensControls();
    planLensChanged();
    return;
  }
  const active = S.planLens.active || 'ALL';
  S.planLens = Object.assign({ plans: [], courses: {}, sections: {}, active, loaded: true, loading: false }, data.plan_lens);
  if (S.planLens.active !== 'ALL' && !S.planLens.plans.includes(S.planLens.active) && S.planLens.active !== 'SHARED') {
    setPlanLens('ALL');
  }
  const lanesMoved = lanes ? takeSplitLanes(data.board_lanes, resort) : false;
  renderPlanLensControls();
  if (rerender || lanesMoved) {
    drawSplitPanes();
    if (SB.open) renderSidebar();
  }
  planLensChanged();
}

/* ── Programme lanes (owner 2026-12-01; display only) ──
   As on the main workspace (page-timetable-workspace.js takeLanes): the
   server decides each section's lane (timetable_board_lanes.py) and the
   panes are sorted by a snapshot of its answer, taken when a scenario opens
   or on Re-sort; a later answer (the lens is read again after every write)
   only adds a board or a section the snapshot lacks, moves a section whose
   mark changed, and refreshes who sits where. Nothing here writes. */
const SPLIT_SHARED = 'SHARED';
const SPLIT_UNSORTED = 'UNSORTED';
const LANE_WORDS = IS_AR
  ? {
    shared: 'مشتركة', unsorted: 'لم تُفرز بعد', moreLanes: 'مسارات أخرى', cantRegister: n => `تعذّر التسجيل: ${n}`,
    group: n => `G${n}`,
    allGroups: 'كل المجموعات',
    groupLabel: (n, clashes) => (clashes ? `G${n} · ${pluralAr(clashes, { one: 'تعارض واحد', two: 'تعارضان', few: '{n} تعارضات', many: '{n} تعارضاً', other: '{n} تعارض' })}` : `G${n}`),
    groupsOf: lane => `مجموعات ${lane}`,
  }
  : {
    shared: 'Shared', unsorted: 'Not sorted yet', moreLanes: 'more lanes', cantRegister: n => `Can't register: ${n}`,
    group: n => `G${n}`,
    allGroups: 'All groups',
    groupLabel: (n, clashes) => (clashes ? `G${n} · ${clashes} ${clashes === 1 ? 'clash' : 'clashes'}` : `G${n}`),
    groupsOf: lane => `${lane} groups`,
  };
function splitProgrammeKey(code) {
  const match = /^([A-Z]+?)(\d*)$/.exec(String(code));
  return match ? [match[1], Number(match[2] || 1), code] : [String(code), 0, String(code)];
}
function splitCompareProgrammes(a, b) {
  const [x, y] = [splitProgrammeKey(a), splitProgrammeKey(b)];
  return x[0].localeCompare(y[0]) || x[1] - y[1] || x[2].localeCompare(y[2]);
}
/* The answer's lanes; whether the panes must be drawn again. */
function takeSplitLanes(answer, resort = false) {
  if (!answer || typeof answer !== 'object') return false;
  if (!S.lanes || resort) {
    S.lanes = { boards: JSON.parse(JSON.stringify(answer)), latest: answer };
    return true;
  }
  let changed = false;
  S.lanes.latest = answer;
  Object.entries(answer).forEach(([boardId, board]) => {
    const held = S.lanes.boards[boardId];
    if (!held) { S.lanes.boards[boardId] = JSON.parse(JSON.stringify(board)); changed = true; return; }
    (board.programmes || []).forEach(code => {
      if (!held.programmes.includes(code)) { held.programmes.push(code); changed = true; }
    });
    held.programmes.sort(splitCompareProgrammes);
    Object.entries(board.sections || {}).forEach(([tsId, row]) => {
      const old = held.sections[tsId];
      if (!old || (old.mark || '') !== (row.mark || '') || (old.placed || '') !== (row.placed || '')) {
        held.sections[tsId] = { ...row };
        changed = true;
      } else {
        if (JSON.stringify(old.mix) !== JSON.stringify(row.mix)) {
          old.mix = { ...row.mix };
          old.total = row.total;
        }
        // A group number put elsewhere: the sub-tabs follow it (no card changes lane).
        if ((old.group || null) !== (row.group || null)) { old.group = row.group || null; changed = true; }
      }
    });
  });
  return changed;
}
function splitLaneProgrammes() {
  const codes = new Set(S.studentGroups.held?.programmes || []);
  Object.values(S.lanes?.boards || {}).forEach(board => (board.programmes || []).forEach(code => codes.add(code)));
  return [...codes].sort(splitCompareProgrammes);
}
function splitLaneTone(lane) {
  if (lane === SPLIT_SHARED) return 'shared';
  if (lane === SPLIT_UNSORTED) return 'unsorted';
  const index = splitLaneProgrammes().indexOf(lane);
  return index < 0 ? 'other' : String((index % 8) + 1);
}
function splitLaneName(lane) {
  if (lane === SPLIT_SHARED) return LANE_WORDS.shared;
  if (lane === SPLIT_UNSORTED) return LANE_WORDS.unsorted;
  return lane;
}
/* Lane health: how many of a programme lane's students could not be
   registered in a course of the board (counts only; the latest answer first,
   a warning follows the newest read). 0 for none. */
function splitLaneHealth(boardId, lane) {
  if (splitGrouping(boardId) !== 'programme' || boardId == null || lane === SPLIT_SHARED || lane === SPLIT_UNSORTED) return 0;
  const id = String(boardId);
  const health = S.lanes?.latest?.[id]?.health || S.lanes?.boards?.[id]?.health;
  return Number(health?.[lane]?.students) || 0;
}
/* A section's seat limit as the split page shows it: the effective max
   students seating applies (its own cap, else the course's), also for a
   section another scenario shares; a registrar's section keeps the
   registrar's capacity, as Selection does. */
function splitSeatLimit(pl) {
  if (!pl) return null;
  const registrar = pl.max_students_lock === undefined ? pl.max_students_editable === false : pl.max_students_lock === 'registrar';
  return registrar ? pl.available_capacity : (pl.max_students ?? pl.available_capacity);
}
/* A board's lanes, when the panes group by programme and they are sorted. */
function splitBoardLanes(boardId) {
  if (splitGrouping(boardId) !== 'programme' || !S.lanes || boardId == null) return null;
  return S.lanes.boards[String(boardId)] || null;
}
/* A pane opening a board (a scenario loaded or cleared, another board, a
   preset) starts on its first group: the lane or section number it showed
   on the board before is not carried over. */
function resetPaneGroup(pane) {
  pane.group = 0;
  pane.groupKey = null;
  pane.laneGroup = null;
  pane.laneGroupOf = null;
}
/* The packing of one lane's sections into groups (the main workspace's
   packLane, with this page's lane rows): a section's pin is its row's group.
   `placements` are the lane's placements on the board. */
function splitPackLane(placements, boardId) {
  const key = String(boardId);
  const rowOf = p => {
    const id = String(p.term_section_id);
    return S.lanes?.boards?.[key]?.sections?.[id] || S.lanes?.latest?.[key]?.sections?.[id] || null;
  };
  const courses = new Map();
  placements.forEach(p => {
    const courseKey = p.course_key || p.course_code;
    if (!courses.has(courseKey)) courses.set(courseKey, { course: courseKey, code: String(p.course_code || ''), sections: new Map() });
    const sections = courses.get(courseKey).sections;
    if (!sections.has(p.term_section_id)) {
      sections.set(p.term_section_id, { id: p.term_section_id, label: String(p.section || ''), meetings: [], pin: rowOf(p)?.group || null });
    }
    sections.get(p.term_section_id).meetings.push({ day: p.day, start: p.start_time, end: p.end_time });
  });
  const order = (a, b) => (a < b ? -1 : a > b ? 1 : 0);
  const list = [...courses.values()]
    .sort((a, b) => order(a.code, b.code) || order(a.course, b.course))
    .map(course => ({ course: course.course, sections: [...course.sections.values()].sort((a, b) => order(a.label, b.label) || a.id - b.id) }));
  const api = window.TimetableLaneGroups;
  const groups = api ? api.pack(list) : [];
  const clashes = api ? api.clashes(list, groups) : [];
  const of = new Map();
  groups.forEach((ids, index) => ids.forEach(id => {
    if (!of.has(id)) of.set(id, []);
    of.get(id).push(index + 1);
  }));
  const pinned = list.flatMap(course => course.sections.filter(section => section.pin).map(section => section.id));
  return { groups, clashes, of, pinned };
}
/* The view chosen, one choice with the main workspace; the panes drawn again.
   Choosing the groups again asks again for ones that could not be read. */
function setSplitGroupBy(value) {
  S.groupBy = ['groups', 'section'].includes(value) ? value : 'programme';
  try { localStorage.setItem('tw.boardGrouping', S.groupBy); } catch (_) { /* this browser keeps nothing */ }
  syncSplitGroupBy();
  if (S.groupBy !== 'section' && !S.lanes && S.scenarioId) loadPlanLens({ rerender: true });
  if (S.groupBy === 'groups') {
    // Nobody is working on the groups drawn before: the newest ones.
    const groups = S.studentGroups;
    if (groups.failed) groups.version = -1;
    groups.held = groups.latest;
    groups.renew = groups.version !== groups.data;
    readSplitGroups();
  }
  for (let i = 0; i < paneCount(); i++) renderPane(i);
}
function syncSplitGroupBy() {
  document.querySelectorAll('#twsGroupByToggle [data-group-by]').forEach(button => {
    const on = button.dataset.groupBy === S.groupBy;
    button.classList.toggle('on', on);
    button.setAttribute('aria-pressed', on ? 'true' : 'false');
  });
}

/* ── Student groups (owner, 2026-12-22; display only; docs/STUDENT-GROUPS.md) ──
   As on the main workspace (page-timetable-workspace.js, readStudentGroups): a
   group of regular students is one whole week, and a pane shows one at a time.
   The server chooses the groups: what the students need, never who is seated.
   Nothing here writes. `held` is the answer the panes are drawn by and keeps its
   groups while the user moves classes; `latest` is the newest one: how many
   groups would change, and what other boards hold now. `data` counts the edits
   since the scenario opened, `version` the last one that was asked about.
   The words both pages say are one text (timetable-split-groups.test.cjs). */
const SPLIT_GROUP_WORDS = IS_AR ? {
  title: 'مجموعات الطلاب',
  term: (program, term) => `${ltrIsolate(program)} · المستوى ${term}`,
  regular: n => pluralAr(n, { one: 'طالب منتظم واحد', two: 'طالبان منتظمان', few: '{n} طلاب منتظمين', many: '{n} طالباً منتظماً', other: '{n} طالب منتظم' }),
  made: (groups, regular) => `${pluralAr(groups, { one: 'مجموعة واحدة', two: 'مجموعتان', few: '{n} مجموعات', many: '{n} مجموعة', other: '{n} مجموعة' })} · ${regular}`,
  countedOn: (course, limit) => `محسوبة على ${ltrIsolate(course)}: ${limit} في الشعبة`,
  countedOnElectives: 'محسوبة على مقرراتها الاختيارية معاً',
  countedWith: list => `، مع ${list.join('، ')}`,
  clash: pairs => safeHtml`لقاءان في الوقت نفسه: ${pairs}`,
  clashPair: (a, b, when) => safeHtml`${a} و${b}، ${when}`,
  clashNext: '؛ ',
  sameTime: 'يتعارض مع لقاء آخر في هذه المجموعة',
  clashes: n => pluralAr(n, { one: 'تعارض واحد', two: 'تعارضان', few: '{n} تعارضات', many: '{n} تعارضاً', other: '{n} تعارض' }),
  comma: '، ',
  other: 'شعب أخرى',
  otherNote: 'ليست في أي من مجموعات هذه اللوحة',
  inNone: 'ليست في أي مجموعة',
  onBoard: board => `على ${board}`,
  labTimes: 'أوقات المعامل',
  choosing: 'جارٍ اختيار المجموعات…',
  failed: 'تعذّر اختيار مجموعات الطلاب.',
  notAgain: 'تعذّر اختيار المجموعات من جديد؛ تبقى المجموعات السابقة.',
  unknown: 'لا أعداد طلاب محفوظة لهذا الجدول، فلا مجموعات طلاب له.',
  none: 'لا مجموعات لطلاب منتظمين في هذه اللوحة.',
  byLanes: 'تُعرض مسارات البرامج بدلاً منها.',
  wouldChange: n => pluralAr(n, { one: 'مجموعة واحدة ستتغيّر', two: 'مجموعتان ستتغيّران', few: '{n} مجموعات ستتغيّر', many: '{n} مجموعة ستتغيّر', other: '{n} مجموعة ستتغيّر' }),
  refresh: 'تحديث المجموعات',
} : {
  title: 'Student groups',
  term: (program, term) => `${program} · Term ${term}`,
  regular: n => `${n} regular ${n === 1 ? 'student' : 'students'}`,
  made: (groups, regular) => `${groups} ${groups === 1 ? 'group' : 'groups'} for ${regular}`,
  countedOn: (course, limit) => `Counted on ${course}: ${limit} students a section`,
  countedOnElectives: 'Counted on its electives together',
  countedWith: list => `, together with ${list.join(', ')}`,
  clash: pairs => safeHtml`Two classes at the same time: ${pairs}`,
  clashPair: (a, b, when) => safeHtml`${a} and ${b}, ${when}`,
  clashNext: '; ',
  sameTime: 'At the same time as another class of this group',
  clashes: n => `${n} ${n === 1 ? 'clash' : 'clashes'}`,
  comma: ', ',
  other: 'Other sections',
  otherNote: 'In none of this board’s groups',
  inNone: 'In no group',
  onBoard: board => `on ${board}`,
  labTimes: 'Lab times',
  choosing: 'Choosing the student groups…',
  failed: 'The student groups could not be chosen.',
  notAgain: 'The groups could not be chosen again; the last ones stay.',
  unknown: 'This timetable holds no student numbers, so it has no student groups.',
  none: 'No groups of regular students on this board.',
  byLanes: 'Showing the programme lanes instead.',
  wouldChange: n => `${n} ${n === 1 ? 'group' : 'groups'} would change`,
  refresh: 'Refresh groups',
};
/* This page's own. */
const SPLIT_WEEK_WORDS = IS_AR ? {
  notPlaced: list => `غير موضوعة بعد: ${list}`,
  notDrawn: list => `لا خانة لها في هذه الجداول: ${list}`,
  changeThere: board => `هذا اللقاء على ${SPLIT_MOVE_WORDS.evidence(board)}؛ عدّله في تلك اللوحة.`,
  eveningOnly: 'الأوقات المسائية في هذا الصف للمقررات عن بُعد فقط. أفلت اللقاء في صف آخر.',
} : {
  notPlaced: list => `Not placed yet: ${list}`,
  notDrawn: list => `No cell in these tables: ${list}`,
  changeThere: board => `This class is on ${board}; change it on that board.`,
  eveningOnly: 'The evening times in this row are for online classes only. Drop the class on another row.',
};

/* A board the system named ("Term 4", timetable_generate.py) in the page's
   language, as the graph page has it; a name a person typed stays as they typed it. */
function boardName(label) {
  return IS_AR ? String(label ?? '').replace(/^Term (\d+)$/, 'المستوى $1') : label;
}
/* An answer for a window both workspace pages share, which shows the boards'
   names as it gets them. */
function withBoardNames(answer) {
  return IS_AR && answer ? JSON.parse(JSON.stringify(answer), (key, value) => (key === 'board_label' ? boardName(value) : value)) : answer;
}

/* Selecting a class, trying a time and moving it there: the line at the foot of
   the page, the ribbon over a table and the marks in its cells. What the server
   says of a time is said by serverSaid. */
const SPLIT_MOVE_WORDS = IS_AR ? {
  when: (day, start, end) => `${PAGE_WORDS.day(day)} ${ltrIsolate(`${start}–${end}`)}`,
  beside: (relation, start, end) => `${relation === 'before' ? 'قبلها' : 'بعدها'} ${ltrIsolate(`${start}–${end}`)}`,
  name: text => ltrIsolate(text),
  evidence: text => { const name = boardName(text); return !name || /[\u0600-\u06FF]/.test(name) ? name : ltrIsolate(name); },
  uses: (other, when) => `${ltrIsolate(other)} تشغل ${when}`,
  teaches: (teacher, one, other) => `${ltrIsolate(one)} و${ltrIsolate(other)} للمدرس نفسه (${teacher})`,
  occupied: room => `القاعة ${ltrIsolate(room)} مشغولة`,
  // The line at the foot
  selected: name => `تم تحديد ${ltrIsolate(name)}`,
  dragging: name => `جارٍ سحب ${ltrIsolate(name)}`,
  theClass: 'الشعبة المحددة',
  solving: 'يُحسب الإصلاح الفعلي للطلاب',
  counted: (clean, best) => `الخانات السليمة: ${clean} | الموصى به: ${best}`,
  bestTime: (when, safe) => `${when} (${safe ? 'تم التحقق منه' : 'يحتاج إلى مراجعة'})`,
  none: 'لا يوجد',
  withPair: (section, beside) => ` | المرافقة ${ltrIsolate(section)} ${beside}`,
  exactOn: n => ` | يُحسب الإصلاح الدقيق، الخانات: ${n}`,
  exactFound: (helps, worsens) => ` | الإصلاح الدقيق: خانات تفيد ${helps}، وخانات لا تصلح ${worsens}`,
  pressure: n => ` | مجموع الطلاب المتأثرين في الخانات كلها: ${n}`,
  waitExact: 'انتظر نتائج الإصلاح الدقيق',
  pickExact: 'انقر خانة عليها «يُصلح» لاعتماد الإصلاح الدقيق للطلاب وتطبيقه',
  pick: 'انقر خانة فارغة مضاءة للمعاينة، ثم انقرها مرة أخرى للنقل',
  dropOn: 'أفلت الشعبة على خانة مضاءة',
  noSlots: 'لا توجد في هذه اللوحة خانات فارغة مرشحة',
  slot: (label, when, detail) => `${when} | ${label} | ${detail}`,
  preview: (name, when, detail, bundle) => `معاينة نقل ${name} إلى ${when}: ${detail}.${bundle} انقر الخانة نفسها مرة أخرى للتطبيق.`,
  bundleWith: (name, beside) => ` حزمة مع ${ltrIsolate(name)} ${beside}.`,
  moving: when => `جارٍ النقل إلى ${when}…`,
  // What a time would mean, in a word or two
  bundle: 'حزمة متتالية',
  save: n => `يخفّض المتأثرين بمقدار ${n}`,
  improve: 'تحسين',
  leastBad: 'الأقل ضرراً',
  best: 'الأفضل',
  students: n => `الطلاب المتأثرون: ${n}`,
  conflicts: n => `التعارضات: ${n}`,
  warnings: n => `التحذيرات: ${n}`,
  clean: 'سليم',
  // The server's own word for a time (timetable_workspace.py, outcome_badge).
  badge: text => {
    const words = {
      Best: 'الأفضل', 'Least bad': 'الأقل ضرراً', Clean: 'سليم', Risky: 'فيه مخاطرة', Avoid: 'يُفضَّل تجنّبه', Pending: 'لم يُحسب بعد', 'No change': 'بلا تغيير',
      '# students': 'الطلاب المتأثرون: #', '+# clash': 'تعارضات زائدة: #', '# unblocked': 'طلبات لم تعد عالقة: #', '# helped': 'طلاب لم يعودوا عالقين: #',
      '+# blocked': 'طلبات عالقة زائدة: #', '+# students': 'طلاب عالقون زائدون: #',
    }[text.replace(/\d+/, '#')];
    return words ? words.replace('#', /\d+/.exec(text)?.[0]) : serverSaid(text);
  },
  // And in detail
  exactRunning: 'يُحسب الإصلاح الدقيق للطلاب',
  exactIsRunning: 'يُحسب الإصلاح الدقيق للطلاب',
  exactRunningNow: 'يُحسب الإصلاح الدقيق للطلاب',
  wouldLose: n => `مقررات حالية تُفقد: ${n}`,
  noExact: 'لا حل بالإصلاح الدقيق',
  recovered: n => `طلاب لم يعودوا عالقين: ${n}`,
  remain: n => `طلاب ما زالوا عالقين: ${n}`,
  served: n => `مقررات مطلوبة تحققت: ${n}`,
  exactSame: 'الإصلاح الدقيق: بلا تغيير',
  exactRecovered: n => `الإصلاح الدقيق: طلاب لم يعودوا عالقين ${n}`,
  exactUnresolved: n => `ما زالوا عالقين ${n}`,
  exactLost: n => `مقررات تُفقد ${n}`,
  exactMoved: n => `طلاب يُنقلون ${n}`,
  cascade: n => `مقررات تتأثر بالتتابع ${n}`,
  exactStatus: (status, solver) => `الإصلاح الدقيق: ${serverSaid(status)} (${serverSaid(solver)})`,
  outcome: text => `النتيجة: ${text}`,
  from: (what, before, after) => `${{
    blocked: 'الطلاب العالقون', courses: 'طلبات المقررات غير المحلولة', all_clash: 'مقررات تتعارض كل شعبها', mixed: 'عوائق مختلطة',
    'cross risk': 'الطلاب المتأثرون', critical: 'التعارضات الحرجة', warnings: 'التحذيرات',
  }[what]} من ${before} إلى ${after}`,
  better: (better, worse) => `طلاب يتحسّن وضعهم: ${better}، ويسوء وضعهم: ${worse}`,
  fewer: n => `أقل بمقدار ${n}`,
  more: n => `أكثر بمقدار ${n}`,
  moreCritical: n => `تعارضات حرجة زائدة ${n}`,
  quality: (label, n) => `${label || 'الجودة'} ${n}`,
  affected: n => `الطلاب المتأثرون ${n}`,
  noLocal: 'لا تعارض في هذه اللوحة',
  signals: tags => `إشارات: ${tags.join('، ')}`,
  pairHeld: reasons => `؛ المرافقة محمية (${reasons.join('، ')})`,
  pairAt: (section, beside, status) => `؛ المرافقة ${section ? `${ltrIsolate(section)} ` : ''}${beside} (${status})`,
  pairConflicts: n => `تعارضاتها ${n}`,
  pairWarnings: n => `تحذيراتها ${n}`,
  pairClean: 'سليمة',
  tagRoom: 'القاعة مشغولة',
  tagStudents: n => `الطلاب ${n}`,
  tagInstructor: 'المدرس',
  tagCourse: 'المقرر نفسه',
  tagPair: 'المرافقة محمية',
  tagBundle: 'حزمة متتالية',
  tagIssues: n => `مشكلات ${n}`,
  tagWarnings: n => `تحذيرات ${n}`,
  // The marks in the cells: short
  mark: {
    lost: n => `يُفقد ${n}`, noSolve: 'لا حل', repair: n => `يُصلح ${n}`, unresolved: n => `يبقى ${n}`, move: n => `يُنقل ${n}`, exact: 'دقيق',
    reject: 'مرفوض', solving: 'يُحسب', instructor: 'المدرس', course: 'المقرر', room: 'القاعة', check: 'راجِع', pending: 'معلّق', ready: 'جاهز',
    bundle: ltrIsolate('+1'), pair: 'المرافقة', saved: n => ltrIsolate(`-${n}`), best: 'الأفضل', ok: 'مناسب', students: 'طلاب', block: 'تعارض', risk: 'مخاطرة',
  },
  // The ribbon
  exactSlots: n => `يُحسب الإصلاح الدقيق للطلاب، الخانات المرشحة: ${n}`,
  ribbon: { done: 'تم', help: 'تفيد', ok: 'مناسبة', solving: 'تُحسب', neutral: 'محايدة', risk: 'مخاطرة', rejected: 'مرفوضة', worse: 'أسوأ', block: 'تعارض' },
  // The tab of a group of sections: its courses and its students
  tab: (courses, students) => [
    pluralAr(courses, { one: 'مقرر واحد', two: 'مقرران', few: '{n} مقررات', many: '{n} مقرراً', other: '{n} مقرر' }),
    students ? pluralAr(students, { one: 'طالب واحد', two: 'طالبان', few: '{n} طلاب', many: '{n} طالباً', other: '{n} طالب' }) : '',
  ].filter(Boolean).join(' · '),
} : {
  when: (day, start, end) => `${day} ${start}-${end}`,
  beside: (relation, start, end) => `${relation} ${start}-${end}`,
  name: text => text,
  evidence: text => text,
  uses: (other, when) => `${other} already uses ${when}`,
  teaches: (teacher, one, other) => `${teacher} teaches ${one} and ${other}`,
  occupied: room => `${room} is already occupied`,
  selected: name => `Selected ${name}`,
  dragging: name => `Dragging ${name}`,
  theClass: 'Selection',
  solving: 'solving actual student repair',
  counted: (clean, best) => `${clean} clean | recommended ${best}`,
  bestTime: (when, safe) => `${safe ? 'validated ' : 'manual review '}${when}`,
  none: 'none',
  withPair: (section, beside) => ` | pair ${section} ${beside}`,
  exactOn: n => ` | exact repair running for ${n} slots`,
  exactFound: (helps, worsens) => ` | exact repair ${helps} recover / ${worsens} blocked`,
  pressure: n => ` | student-aware ${n} total pressure`,
  waitExact: 'wait for exact repair results',
  pickExact: 'Click a Repair/Help slot to approve and apply the exact student repair',
  pick: 'Click a highlighted empty slot to preview; click again to move',
  dropOn: 'drop on a highlighted slot',
  noSlots: 'No empty candidate slots visible in this pane',
  slot: (label, when, detail) => `${label} ${when}: ${detail}`,
  preview: (name, when, detail, bundle) => `Preview move ${name} -> ${when}: ${detail}.${bundle} Click same slot again to apply.`,
  bundleWith: (name, beside) => ` Bundle ${name} ${beside}.`,
  moving: when => `Moving to ${when}...`,
  bundle: 'Bundle',
  save: n => `Save ${n}`,
  improve: 'Improve',
  leastBad: 'Least bad',
  best: 'Best',
  students: n => `${n} students`,
  conflicts: n => `${n} conflict`,
  warnings: n => `${n} warning`,
  clean: 'Clean',
  badge: text => text,
  exactRunning: 'Exact student repair running',
  exactIsRunning: 'Exact student repair is running',
  exactRunningNow: 'exact student repair running',
  wouldLose: n => `Would lose ${n} existing course${n === 1 ? '' : 's'}`,
  noExact: 'No exact repair solution',
  recovered: n => `${n} blocked student${n === 1 ? '' : 's'} recovered`,
  remain: n => `${n} blocked student${n === 1 ? '' : 's'} remain`,
  served: n => `${n} requested course${n === 1 ? '' : 's'} served`,
  exactSame: 'Exact repair: no change',
  exactRecovered: n => `exact repair recovered ${n}`,
  exactUnresolved: n => `unresolved ${n}`,
  exactLost: n => `lost ${n}`,
  exactMoved: n => `moved ${n}`,
  cascade: n => `cascade ${n} courses`,
  exactStatus: (status, solver) => `exact repair ${status} (${solver})`,
  outcome: text => `outcome ${text}`,
  from: (what, before, after) => `${what} ${before}->${after}`,
  better: (better, worse) => `students ${better} better/${worse} worse`,
  fewer: n => `save ${n}`,
  more: n => `${n} more`,
  moreCritical: n => `+${n} critical`,
  quality: (label, n) => `${label || 'Quality'} ${n}`,
  affected: n => `${n} affected students`,
  noLocal: 'No local clash',
  signals: tags => `signals: ${tags.join(', ')}`,
  pairHeld: reasons => `; pair blocked (${reasons.join(', ')})`,
  pairAt: (section, beside, status) => `; ${section || 'pair'} ${beside} (${status})`,
  pairConflicts: n => `${n} pair conflicts`,
  pairWarnings: n => `${n} pair warnings`,
  pairClean: 'pair clean',
  tagRoom: 'Room busy',
  tagStudents: n => `Students ${n}`,
  tagInstructor: 'Instructor',
  tagCourse: 'Same course',
  tagPair: 'Pair blocked',
  tagBundle: 'Bundle',
  tagIssues: n => `${n} issue`,
  tagWarnings: n => `${n} warn`,
  mark: {
    lost: n => `Lost ${n}`, noSolve: 'No solve', repair: n => `Repair ${n}`, unresolved: n => `Unres ${n}`, move: n => `Move ${n}`, exact: 'Exact',
    reject: 'Reject', solving: 'Solving', instructor: 'Inst', course: 'Course', room: 'Room', check: 'Check', pending: 'Pending', ready: 'Ready',
    bundle: '+1', pair: 'Pair', saved: n => `-${n}`, best: 'Best', ok: 'OK', students: 'Stu', block: 'Block', risk: 'Risk',
  },
  exactSlots: n => `Exact student repair running for ${n} candidate slot${n === 1 ? '' : 's'}`,
  ribbon: { done: 'Done', help: 'Help', ok: 'OK', solving: 'Solving', neutral: 'Neutral', risk: 'Risk', rejected: 'Rejected', worse: 'Worse', block: 'Block' },
  tab: (courses, students) => `${courses}c${students ? ` · ${students} st` : ''}`,
};

function noSplitGroups() {
  return { held: null, latest: null, failed: false, renew: false, data: 0, version: -1 };
}
/* The groups a board's pane is drawn by, or null: another view, no answer yet,
   or a board without any. */
function splitStudentGroups(boardId) {
  const { held, latest } = S.studentGroups;
  const levels = S.groupBy === 'groups' ? held?.boards?.[String(boardId)]?.levels : null;
  return levels?.length ? { levels, elsewhere: latest?.boards?.[String(boardId)]?.elsewhere || [] } : null;
}
/* What a board's pane is grouped by now: a board without student groups shows
   its programme lanes (splitGroupsInstead says why), and until the first answer
   the section numbers. */
function splitGrouping(boardId) {
  if (S.groupBy !== 'groups' || splitStudentGroups(boardId)) return S.groupBy;
  return S.studentGroups.held || S.studentGroups.failed ? 'programme' : 'section';
}
// The read in flight: {groups, promise, soon}; another scenario has its own `groups`.
let splitGroupsRead = null;
/* Read the groups, once for each state of the data (one that failed too, until
   an edit or the user asks). One read at a time, as choosing them is solver
   work on the server: one that an edit overtook ends first, is taken only when
   there are no groups yet, and the data as they are by then are read next.
   Never drawn under a card being dragged. */
function readSplitGroups({ renew = false } = {}) {
  const { scenarioId, studentGroups: groups } = S;
  if (!scenarioId || S.groupBy !== 'groups') return null;
  if (renew) groups.renew = true;
  if (splitGroupsRead?.groups === groups) return splitGroupsRead.promise;
  const version = groups.data;
  if (!renew && groups.version === version) return null;
  const read = { groups };
  splitGroupsRead = read;
  read.promise = (async () => {
    const data = await api(`/ops/tw/scenarios/${scenarioId}/student-groups/`, { _preview: true });
    if (S.dragSource) {
      await Promise.race([new Promise(resolve => document.addEventListener('dragend', resolve, { once: true })), sleep(10000)]);
      S.dragSource = null;
    }
    if (splitGroupsRead !== read) return undefined;
    splitGroupsRead = null;
    if (S.studentGroups !== groups) return undefined;
    const overtaken = version !== groups.data;
    if (overtaken && groups.held) return readSplitGroups();
    if (takeSplitGroups(data?.student_groups || null, version)) drawSplitPanes();
    else syncSplitGroupsStatus();
    return overtaken ? readSplitGroups() : undefined;
  })();
  // The first draw waits for the groups, but not long: a large timetable's take
  // some seconds to choose, and the section numbers show until then.
  read.soon = Promise.race([read.promise, sleep(1500)]);
  syncSplitGroupsStatus();
  return read.promise;
}
/* Take an answer (null: the groups could not be chosen). Whether the panes must
   be drawn again. */
function takeSplitGroups(answer, version) {
  const groups = S.studentGroups;
  const before = groups.latest;
  const renew = groups.renew || !groups.held;
  Object.assign(groups, { version, failed: !answer, renew: false });
  if (!answer) return !groups.held;
  groups.latest = answer;
  const { shape } = window.TimetableGroupWeek;
  if (renew || shape(answer) !== shape(groups.held)) {
    groups.held = answer;
    return true;
  }
  const elsewhere = from => S.panes.slice(0, paneCount()).map(pane => from?.boards?.[String(pane.boardId)]?.elsewhere);
  return JSON.stringify(elsewhere(before)) !== JSON.stringify(elsewhere(answer));
}
/* Mark a class selected in its pane (a week draws a lab at its lab time too). */
function selectCells(paneIdx, placementId) {
  paneEl(paneIdx)?.querySelectorAll(`.cell[data-placement-id="${placementId}"]`).forEach(cell => cell.classList.add('selected'));
  SPLIT_KEYS?.mark();
}
/* Every pane again: the class selected keeps its suggestions, a new section its
   targets, and the keyboard its pane (on the open tab). Suggestions an edit's own
   reload took off the screen were worked out before it, and stay off. */
function drawSplitPanes() {
  const focused = document.activeElement;
  const idx = focused?.closest?.('.tws-pane')?.dataset.idx;
  const suggested = document.querySelector('.tws-pane .tws-assist-summary');
  for (let i = 0; i < paneCount(); i++) renderPane(i);
  const { active, paneIdx, placementId, candidates } = S.slotAssist;
  const selected = suggested && active ? findPlacement(placementId)?.placement : null;
  if (selected) {
    paintSlotAssistCandidates(paneIdx, selected, [...candidates.values()].sort(compareOutcomeCandidates), { sticky: !S.dragSource });
    if (!S.dragSource) selectCells(paneIdx, placementId);
  }
  if (S.createAssist.active) paintCreateSectionTargets();
  // (A class, a tab or a button that had it may have it back: SPLIT_KEYS.)
  if (idx != null && !focused.isConnected && document.activeElement === document.body) focusPane(idx);
}
/* The keyboard stays in its pane when what it was on is gone: on the open
   group's tab, else on the pane's first button. */
function focusPane(idx) {
  const pane = paneEl(idx);
  (pane?.querySelector('button.gtab.on') || pane?.querySelector('.icons button'))?.focus();
}
/* Why a pane shows no student groups, '' when it does (or before the first
   answer): the line above what it shows instead. */
function splitGroupsInstead(boardId) {
  const { held, failed } = S.studentGroups;
  if (S.groupBy !== 'groups' || splitStudentGroups(boardId)) return '';
  const why = held ? (held.known ? SPLIT_GROUP_WORDS.none : SPLIT_GROUP_WORDS.unknown) : failed ? SPLIT_GROUP_WORDS.failed : '';
  return why && splitBoardLanes(boardId) ? `${why} ${SPLIT_GROUP_WORDS.byLanes}` : why;
}
/* The end of a pane's status line: the groups are being chosen, or how many of
   its board's the edits since would change (or that they could not be chosen
   again), with the button that takes the new ones. */
function splitGroupsStatusHtml(boardId) {
  const { held, latest, failed, renew } = S.studentGroups;
  if ((splitGroupsRead?.groups === S.studentGroups && (renew || !held)) || (!held && !failed)) return SPLIT_GROUP_WORDS.choosing;
  const id = String(boardId);
  const moved = held && !failed ? window.TimetableGroupWeek.changes(held.boards[id], latest.boards[id]) : 0;
  if (!failed && !moved) return '';
  const words = moved ? SPLIT_GROUP_WORDS.wouldChange(moved) : held ? SPLIT_GROUP_WORDS.notAgain : '';
  return safeHtml`${words} <button type="button" class="pane-refresh" data-action="refresh-groups">${SPLIT_GROUP_WORDS.refresh}</button>`;
}
function syncSplitGroupsStatus() {
  for (let i = 0; i < paneCount(); i++) {
    const at = paneEl(i)?.querySelector('.pane-groups');
    if (!at) continue;
    const focused = at.contains(document.activeElement);
    at.innerHTML = safeHtml`${splitGroupsStatusHtml(S.panes[i].boardId)}`;
    if (!focused) continue;
    if (at.querySelector('button')) at.querySelector('button').focus();
    else focusPane(i);
  }
}
/* A pane's groups from its board's weeks (TimetableGroupWeek.weeks), each with
   the classes the lens and the search leave; while one of them is on, the weeks
   that have one. `away`: the classes taught on another board. */
function splitWeekGroups({ levels, elsewhere }, placements) {
  const filtered = activePlanFilter() !== 'ALL' || Boolean(activeSplitSearch());
  const away = new Set(elsewhere);
  return window.TimetableGroupWeek.weeks(levels, placements, elsewhere).map(week => {
    const shown = week.meetings.filter(p => itemMatchesPlanLens(p) && itemMatchesSplitSearch(p));
    return { id: week.key, lane: false, week, away, placements: shown, ids: new Set(shown.map(p => p.term_section_id)) };
  }).filter(group => !filtered || group.placements.length);
}
/* A week's tab: the group with its programme's colour and its students (how the
   groups were counted is its title), and a dot when two of its classes meet at
   the same time; or the other sections. */
function splitWeekTab({ week }, index, on) {
  const { level, group, clashes } = week;
  const sections = new Set(week.meetings.map(p => p.term_section_id)).size;
  const counted = group && (level.limit_course ? SPLIT_GROUP_WORDS.countedOn(level.limit_course, level.limit) : SPLIT_GROUP_WORDS.countedOnElectives)
    + (level.counted_with.length ? SPLIT_GROUP_WORDS.countedWith(level.counted_with.map(pair => SPLIT_GROUP_WORDS.term(...pair))) : '');
  const label = group
    ? [ltrIsolate(week.name), SPLIT_GROUP_WORDS.regular(group.students), clashes.length ? SPLIT_GROUP_WORDS.clashes(clashes.length) : ''].filter(Boolean).join(' · ')
    : `${SPLIT_GROUP_WORDS.other} · ${sections}`;
  const title = group
    ? `${SPLIT_GROUP_WORDS.term(level.program, level.term)} · ${SPLIT_GROUP_WORDS.made(level.groups.length, SPLIT_GROUP_WORDS.regular(level.regular))} · ${counted}`
    : SPLIT_GROUP_WORDS.otherNote;
  return safeHtml`<button type="button" class="gtab${on ? ' on' : ''}" data-group="${index}" aria-pressed="${on ? 'true' : 'false'}" aria-label="${label}" title="${title}">${group
    ? safeHtml`<span class="tws-lane-chip" data-lane-tone="${splitLaneTone(level.program)}"><span class="tws-lane-dot" aria-hidden="true"></span><bdi>${week.name}</bdi></span><span class="cx">${group.students}</span>`
    : safeHtml`${SPLIT_GROUP_WORDS.other}<span class="cx">${sections}</span>`}${clashes.length ? safeHtml`<span class="clash-dot" aria-hidden="true"></span>` : ''}</button>`;
}
/* The lines between a pane's tabs and its tables: the week's classes that meet
   at the same time and its courses without a time, or why there are no groups;
   and the classes no table has a cell for (`undrawn`). */
function splitPaneNotes(boardId, week, undrawn) {
  const note = (tone, words) => safeHtml`<p class="pane-note" data-tone="${tone}">${tone === 'warning' ? safeHtml`<span class="ux-tone-icon" data-tone="warning" aria-hidden="true"></span>` : ''}<span>${words}</span></p>`;
  const noCell = undrawn.length
    ? [note('info', SPLIT_WEEK_WORDS.notDrawn(undrawn.map(p => (IS_AR
      ? `${ltrIsolate(placementShortLabel(p))} ${SPLIT_MOVE_WORDS.when(p.day, p.start_time, p.end_time)}`
      : ltrIsolate(`${placementShortLabel(p)} ${p.day} ${p.start_time}–${p.end_time}`))).join(SPLIT_GROUP_WORDS.comma)))]
    : [];
  if (!week) {
    const instead = splitGroupsInstead(boardId);
    return [...(instead ? [note('info', instead)] : []), ...noCell];
  }
  const notes = [];
  const what = p => safeHtml`<bdi>${placementShortLabel(p)}</bdi>`;
  if (week.clashes.length) {
    notes.push(note('warning', SPLIT_GROUP_WORDS.clash(week.clashes.map(({ a, b, day, start, end }, i) => {
      const when = safeHtml`${DAY_LABELS[DAYS.indexOf(day)] || day} <bdi dir="ltr">${start}–${end}</bdi>`;
      return safeHtml`${i ? SPLIT_GROUP_WORDS.clashNext : ''}${SPLIT_GROUP_WORDS.clashPair(what(a.p), what(b.p), when)}`;
    }))));
  }
  const placed = new Set(week.meetings.map(p => p.term_section_id));
  const missing = (week.group?.courses || []).filter(course => !placed.has(course.section_id)).map(course => ltrIsolate(course.code));
  if (missing.length) notes.push(note('info', SPLIT_WEEK_WORDS.notPlaced(missing.join(SPLIT_GROUP_WORDS.comma))));
  return [...notes, ...noCell];
}
const splitBoardLabel = id => boardName(S.boards.find(board => String(board.id) === String(id))?.label || '');
/* The rows of a week a class is drawn in, the first and the last: the one it
   shares most minutes with, for an English class every one it meets in (the
   Excel's rules, TimetableGroupWeek). */
function weekRowsOf(slots, p) {
  const rule = window.TimetableGroupWeek;
  const row = rule.columnOf(slots, p);
  return (globalThis.TimetableMeetingPolicy?.isEnglish(p) && rule.englishColumns(slots, p.start_time, p.end_time)) || [row, row];
}
/* One week as a table: lectures, English and labs together, its rows the lecture
   times. A class at a time of its own says it. Classes of one cell stand one
   under the other. */
function renderWeekHTML(slots, { week, away, placements }, issueMap, blockCtx = splitBlockContext(splitScenarioColumns(slots))) {
  const clashing = new Set(week.clashes.flatMap(({ a, b }) => [a.p, b.p]));
  const columns = DAYS.map(day => {
    const rows = new Map();
    const spans = [];
    placements.filter(p => p.day === day).forEach(p => {
      const [first, last] = weekRowsOf(slots, p);
      if (last > first) spans.push([first, last]);
      rows.set(first, [...(rows.get(first) || []), p]);
    });
    return { rows, merged: window.TimetableGroupWeek.joined(spans) };
  });
  const cellHtml = (day, column, index) => {
    const { rows, merged } = columns[column];
    const [from, to] = merged.find(([first, last]) => first <= index && index <= last) || [index, index];
    if (index > from) return '';
    const slot = slots[index];
    const parts = slots.slice(from, to + 1);
    const held = parts.flatMap((_part, i) => rows.get(from + i) || []);
    const area = `grid-area:${index + 1}/${column + 2}/span ${parts.length}/auto;`;
    const isBlocked = part => blockCtx.blocked.has(`${day}|${part.start}`);
    // A cell over several rows has each one's toggle, at that row.
    const toggles = parts.map((part, i) => splitBlockToggleHtml('cell', day, part.start, part.end, isBlocked(part), i ? `inset-block-start:calc(100% * ${i} / ${parts.length} + 1px)` : ''));
    // (An English class says its hours itself.)
    const card = (p, style, toggle) => splitCardHtml(p, day, slot, issueMap, toggle, {
      style, sameTime: clashing.has(p), board: away.has(p) ? splitBoardLabel(p.board_id) || '—' : '',
      ownTime: !globalThis.TimetableMeetingPolicy?.isEnglish(p) && (parts.length > 1 || p.start_time !== slot.start || p.end_time !== slot.end),
    });
    if (!held.length) return splitFreeCellHtml(day, slot, isBlocked(slot), toggles, area);
    if (held.length === 1 && parts.length === 1) return card(held[0], area, toggles);
    return splitSharedCellHtml(day, parts, held.map(one => card(one, '', '')), toggles, area);
  };
  return safeHtml`<div class="block-grid lect-grid week-grid">${splitRulerHtml('SLOT', blockCtx)}<div class="week-rows">${slots.map((slot, index) => safeHtml`<div class="slot-row" title="${repairCode(`${slot.start}–${slot.end}`)}">${splitPeriodHtml(index + 1, slot, blockCtx, `grid-area:${index + 1}/1`)}${DAYS.map((day, column) => cellHtml(day, column, index))}</div>`)}</div></div>`;
}
/* The lab times a lab can take in a row of a week: those drawn in it, else the
   nearest one (TimetableGroupWeek.labTimes); none when only online classes may
   take them (slotPoolForPlacement). */
function weekLabTimes(paneIdx, { start, end }, placement) {
  const data = S.panes[paneIdx]?.boardData;
  const slots = boardLectureSlots(data);
  const offered = slotPoolForPlacement(data, placement);
  return window.TimetableGroupWeek.labTimes(slots, boardLabSlots(data).filter(slot => !slot.policy_only), slots.findIndex(slot => slot.start === start && slot.end === end))
    .filter(slot => offered.some(one => one.start === slot.start && one.end === slot.end));
}
/* The row of a week under the pointer (an English class covers several). Asked
   while the suggestions show: the table moves up when their line goes. */
function weekRowAt(cell, event) {
  const off = label => { const box = label.getBoundingClientRect(); return Math.max(box.top - event.clientY, event.clientY - box.bottom, 0); };
  const near = [...cell.closest('.week-rows').querySelectorAll('.slbl')].filter(label => label.getBoundingClientRect().height)
    .sort((a, b) => off(a) - off(b))[0];
  return near ? { start: near.dataset.blockStart, end: near.dataset.blockEnd } : { start: cell.dataset.start, end: cell.dataset.end };
}
/* The time a drop on a row of a week means: the row's, and for a lab a lab time
   of that row, the one suggested there first. Null: nothing to move, as when
   the class is let go over a row it is drawn in. `quiet`: only asked. */
function weekDropTime(paneIdx, day, row, placement, suggested, quiet = false) {
  if (!placement) return row;
  const is = one => slot => slot.start === one?.start && slot.end === one?.end;
  const slots = boardLectureSlots(S.panes[paneIdx].boardData);
  const [from, to] = weekRowsOf(slots, placement);
  if (day === placement.day && slots.slice(from, to + 1).some(is(row))) return null;
  if (!isLabPlacement(placement) || !boardLabSlots(S.panes[paneIdx].boardData).length) return row;
  const times = weekLabTimes(paneIdx, row, placement);
  if (!times.length) { if (!quiet) notify.warning(SPLIT_WEEK_WORDS.eveningOnly); return null; }
  return times.find(is(suggested)) || times[0];
}
/* A pane shows one group at a time: before some classes are pointed at, a pane
   whose open group has none of them opens the first that has. */
function openWeeksOf(wanted) {
  for (let i = 0; i < paneCount(); i++) {
    const pane = S.panes[i];
    const board = pane.boardData?.placements || [];
    const student = board.length ? splitStudentGroups(pane.boardId) : null;
    const found = new Set(student ? board.filter(wanted) : []);
    if (!found.size) continue;
    const has = group => group?.placements.some(p => found.has(p));
    const weeks = splitWeekGroups(student, board);
    const week = has(weeks.find(group => group.id === pane.groupKey)) ? null : weeks.find(has);
    if (week) {
      pane.groupKey = week.id;
      renderPane(i);
    }
  }
}
/* Selection's line: the groups that use the section, on any board. */
function splitGroupsFieldHtml(p) {
  const { held } = S.studentGroups;
  if (S.groupBy !== 'groups' || !held?.known) return '';
  const names = (window.TimetableGroupWeek.sharers(held).get(p.term_section_id) || []).map(group => group.name);
  return safeHtml`<div class="tws-sel-field"><span class="label">${SPLIT_GROUP_WORDS.title}</span><span class="value">${names.length ? names.map((name, i) => safeHtml`${i ? ' · ' : ''}<bdi>${name}</bdi>`) : SPLIT_GROUP_WORDS.inNone}</span></div>`;
}

// 20 distinct mid-dark course colours — tuned for a dark workspace so
// they distinguish courses at a glance without looking washed-out like
// the main page's light pastels. Each is ~35 % saturation / 40 % lightness
// with a complementary brighter accent for the left border stripe.
const COURSE_COLORS = [
  ['#3D5A80', '#6D94C4'],  // slate blue
  ['#456B52', '#72A687'],  // forest
  ['#8C4A4A', '#C47A7A'],  // dusty red
  ['#85733A', '#C4A86D'],  // mustard (white ink 4.7:1)
  ['#5C3D73', '#8C6DA6'],  // plum
  ['#3D6B52', '#6DA687'],  // emerald
  ['#8C6B3D', '#C4A06D'],  // bronze
  ['#3D7385', '#6DA8C0'],  // teal blue
  ['#8A5F3F', '#C49070'],  // terracotta
  ['#3D7368', '#6DA89C'],  // dark teal
  ['#6B3D73', '#A86DB3'],  // violet
  ['#8A4A66', '#C47A96'],  // rose pink
  ['#3D734A', '#6DA87A'],  // pine
  ['#73583D', '#A88A70'],  // olive brown
  ['#3D4F73', '#6D85A8'],  // dark navy
  ['#734A3D', '#A87A70'],  // brown
  ['#3D7352', '#6DA887'],  // emerald alt
  ['#73513D', '#A88570'],  // sienna
  ['#553D73', '#8A6DA8'],  // deep purple
  ['#4C5F73', '#7E93A8'],  // slate
];
const _courseColorMap = {};
function courseColorKey(code) {
  return normaliseCourseCode(code) || '__UNKNOWN__';
}
function courseColor(code) {
  const key = courseColorKey(code);
  if (!_courseColorMap[key]) {
    const idx = Object.keys(_courseColorMap).length % COURSE_COLORS.length;
    _courseColorMap[key] = COURSE_COLORS[idx];
  }
  return _courseColorMap[key][0];
}
function courseColorBorder(code) {
  const key = courseColorKey(code);
  if (!_courseColorMap[key]) courseColor(key);
  return _courseColorMap[key][1];
}
function isLabPlacement(p) {
  if (globalThis.TimetableMeetingPolicy?.isEnglish(p)) return false;
  if (!p || !p.start_time || !p.end_time) return false;
  const toMin = t => {
    const parts = String(t).split(':');
    const h = Number(parts[0]), m = Number(parts[1]);
    if (!Number.isFinite(h) || !Number.isFinite(m)) return NaN;
    return h * 60 + m;
  };
  const diff = toMin(p.end_time) - toMin(p.start_time);
  return Number.isFinite(diff) && diff > 80;
}

/* The start of the column a class is in: its own, or for a class that starts a
   few minutes off its regular slot (Change time) that slot's. */
const columnStart = p => p.regular_slot?.start || p.start_time;

function toMinutes(t) {
  const parts = String(t || '').split(':');
  const h = Number(parts[0]), m = Number(parts[1]);
  if (!Number.isFinite(h) || !Number.isFinite(m)) return NaN;
  return h * 60 + m;
}

function durationMinutes(start, end) {
  const a = toMinutes(start), b = toMinutes(end);
  return Number.isFinite(a) && Number.isFinite(b) ? b - a : 0;
}

function timeOverlaps(aStart, aEnd, bStart, bEnd) {
  const a0 = toMinutes(aStart), a1 = toMinutes(aEnd);
  const b0 = toMinutes(bStart), b1 = toMinutes(bEnd);
  if (![a0, a1, b0, b1].every(Number.isFinite)) return false;
  return a0 < b1 && b0 < a1;
}

function placementInstructor(p) {
  return ((p && p.meetings && p.meetings[0]) ? p.meetings[0].instructor : '') || '';
}

/* Whose section this is for instructor protection: with one teacher per
   section, the teacher the shared rule shows (none while it is to be decided
   or not shown: a meeting row can carry a stale name, and an unknown
   section's is never shown); otherwise the meeting's name, as before. */
function placementTeacherName(p) {
  if (!hasSectionTeacher(p)) return placementInstructor(p);
  const teacher = window.TimetableSectionTeacher.teacherOf(p);
  return teacher.state === 'named' ? teacher.name : '';
}

function sectionRank(section) {
  const m = String(section || '').match(/\d+/);
  return m ? Number(m[0]) : 999;
}

function slotAssistKey(kind, day, start) {
  return `${normaliseSlotKind(kind)}:${day}:${start}`;
}

function normaliseSlotKind(kind) {
  const value = String(kind || '').trim().toLowerCase();
  return value.startsWith('lab') ? 'lab' : 'lect';
}

function slotKindForPlacement(placement) {
  return isLabPlacement(placement) ? 'lab' : 'lect';
}

function placementShortLabel(placement) {
  return `${placement.course_code || ''} ${placement.section || ''}`.trim();
}

function protectionKey() {
  return `twsSplitProtections:${S.scenarioId || 'none'}`;
}

function protectionValue(value) {
  return String(value || '').trim().toUpperCase();
}

function timeProtectionKey(day, start) {
  return `${protectionValue(day)}:${String(start || '').trim()}`;
}

function resetProtections() {
  S.protections = { instructors: new Set(), rooms: new Set(), times: new Set() };
}

function loadProtections() {
  resetProtections();
  if (!S.scenarioId) return;
  try {
    const raw = localStorage.getItem(protectionKey());
    if (!raw) return;
    const data = JSON.parse(raw);
    S.protections.instructors = new Set((data.instructors || []).map(protectionValue).filter(Boolean));
    S.protections.rooms = new Set((data.rooms || []).map(protectionValue).filter(Boolean));
    S.protections.times = new Set((data.times || []).map(String).filter(Boolean));
  } catch {
    resetProtections();
  }
}

function saveProtections() {
  if (!S.scenarioId) return;
  localStorage.setItem(protectionKey(), JSON.stringify({
    instructors: Array.from(S.protections.instructors),
    rooms: Array.from(S.protections.rooms),
    times: Array.from(S.protections.times),
  }));
}

function toggleProtection(kind, value) {
  const set = S.protections[kind];
  const key = kind === 'times' ? String(value || '') : protectionValue(value);
  if (!set || !key) return false;
  if (set.has(key)) {
    set.delete(key);
    saveProtections();
    return false;
  }
  set.add(key);
  saveProtections();
  return true;
}

function placementProtectionReasons(placement) {
  if (!placement) return [];
  const reasons = [];
  const instructor = protectionValue(placementTeacherName(placement));
  const room = protectionValue(placement.room);
  const time = timeProtectionKey(placement.day, columnStart(placement));
  if (placement.is_locked) reasons.push(IS_AR ? 'مقفلة' : 'locked section');
  if (instructor && S.protections.instructors.has(instructor)) reasons.push(`${IS_AR ? 'مدرس محمي' : 'protected instructor'} ${SPLIT_MOVE_WORDS.evidence(placementTeacherName(placement))}`);
  if (room && room !== 'UNASSIGNED' && S.protections.rooms.has(room)) reasons.push(`${IS_AR ? 'قاعة محمية' : 'protected room'} ${repairCode(placement.room)}`);
  if (S.protections.times.has(time)) reasons.push(`${IS_AR ? 'وقت محمي' : 'protected time'} ${PAGE_WORDS.at(placement.day, columnStart(placement))}`);
  return reasons;
}

function isPlacementProtected(placement) {
  return placementProtectionReasons(placement).length > 0;
}

function slotPoolForPlacement(boardData, placement) {
  const kind = slotKindForPlacement(placement);
  // Never a policy column, and an evening (online-only) one only to a meeting
  // already in one: a room-consuming class is never offered 18:30.
  const base = window.TimetableSlotConfig.offeredColumns(
    kind === 'lab' ? boardLabSlots(boardData) : boardLectureSlots(boardData),
    columnStart(placement),
  );
  const duration = durationMinutes(placement.start_time, placement.end_time);
  const matching = base.filter(slot => Math.abs(durationMinutes(slot.start, slot.end) - duration) <= 5);
  return matching.length ? matching : base;
}

function courseCompanionForSplitMove(boardData, placement) {
  const instructor = placementInstructor(placement).trim().toUpperCase();
  const courseCode = normaliseCourseCode(placement.course_code);
  const rank = sectionRank(placement.section);
  const kind = slotKindForPlacement(placement);
  return (boardData.placements || [])
    .filter(p => String(p.id) !== String(placement.id))
    .filter(p => normaliseCourseCode(p.course_code) === courseCode)
    .filter(p => String(p.section || '') !== String(placement.section || ''))
    .filter(p => slotKindForPlacement(p) === kind)
    .sort((a, b) => {
      const ai = placementInstructor(a).trim().toUpperCase();
      const bi = placementInstructor(b).trim().toUpperCase();
      const aSameInstructor = instructor && ai === instructor ? 0 : 1;
      const bSameInstructor = instructor && bi === instructor ? 0 : 1;
      return aSameInstructor - bSameInstructor ||
        Math.abs(sectionRank(a.section) - rank) - Math.abs(sectionRank(b.section) - rank) ||
        sectionRank(a.section) - sectionRank(b.section) ||
        String(a.section || '').localeCompare(String(b.section || ''));
    })[0] || null;
}

function classifySplitTargets(boardData, targets) {
  const movingIds = new Set(targets.map(t => String(t.placement.id)));
  const seen = new Set();
  const evidence = [];
  let critical = 0;
  let warning = 0;

  function add(kind, a, b) {
    const key = `${kind}:${[a, b].map(String).sort().join(':')}`;
    if (seen.has(key)) return false;
    seen.add(key);
    return true;
  }

  function compare(target, other) {
    const otherPlacement = other.placement || other;
    if (String(target.day) !== String(other.day)) return;
    if (!timeOverlaps(target.start, target.end, other.start_time || other.start, other.end_time || other.end)) return;

    const otherId = otherPlacement.id || `target-${otherPlacement.course_code}-${otherPlacement.section}`;
    const targetName = placementShortLabel(target.placement);
    const otherName = placementShortLabel(otherPlacement);
    const otherSlot = SPLIT_MOVE_WORDS.when(other.day || otherPlacement.day, other.start_time || other.start, other.end_time || other.end);

    if (add('time', target.placement.id, otherId)) {
      critical += 1;
      evidence.push(SPLIT_MOVE_WORDS.uses(otherName, otherSlot));
    }

    const instructor = placementInstructor(target.placement).trim().toUpperCase();
    const otherInstructor = placementInstructor(otherPlacement).trim().toUpperCase();
    if (instructor && otherInstructor && instructor === otherInstructor && add('instructor', target.placement.id, otherId)) {
      critical += 1;
      evidence.push(SPLIT_MOVE_WORDS.teaches(placementInstructor(target.placement), targetName, otherName));
    }

    const room = String(target.placement.room || '').trim().toUpperCase();
    const otherRoom = String(other.room || otherPlacement.room || '').trim().toUpperCase();
    if (!globalThis.TimetableMeetingPolicy?.isEnglish(target.placement) && !globalThis.TimetableMeetingPolicy?.isEnglish(otherPlacement)
      && room && otherRoom && room !== 'UNASSIGNED' && room === otherRoom && add('room', target.placement.id, otherId)) {
      warning += 1;
      evidence.push(SPLIT_MOVE_WORDS.occupied(target.placement.room));
    }
  }

  targets.forEach(target => {
    (boardData.placements || []).forEach(other => {
      if (movingIds.has(String(other.id))) return;
      compare(target, other);
    });
  });

  targets.forEach((target, idx) => {
    targets.slice(idx + 1).forEach(other => {
      compare(target, {
        id: other.placement.id,
        placement: other.placement,
        day: other.day,
        start_time: other.start,
        end_time: other.end,
        room: other.placement.room,
      });
    });
  });

  return { critical, warning, evidence: evidence.slice(0, 3) };
}

function splitPairOption(boardData, placement, day, slot, slots) {
  const companion = courseCompanionForSplitMove(boardData, placement);
  if (!companion) return null;
  const idx = slots.findIndex(s => s.start === slot.start && s.end === slot.end);
  if (idx < 0) return null;
  const selectedRank = sectionRank(placement.section);
  const companionRank = sectionRank(companion.section);
  const naturalRelation = companionRank >= selectedRank ? 'after' : 'before';
  const options = [
    { relation: 'after', slot: slots[idx + 1] },
    { relation: 'before', slot: slots[idx - 1] },
  ].filter(option => option.slot);

  return options.map(option => {
    const transition = option.relation === 'after'
      ? toMinutes(option.slot.start) - toMinutes(slot.end)
      : toMinutes(slot.start) - toMinutes(option.slot.end);
    if (transition < 0 || transition > 15) return null;
    const targets = [
      { placement, day, start: slot.start, end: slot.end },
      { placement: companion, day, start: option.slot.start, end: option.slot.end },
    ];
    const result = classifySplitTargets(boardData, targets);
    const preferred = option.relation === naturalRelation;
    const score = (result.critical * 1000) + (result.warning * 120) + (preferred ? -35 : 0) + transition;
    return {
      companion,
      relation: option.relation,
      start: option.slot.start,
      end: option.slot.end,
      critical: result.critical,
      warning: result.warning,
      transition,
      preferred,
      score,
    };
  }).filter(Boolean).sort((a, b) => a.score - b.score)[0] || null;
}

function splitSlotScore(candidate, placement) {
  return (candidate.critical * 1000) +
    (candidate.warning * 120) +
    candidateQualityPenalty(candidate) +
    (candidate.pair && !candidate.pair.critical ? -35 : 0) +
    (String(candidate.day) === String(placement.day) ? 0 : 12) +
    Math.round(Math.abs(toMinutes(candidate.start) - toMinutes(placement.start_time)) / 10);
}

function candidateOutcome(candidate) {
  return candidate?.student_outcome || null;
}

function candidateExactRepair(candidate) {
  return candidate?.exact_repair || candidate?.metrics?.exact_repair || null;
}

function candidateHasDeepRepair(candidate) {
  return !!candidate?.deepRepair;
}

function slotAssistExactRepairLoading(candidate = null) {
  if (!S.slotAssist.deepRepairLoading) return false;
  if (!candidate) return true;
  return !candidateHasDeepRepair(candidate) && !candidateExactRepair(candidate)?.enabled;
}

function candidateExactRepairSolved(candidate) {
  const exact = candidateExactRepair(candidate);
  if (!exact?.enabled) return false;
  const status = String(candidate?.solver_status || exact.solver_status || '').toLowerCase();
  const candidateStatus = String(candidate?.status || '').toLowerCase();
  return ['optimal', 'feasible'].includes(status)
    && (!candidateStatus || candidateStatus === 'feasible');
}

function exactRepairRankKey(candidate) {
  const exact = candidateExactRepair(candidate);
  const ranking = candidate?.metrics?.ranking || {};
  if (Array.isArray(ranking.rank_key) && ranking.rank_key.length) {
    return ranking.rank_key.map(value => Number.isFinite(Number(value)) ? Number(value) : String(value));
  }
  if (!exact?.enabled) return [1, 999999, 999999, 0, 0, 999999, 999999, 999999];
  const solved = candidateExactRepairSolved(candidate) ? 0 : 1;
  return [
    solved,
    Number(exact.existing_lost || 0),
    Number(exact.unresolved_blocked || 0),
    -Number(exact.blocked_recovered || 0),
    -Number(exact.requested_courses_recovered || 0),
    Number(exact.students_moved || 0),
    Number(exact.section_changes || 0),
    Number(exact.timetable_quality?.penalty || 0),
  ];
}

function candidateQualityPenalty(candidate) {
  if (!candidate) return 0;
  const direct = candidate.timetable_quality?.penalty ?? candidate.quality_score;
  if (direct != null) return Number(direct || 0);
  return Number(candidate.student_outcome?.after?.quality_penalty || 0);
}

function candidateQualitySignal(candidate) {
  const quality = candidate?.timetable_quality || {};
  const reasons = Array.isArray(quality.reasons) ? quality.reasons : [];
  const top = reasons.find(row => Number(row.penalty || 0) > 0);
  if (!top) return '';
  return SPLIT_MOVE_WORDS.quality(serverSaid(String(top.label || top.component || '')), Number(top.penalty || 0));
}

function compareScoreLists(a = [], b = []) {
  const len = Math.max(a.length, b.length);
  for (let i = 0; i < len; i += 1) {
    const av = Number(a[i] ?? 999999);
    const bv = Number(b[i] ?? 999999);
    if (av !== bv) return av - bv;
  }
  return 0;
}

function compareRankLists(a = [], b = []) {
  const len = Math.max(a.length, b.length);
  for (let i = 0; i < len; i += 1) {
    const av = a[i] ?? 999999;
    const bv = b[i] ?? 999999;
    if (typeof av === 'number' && typeof bv === 'number') {
      if (av !== bv) return av - bv;
    } else {
      const cmp = String(av).localeCompare(String(bv));
      if (cmp) return cmp;
    }
  }
  return 0;
}

function compareOutcomeCandidates(a, b) {
  const ae = candidateExactRepair(a);
  const be = candidateExactRepair(b);
  if (ae || be || candidateHasDeepRepair(a) || candidateHasDeepRepair(b)) {
    const exactCompare = compareRankLists(exactRepairRankKey(a), exactRepairRankKey(b));
    if (exactCompare) return exactCompare;
    const ar = Number(a?.score_rank || 999999);
    const br = Number(b?.score_rank || 999999);
    if (ar !== br) return ar - br;
  }
  const ao = candidateOutcome(a);
  const bo = candidateOutcome(b);
  if (ao || bo) {
    const scoreCompare = compareScoreLists(ao?.after?.score || [], bo?.after?.score || []);
    if (scoreCompare) return scoreCompare;
    const qualityCompare = candidateQualityPenalty(a) - candidateQualityPenalty(b);
    if (qualityCompare) return qualityCompare;
    const unresolvedCompare = Number(ao?.unresolved_course_delta ?? 999999) - Number(bo?.unresolved_course_delta ?? 999999);
    if (unresolvedCompare) return unresolvedCompare;
    const blockedCompare = Number(ao?.blocked_students_delta ?? 999999) - Number(bo?.blocked_students_delta ?? 999999);
    if (blockedCompare) return blockedCompare;
  }
  return (a.rank || 999) - (b.rank || 999) || (a.score || 0) - (b.score || 0);
}

function candidateOutcomeSignal(candidate) {
  const exact = candidateExactRepair(candidate);
  if (exact?.enabled) {
    const lost = Number(exact.existing_lost || 0);
    const recovered = Number(exact.blocked_recovered || 0);
    const requested = Number(exact.requested_courses_recovered || 0);
    const unresolved = Number(exact.unresolved_blocked || 0);
    if (lost > 0) return SPLIT_MOVE_WORDS.wouldLose(lost);
    if (!candidateExactRepairSolved(candidate)) return SPLIT_MOVE_WORDS.noExact;
    if (recovered > 0) return SPLIT_MOVE_WORDS.recovered(recovered);
    if (unresolved > 0) return SPLIT_MOVE_WORDS.remain(unresolved);
    if (requested > 0) return SPLIT_MOVE_WORDS.served(requested);
    return SPLIT_MOVE_WORDS.exactSame;
  }
  if (candidateHasDeepRepair(candidate)) return SPLIT_MOVE_WORDS.noExact;
  if (slotAssistExactRepairLoading(candidate)) return SPLIT_MOVE_WORDS.exactRunning;
  return '';
}

function candidateOutcomeImpact(candidate) {
  const outcome = candidateOutcome(candidate);
  if (!outcome) return '';
  const before = outcome.before || {};
  const after = outcome.after || {};
  const bits = [
    SPLIT_MOVE_WORDS.from('blocked', Number(before.blocked_students || 0), Number(after.blocked_students || 0)),
    SPLIT_MOVE_WORDS.from('courses', Number(before.unresolved_courses || 0), Number(after.unresolved_courses || 0)),
  ];
  const allClashDelta = Number(outcome.all_clash_delta || 0);
  const mixedDelta = Number(outcome.mixed_blockers_delta || 0);
  if (allClashDelta) bits.push(SPLIT_MOVE_WORDS.from('all_clash', Number(before.all_clash || 0), Number(after.all_clash || 0)));
  if (mixedDelta) bits.push(SPLIT_MOVE_WORDS.from('mixed', Number(before.mixed_blockers || 0), Number(after.mixed_blockers || 0)));
  const improved = Number(outcome.improved_student_count || 0);
  const worsened = Number(outcome.worsened_student_count || 0);
  if (improved || worsened) bits.push(SPLIT_MOVE_WORDS.better(improved, worsened));
  return bits.join(' | ');
}

function candidateRegressionReason(candidate) {
  const { worse } = PAGE_WORDS;
  if (!candidate) return worse.missing;
  // The server's writers' check: the teacher's rules forbid this time (or a
  // companion's / another meeting's in a bundle). A human may still choose it.
  if (candidate.teacher_rule_blocked) return worse.teacher;
  const exact = candidateExactRepair(candidate);
  if (exact?.enabled) {
    const lost = Number(exact.existing_lost || 0);
    if (lost > 0) return worse.lost(lost);
    if (!candidateExactRepairSolved(candidate)) return worse.noExact;
    return '';
  }
  if (candidateHasDeepRepair(candidate)) return worse.noExact;
  const pairCritical = Number(candidate.pair?.critical || 0);
  if (pairCritical > 0) return worse.pair(pairCritical);
  const outcome = candidateOutcome(candidate);
  if (outcome) {
    const clashDelta = Number(outcome.actual_clash_delta || 0);
    const unresolvedDelta = Number(outcome.unresolved_course_delta || 0);
    const blockedDelta = Number(outcome.blocked_students_delta || 0);
    const worsened = Number(outcome.worsened_student_count || 0);
    if (clashDelta > 0) return worse.clashes(clashDelta);
    if (unresolvedDelta > 0) return worse.requests(unresolvedDelta);
    if (blockedDelta > 0) return worse.blocked(blockedDelta);
    if (worsened > 0) return worse.worsens(worsened);
  }
  const criticalDelta = Number(candidate.critical_improvement || 0);
  if (criticalDelta < 0) return worse.critical(Math.abs(criticalDelta));
  if (candidate?.student_outcome_tone === 'worsens') return worse.outcome;
  if (candidateHasEvidence(candidate, ['instructor', 'same_course'])) return worse.local;
  if (slotAssistTone(candidate) === 'avoid') return worse.target;
  return '';
}

function candidateIsHardRegression(candidate) {
  return !!candidateRegressionReason(candidate);
}

function candidateIsValidatedSafe(candidate) {
  if (!candidate || candidateIsHardRegression(candidate)) return false;
  if (slotAssistExactRepairLoading(candidate)) return false;
  if (Number(candidate.critical_count || 0) > 0) return false;
  const exact = candidateExactRepair(candidate);
  if (exact?.enabled) {
    return candidateExactRepairSolved(candidate)
      && Number(exact.existing_lost || 0) === 0
      && (
        Number(exact.blocked_recovered || 0) > 0
        || Number(exact.requested_courses_recovered || 0) > 0
      );
  }
  if (candidateHasDeepRepair(candidate)) return false;
  const outcome = candidateOutcome(candidate);
  if (!outcome) return false;
  const clashDelta = Number(outcome.actual_clash_delta || 0);
  const unresolvedDelta = Number(outcome.unresolved_course_delta || 0);
  const blockedDelta = Number(outcome.blocked_students_delta || 0);
  const worsened = Number(outcome.worsened_student_count || 0);
  if (clashDelta > 0 || unresolvedDelta > 0 || blockedDelta > 0 || worsened > 0) return false;
  return clashDelta < 0
    || unresolvedDelta < 0
    || blockedDelta < 0
    || Number(outcome.improved_student_count || 0) > 0;
}

function quickFixCandidateRank(candidate) {
  const outcome = candidateOutcome(candidate) || {};
  return (
    Math.max(0, -Number(outcome.actual_clash_delta || 0)) * 6000
    + Math.max(0, -Number(outcome.unresolved_course_delta || 0)) * 1400
    + Math.max(0, -Number(outcome.blocked_students_delta || 0)) * 350
    + Number(outcome.improved_student_count || 0) * 25
    + Number(candidate.impact_improvement || 0) * 1000
    + Number(candidate.student_improvement || 0) * 100
    + Number(candidate.critical_improvement || 0) * 100
    + Number(candidate.warning_improvement || 0) * 10
    - Number(candidate.score || 0)
  );
}

function compareQuickFixCandidates(a, b) {
  return quickFixCandidateRank(b) - quickFixCandidateRank(a)
    || compareOutcomeCandidates(a, b);
}

function buildSplitSlotCandidates(paneIdx, placement) {
  const boardData = S.panes[paneIdx]?.boardData;
  if (!boardData || !placement) return [];
  const kind = slotKindForPlacement(placement);
  const slots = slotPoolForPlacement(boardData, placement);
  const rows = [];
  DAYS.forEach(day => {
    slots.forEach(slot => {
      if (String(day) === String(placement.day) && String(slot.start) === String(columnStart(placement))) return;
      const result = classifySplitTargets(boardData, [
        { placement, day, start: slot.start, end: slot.end },
      ]);
      const pair = splitPairOption(boardData, placement, day, slot, slots);
      if (pair) {
        const pairReasons = placementProtectionReasons(pair.companion);
        if (pairReasons.length) pair.protected = pairReasons;
      }
      const candidate = {
        kind,
        day,
        start: slot.start,
        end: slot.end,
        critical: result.critical,
        warning: result.warning,
        evidence: result.evidence,
        pair,
      };
      candidate.score = splitSlotScore(candidate, placement);
      rows.push(candidate);
    });
  });
  rows.sort((a, b) => a.score - b.score || DAYS.indexOf(a.day) - DAYS.indexOf(b.day) || toMinutes(a.start) - toMinutes(b.start));
  rows.forEach((row, idx) => { row.rank = idx + 1; });
  return rows;
}

function splitSlotLabel(candidate) {
  if (!candidate) return '';
  const outcomeSignal = candidateOutcomeSignal(candidate);
  if (outcomeSignal) return outcomeSignal;
  if (candidate.pair && !candidate.pair.protected) return SPLIT_MOVE_WORDS.bundle;
  const improvement = Number(candidate.impact_improvement || 0);
  const savedStudents = Number(candidate.student_improvement || 0);
  if (improvement > 0 && savedStudents > 0) return SPLIT_MOVE_WORDS.save(savedStudents);
  if (improvement > 0) return SPLIT_MOVE_WORDS.improve;
  if (candidate.badge) return SPLIT_MOVE_WORDS.badge(String(candidate.badge));
  if (candidate.rank === 1) return candidate.critical ? SPLIT_MOVE_WORDS.leastBad : SPLIT_MOVE_WORDS.best;
  const students = Number(candidate.student_affected_count || candidate.studentAffected || 0);
  if (students) return SPLIT_MOVE_WORDS.students(students);
  if (candidate.critical) return SPLIT_MOVE_WORDS.conflicts(candidate.critical);
  if (candidate.warning) return SPLIT_MOVE_WORDS.warnings(candidate.warning);
  return SPLIT_MOVE_WORDS.clean;
}

function candidateImpactSummary(candidate) {
  const exact = candidateExactRepair(candidate);
  if (exact?.enabled) {
    const bits = [];
    bits.push(SPLIT_MOVE_WORDS.exactRecovered(Number(exact.blocked_recovered || 0)));
    bits.push(SPLIT_MOVE_WORDS.exactUnresolved(Number(exact.unresolved_blocked || 0)));
    bits.push(SPLIT_MOVE_WORDS.exactLost(Number(exact.existing_lost || 0)));
    bits.push(SPLIT_MOVE_WORDS.exactMoved(Number(exact.students_moved || 0)));
    const cascade = exact.cascade || {};
    if (cascade.requires_multi_course_cascade) {
      bits.push(SPLIT_MOVE_WORDS.cascade(Number(cascade.touched_course_count || 0)));
    }
    return bits.join(' | ');
  }
  if (candidateHasDeepRepair(candidate)) {
    const status = candidate.status || 'not_solved';
    const solver = candidate.solver_status || 'not_run';
    return SPLIT_MOVE_WORDS.exactStatus(status, solver);
  }
  if (slotAssistExactRepairLoading(candidate)) return SPLIT_MOVE_WORDS.exactRunningNow;
  if (!candidate || candidate.current_impact_score == null) return '';
  const outcomeImpact = candidateOutcomeImpact(candidate);
  const beforeStudents = Number(candidate.current_student_affected_count || 0);
  const afterStudents = Number(candidate.student_affected_count || candidate.studentAffected || 0);
  const studentDelta = Number(candidate.student_improvement || (beforeStudents - afterStudents));
  const beforeCritical = Number(candidate.current_critical_count || 0);
  const afterCritical = Number(candidate.critical_count || candidate.critical || 0);
  const criticalDelta = Number(candidate.critical_improvement || (beforeCritical - afterCritical));
  const beforeWarning = Number(candidate.current_warning_count || 0);
  const afterWarning = Number(candidate.warning_count || candidate.warning || 0);
  const warningDelta = Number(candidate.warning_improvement || (beforeWarning - afterWarning));
  const bits = [];
  if (outcomeImpact) bits.push(SPLIT_MOVE_WORDS.outcome(outcomeImpact));
  const qualitySignal = candidateQualitySignal(candidate);
  if (qualitySignal) bits.push(qualitySignal);
  bits.push(SPLIT_MOVE_WORDS.from('cross risk', beforeStudents, afterStudents));
  if (studentDelta > 0) bits.push(SPLIT_MOVE_WORDS.fewer(studentDelta));
  else if (studentDelta < 0) bits.push(SPLIT_MOVE_WORDS.more(Math.abs(studentDelta)));
  if (criticalDelta > 0) bits.push(SPLIT_MOVE_WORDS.from('critical', beforeCritical, afterCritical));
  else if (criticalDelta < 0) bits.push(SPLIT_MOVE_WORDS.moreCritical(Math.abs(criticalDelta)));
  if (warningDelta > 0) bits.push(SPLIT_MOVE_WORDS.from('warnings', beforeWarning, afterWarning));
  return bits.join(' | ');
}

function candidateEvidenceList(candidate) {
  const rows = Array.isArray(candidate?.evidence) ? candidate.evidence : [];
  return rows
    .map(item => {
      if (typeof item === 'string') {
        return { kind: 'note', tone: 'note', title: item, detail: '', student_count: 0 };
      }
      if (!item || typeof item !== 'object') return null;
      return {
        ...item,
        kind: String(item.kind || 'note').toLowerCase(),
        tone: String(item.tone || '').toLowerCase(),
        title: String(item.title || ''),
        detail: String(item.detail || ''),
        student_count: Number(item.student_count || item.studentCount || 0),
      };
    })
    .filter(Boolean);
}

function candidateEvidenceText(evidence) {
  if (!evidence) return '';
  return `${serverSaid(evidence.title || '')}${evidence.detail ? ` | ${serverSaid(evidence.detail)}` : ''}`.trim();
}

function candidateRankingReasons(candidate) {
  const rows = Array.isArray(candidate?.ranking_reasons) ? candidate.ranking_reasons : [];
  return rows
    .map(item => {
      if (!item || typeof item !== 'object') return null;
      return {
        ...item,
        kind: String(item.kind || 'note').toLowerCase(),
        tone: String(item.tone || 'note').toLowerCase(),
        title: String(item.title || ''),
        detail: String(item.detail || ''),
        penalty: Number(item.penalty || 0),
        student_count: Number(item.student_count || item.studentCount || 0),
      };
    })
    .filter(Boolean);
}

function candidatePrimaryReason(candidate) {
  const reason = candidateRankingReasons(candidate)[0];
  // The server's sentence is the title and the detail of its first reason.
  if (IS_AR && reason) return [reason.title, reason.detail].filter(Boolean).map(serverSaid).join(': ');
  if (candidate?.primary_reason) return serverSaid(String(candidate.primary_reason));
  if (reason) return candidateEvidenceText(reason);
  return candidateEvidenceText(candidatePrimaryEvidence(candidate));
}

function candidateReasonToneClass(reason) {
  const tone = String(reason?.tone || '').toLowerCase();
  if (tone === 'good' || tone === 'clean') return ' good';
  if (tone === 'critical' || tone === 'avoid') return ' muted';
  return '';
}

function candidateReasonChipsHtml(candidate, limit = 3) {
  const reasons = candidateRankingReasons(candidate).slice(0, limit);
  if (!reasons.length) return '';
  const label = reason => (reason.kind === 'quality' && reason.penalty
    ? `${serverSaid(reason.title)} ${repairCode(`+${Number(reason.penalty)}`)}`
    : serverSaid(reason.title || reason.kind));
  return `<div class="tws-repair-reasons">${reasons.map(reason => `<span class="tws-repair-chip${candidateReasonToneClass(reason)}">${safeHtml`${saidHtml(label(reason))}`}</span>`).join('')}</div>`;
}

function candidateHasEvidence(candidate, kinds) {
  const wanted = new Set(kinds);
  return candidateEvidenceList(candidate).some(e => wanted.has(e.kind));
}

function candidatePrimaryEvidence(candidate) {
  const rows = candidateEvidenceList(candidate);
  if (!rows.length) return null;
  const riskWeight = { critical: 0, warning: 1, note: 2 };
  const kindWeight = {
    cross_board_room: 0,
    room: 1,
    students: 2,
    cross_board_students: 3,
    instructor: 4,
    same_course: 5,
    note: 9,
  };
  return [...rows].sort((a, b) => {
    const aRisk = riskWeight[a.tone] ?? 3;
    const bRisk = riskWeight[b.tone] ?? 3;
    return aRisk - bRisk || (kindWeight[a.kind] ?? 8) - (kindWeight[b.kind] ?? 8);
  })[0];
}

function candidateSignalTags(candidate) {
  if (!candidate) return [];
  const rows = candidateEvidenceList(candidate);
  const tags = [];
  const add = value => {
    if (value && !tags.includes(value)) tags.push(value);
  };
  const studentCount = Number(candidate.student_affected_count || candidate.studentAffected || 0)
    || rows.reduce((sum, row) => sum + Number(row.student_count || 0), 0);
  const outcomeSignal = candidateOutcomeSignal(candidate);
  const qualitySignal = candidateQualitySignal(candidate);
  if (candidate.teacher_rule_blocked) add(TEACHER_RULE_KIND);
  if (outcomeSignal) add(outcomeSignal);
  if (qualitySignal) add(qualitySignal);
  if (candidateHasEvidence(candidate, ['cross_board_room', 'room'])) add(SPLIT_MOVE_WORDS.tagRoom);
  if (studentCount > 0) add(SPLIT_MOVE_WORDS.tagStudents(studentCount));
  if (candidateHasEvidence(candidate, ['instructor'])) add(SPLIT_MOVE_WORDS.tagInstructor);
  if (candidateHasEvidence(candidate, ['same_course'])) add(SPLIT_MOVE_WORDS.tagCourse);
  if (candidate.pair) add(candidate.pair.protected ? SPLIT_MOVE_WORDS.tagPair : SPLIT_MOVE_WORDS.tagBundle);
  if (!tags.length && (candidate.critical || candidate.critical_count)) add(SPLIT_MOVE_WORDS.tagIssues(candidate.critical || candidate.critical_count));
  if (!tags.length && (candidate.warning || candidate.warning_count)) add(SPLIT_MOVE_WORDS.tagWarnings(candidate.warning || candidate.warning_count));
  return tags;
}

function candidateGridBadge(candidate, tone) {
  if (!candidate) return '';
  const { mark } = SPLIT_MOVE_WORDS;
  const exact = candidateExactRepair(candidate);
  if (exact?.enabled) {
    const lost = Number(exact.existing_lost || 0);
    const recovered = Number(exact.blocked_recovered || 0);
    const unresolved = Number(exact.unresolved_blocked || 0);
    const moved = Number(exact.students_moved || 0);
    if (lost > 0) return mark.lost(lost);
    if (!candidateExactRepairSolved(candidate)) return mark.noSolve;
    if (recovered > 0) return mark.repair(recovered);
    if (unresolved > 0) return mark.unresolved(unresolved);
    if (moved > 0) return mark.move(moved);
    return mark.exact;
  }
  if (candidateHasDeepRepair(candidate)) {
    return String(candidate.status || '').toLowerCase() === 'rejected_before_solver' ? mark.reject : mark.noSolve;
  }
  if (slotAssistExactRepairLoading(candidate)) return mark.solving;
  const outcome = candidateOutcome(candidate);
  if (outcome) {
    if (tone === 'avoid' && candidateHasEvidence(candidate, ['instructor'])) return mark.instructor;
    if (tone === 'avoid' && candidateHasEvidence(candidate, ['same_course'])) return mark.course;
    if (tone === 'avoid' && candidateHasEvidence(candidate, ['cross_board_room', 'room'])) return mark.room;
    return tone === 'avoid' ? mark.check : tone === 'risky' ? mark.pending : mark.ready;
  }
  if (canBundleCandidate(candidate)) return mark.bundle;
  if (candidate?.pair?.protected?.length) return mark.pair;
  const savedStudents = Number(candidate.student_improvement || 0);
  if (savedStudents > 0) return mark.saved(savedStudents);
  if (tone === 'clean') return candidate.rank === 1 ? mark.best : mark.ok;
  if (candidateHasEvidence(candidate, ['cross_board_room', 'room'])) return mark.room;
  if (candidateHasEvidence(candidate, ['instructor'])) return mark.instructor;
  const students = Number(candidate.student_affected_count || candidate.studentAffected || 0);
  if (students || candidateHasEvidence(candidate, ['students', 'cross_board_students'])) return mark.students;
  if (tone === 'avoid') return mark.block;
  return mark.risk;
}

function renderSlotAssistSummary(pane, placement, candidates, opts = {}) {
  if (!pane || !placement) return;
  pane.querySelector('.tws-assist-summary')?.remove();
  const exactLoading = slotAssistExactRepairLoading();
  const actionable = candidates.filter(candidate => {
    const cell = slotCellForCandidate(S.slotAssist.paneIdx, candidate, candidate.kind || S.slotAssist.kind);
    return cell && !cell.classList.contains('filled');
  });
  const hasOutcome = !exactLoading && actionable.some(candidate => candidateExactRepair(candidate)?.enabled);
  const counts = actionable.reduce((acc, candidate) => {
    const tone = slotAssistTone(candidate);
    acc[tone] += 1;
    return acc;
  }, { clean: 0, risky: 0, avoid: 0 });
  const best = actionable.find(candidate => slotAssistTone(candidate) === 'clean') || actionable[0] || candidates[0];
  const bestText = exactLoading
    ? SPLIT_MOVE_WORDS.exactSlots(actionable.length)
    : (best ? SPLIT_MOVE_WORDS.when(best.day, best.start, best.end) : SPLIT_MOVE_WORDS.none);
  const detail = !exactLoading && best && canBundleCandidate(best)
    ? `+ ${SPLIT_MOVE_WORDS.name(placementShortLabel(best.pair.companion))}`
    : '';
  const summary = document.createElement('div');
  summary.className = `tws-assist-summary${exactLoading ? ' loading' : ''}`;
  summary.setAttribute('role', 'status');
  const { ribbon } = SPLIT_MOVE_WORDS;
  const cleanLabel = exactLoading ? ribbon.done : (hasOutcome ? ribbon.help : ribbon.ok);
  const riskyLabel = exactLoading ? ribbon.solving : (hasOutcome ? ribbon.neutral : ribbon.risk);
  const avoidLabel = exactLoading ? ribbon.rejected : (hasOutcome ? ribbon.worse : ribbon.block);
  const cleanCount = exactLoading ? 0 : counts.clean;
  const riskyCount = exactLoading ? actionable.length : counts.risky;
  const avoidCount = exactLoading ? 0 : counts.avoid;
  summary.innerHTML = `
    <div class="tws-assist-main">
      <b>${esc(placementShortLabel(placement))}</b>
      <span>${esc(bestText)}${detail ? ` · ${esc(detail)}` : ''}</span>
    </div>
    <div class="tws-assist-counts" aria-label="${esc(IS_AR ? 'ملخص النقلات' : 'Move summary')}">
      <span class="clean"><em>${esc(cleanLabel)}</em>${cleanCount}</span>
      <span class="risky"><em>${esc(riskyLabel)}</em>${riskyCount}</span>
      <span class="avoid"><em>${esc(avoidLabel)}</em>${avoidCount}</span>
    </div>
    <button type="button" class="tws-assist-clear" aria-label="${esc(IS_AR ? 'إلغاء التحديد' : 'Clear selection')}" title="${esc(IS_AR ? 'إلغاء التحديد' : 'Clear selection')}">×</button>
  `;
  summary.querySelector('.tws-assist-clear')?.addEventListener('click', (e) => {
    e.stopPropagation();
    clearPlacementSelection();
  });
  pane.querySelector('.pane-body')?.before(summary);
}

/* The section is called what the server calls the course's next one. An older
   server without that: the next number no placed section holds. */
function createPayloadFromBudgetRow(b, usedOverride = null) {
  const code = String(b?.course_code || '').trim().toUpperCase();
  const used = Number.isFinite(usedOverride) ? usedOverride : parseInt(b?.used_sections || '0', 10);
  const labels = new Set((b?.used_section_labels || []).map(label => String(label).toUpperCase()));
  let nextLabel = Number.isFinite(used) ? used + 1 : 1;
  while (labels.has(`S${nextLabel}`)) nextLabel++;
  return {
    type: 'create_planned',
    course_code: code,
    course_key: courseKeyOf(b) || code,
    course_name: b?.course_name || code,
    section_label: b?.next_section_labels?.[0] || `S${nextLabel}`,
    department: b?.department || '',
    credit_hours: b?.credit_hours || 0,
    max_per_section: b?.max_per_section || 40,
    total_students: b?.total_demand || 0,
    programme_term: b?.programme_term ?? null,
    planned_sections: b?.planned_sections || 0,
    used_sections: Number.isFinite(used) ? used : 0,
    requires_full_section_pattern: !!b?.requires_full_section_pattern,
    required_meetings_per_section: b?.required_meetings_per_section || 1,
  };
}

function createAssistLabel(payload) {
  return `${payload?.course_code || PAGE_WORDS.course} ${payload?.section_label || ''}`.trim();
}

function createAssistCandidateKey(candidate) {
  if (!candidate) return '';
  if (candidate.candidate_id) return `${candidate.paneIdx}:${candidate.candidate_id}`;
  return `${candidate.paneIdx}:${slotAssistKey(candidate.kind || 'lect', candidate.day, candidate.start)}`;
}

function createAssistTone(candidate) {
  const tone = candidate?.tone;
  if (tone === 'avoid' || tone === 'critical') return 'avoid';
  if (tone === 'risky' || tone === 'watch') return 'risky';
  if (candidate?.critical_count || candidate?.critical) return 'avoid';
  if (candidate?.warning_count || candidate?.warning || candidate?.student_affected_count) return 'risky';
  return 'clean';
}

function compareCreateAssistCandidates(a, b) {
  const at = createAssistTone(a);
  const bt = createAssistTone(b);
  const toneRank = { clean: 0, risky: 1, avoid: 2 };
  return (toneRank[at] || 0) - (toneRank[bt] || 0)
    || Number(a.score || 0) - Number(b.score || 0)
    || candidateQualityPenalty(a) - candidateQualityPenalty(b)
    || Number(a.paneIdx || 0) - Number(b.paneIdx || 0)
    || DAYS.indexOf(String(a.day || 'SUN')) - DAYS.indexOf(String(b.day || 'SUN'))
    || toMinutes(a.start) - toMinutes(b.start)
    || String(a.kind || '').localeCompare(String(b.kind || ''));
}

function createAssistDetail(candidate) {
  if (!candidate) return '';
  const reasonText = candidatePrimaryReason(candidate);
  const evidenceText = candidateEvidenceText(candidatePrimaryEvidence(candidate));
  const tags = candidateSignalTags(candidate).slice(0, 4);
  const affected = Number(candidate.student_affected_count || 0);
  const base = candidate.critical_count
    ? (reasonText || evidenceText || PAGE_WORDS.critical(candidate.critical_count))
    : candidate.warning_count
      ? (reasonText || evidenceText || PAGE_WORDS.warnings(candidate.warning_count))
      : affected
        ? (reasonText || PAGE_WORDS.affected(affected))
        : (reasonText || serverSaid('Clean target'));
  return [base, tags.length ? tags.join(PAGE_WORDS.comma) : ''].filter(Boolean).join(' | ');
}

function createAssistCandidateMeetings(candidate) {
  const rows = Array.isArray(candidate?.meetings) && candidate.meetings.length
    ? candidate.meetings
    : candidate
      ? [{ kind: candidate.kind || 'lect', day: candidate.day, start: candidate.start, end: candidate.end }]
      : [];
  return rows
    .map(row => ({
      kind: normaliseSlotKind(row.kind || candidate?.kind || 'lect'),
      day: String(row.day || '').toUpperCase(),
      start: String(row.start || row.start_time || ''),
      end: String(row.end || row.end_time || ''),
    }))
    .filter(row => row.day && row.start && row.end);
}

function createAssistTargetLabel(candidate) {
  if (!candidate) return '';
  const pane = POS_LABELS[Number(candidate.paneIdx || 0)] || `${IS_AR ? 'اللوحة' : 'Pane'} ${Number(candidate.paneIdx || 0) + 1}`;
  const board = SPLIT_MOVE_WORDS.evidence(candidate.boardLabel || S.panes[candidate.paneIdx]?.boardData?.board?.label || '');
  const meetings = createAssistCandidateMeetings(candidate);
  if (meetings.length > 1) {
    const pattern = meetings.map(m => PAGE_WORDS.at(m.day, m.start)).join(PAGE_WORDS.comma);
    return `${pane}${board ? ` - ${board}` : ''} - ${PAGE_WORDS.pattern} ${pattern}`;
  }
  // A meeting that names its room type (only a course set to a weekly shape
  // does: 2 × 100 min meets in a lecture room, in a 100-minute column of the
  // lab grid) is tagged by it; any other by its column's kind, as before.
  const lab = candidate.room_type ? candidate.room_type === 'lab' : normaliseSlotKind(candidate.kind) === 'lab';
  const kind = lab ? PAGE_WORDS.lab : PAGE_WORDS.slot;
  return `${pane}${board ? ` · ${board}` : ''} · ${kind} ${PAGE_WORDS.at(candidate.day, candidate.start)}`;
}

function createAssistTargetPanes(payload) {
  const visible = [];
  for (let i = 0; i < paneCount(); i += 1) {
    const pane = S.panes[i];
    if (!pane?.boardId || !pane.boardData) continue;
    visible.push({ idx: i, pane });
  }
  const term = payload?.programme_term == null ? '' : String(payload.programme_term);
  const matchingTerm = term
    ? visible.filter(item => String(item.pane.boardData?.board?.nominal_term || '') === term)
    : [];
  return matchingTerm.length ? matchingTerm : visible;
}

function renderCreateSectionSummary(targetPane, payload, highlighted, candidates = []) {
  if (!targetPane || !payload) return;
  targetPane.querySelector('.tws-create-assist-summary')?.remove();
  const sorted = (candidates || [])
    .filter(createAssistCandidateIsVisibleAndEmpty)
    .slice()
    .sort(compareCreateAssistCandidates);
  const counts = sorted.reduce((acc, candidate) => {
    acc[createAssistTone(candidate)] += 1;
    return acc;
  }, { clean: 0, risky: 0, avoid: 0 });
  const topTargets = sorted.slice(0, 6);
  const summary = document.createElement('div');
  summary.className = 'tws-assist-summary tws-create-assist-summary';
  summary.setAttribute('role', 'status');
  summary.innerHTML = `
    <div class="tws-assist-main">
      <b>${safeHtml`${saidHtml(repairCode(createAssistLabel(payload)))}`}</b>
      <span></span>
    </div>
    <div class="tws-assist-counts" aria-label="${esc(IS_AR ? 'ملخص وضع الشعبة' : 'Section placement summary')}">
      <span class="clean"><em>${IS_AR ? 'ضع' : 'Place'}</em>${highlighted}</span>
    </div>
    <button type="button" class="tws-assist-clear" aria-label="${esc(IS_AR ? 'إلغاء' : 'Clear placement mode')}" title="${esc(IS_AR ? 'إلغاء' : 'Clear placement mode')}">×</button>
  `;
  const targetText = S.createAssist.loading
    ? (IS_AR ? 'جارٍ البحث عن أفضل الخانات…' : 'Finding best target slots...')
    : topTargets.length
      ? PAGE_WORDS.rankedSlots(topTargets.length, counts.clean)
      : highlighted
        ? PAGE_WORDS.otherSlots(highlighted)
        : PAGE_WORDS.noSlots;
  const mainText = summary.querySelector('.tws-assist-main span');
  if (mainText) mainText.textContent = targetText;
  const countsBox = summary.querySelector('.tws-assist-counts');
  if (countsBox && topTargets.length) {
    countsBox.innerHTML = `
      <span class="clean"><em>${IS_AR ? 'سليمة' : 'Clean'}</em>${counts.clean}</span>
      <span class="risky"><em>${IS_AR ? 'مخاطرة' : 'Risk'}</em>${counts.risky}</span>
      <span class="avoid"><em>${IS_AR ? 'يُفضَّل تجنّبها' : 'Avoid'}</em>${counts.avoid}</span>
    `;
  }
  if (topTargets.length) {
    const targetsEl = document.createElement('div');
    targetsEl.className = 'tws-create-targets';
    targetsEl.innerHTML = topTargets.map((candidate, idx) => {
      const tone = createAssistTone(candidate);
      const key = createAssistCandidateKey(candidate);
      // An 'avoid' target keeps its tone and reasons but stays clickable: a
      // manual placement is allowed with its clash (owner ruling 2026-10-20).
      return `<button type="button" class="tws-create-target ${tone}" data-create-target-key="${esc(key)}" title="${esc(createAssistDetail(candidate))}">
        <span>${idx + 1}</span>${esc(createAssistTargetLabel(candidate))}
      </button>`;
    }).join('');
    summary.appendChild(targetsEl);
    targetsEl.querySelectorAll('.tws-create-target[data-create-target-key]').forEach(btn => {
      btn.addEventListener('click', async (e) => {
        e.preventDefault();
        e.stopPropagation();
        const candidate = S.createAssist.candidates.get(btn.dataset.createTargetKey || '');
        if (!candidate) return;
        btn.disabled = true;
        const created = await applyCreateAssistCandidate(candidate);
        // Nothing placed (refused, or no longer on the grid): the placing
        // goes on, so the target is offered again, unless the targets were
        // drawn anew meanwhile (this button is then gone).
        if (!created && btn.isConnected) btn.disabled = false;
      });
    });

    const best = topTargets.find(candidate => createAssistTone(candidate) !== 'avoid') || topTargets[0];
    const primaryReason = candidatePrimaryReason(best);
    const diagnostics = document.createElement('div');
    diagnostics.className = 'tws-create-diagnostics';
    diagnostics.innerHTML = `
      <div><b>${IS_AR ? 'لماذا هذه الخانة؟' : 'Why this target'}</b><span>${safeHtml`${saidHtml(primaryReason || createAssistDetail(best))}`}</span></div>
      ${candidateReasonChipsHtml(best, 4)}
    `;
    summary.appendChild(diagnostics);
  }
  summary.querySelector('.tws-assist-clear')?.addEventListener('click', (e) => {
    e.stopPropagation();
    clearCreateSectionAssist({ announce: true });
  });
  targetPane.querySelector('.pane-body')?.before(summary);
}

function paintCreateSectionTargets() {
  if (!S.createAssist.active || !S.createAssist.payload) return;
  const payload = S.createAssist.payload;
  clearCreateSectionAssistDecorations();
  const targets = createAssistTargetPanes(payload);
  S.createAssist.targetPaneIdxs = targets.map(item => item.idx);
  const label = repairCode(createAssistLabel(payload));
  let highlighted = 0;
  let firstPaneEl = null;
  const rankedCandidates = Array.from(S.createAssist.candidates.values()).sort(compareCreateAssistCandidates);
  targets.forEach(({ idx }) => {
    const pane = paneEl(idx);
    if (!pane) return;
    if (!firstPaneEl) firstPaneEl = pane;
    pane.classList.add('assist-active', 'create-assist-active');
    if (rankedCandidates.length || payload.requires_full_section_pattern) return;
    pane.querySelectorAll('.block-grid .cell').forEach(cell => {
      if (cell.classList.contains('filled')) return;
      if (paneHasPlacementAtSlot(idx, slotKindForCell(cell), cell.dataset.day, cell.dataset.start)) return;
      highlighted += 1;
      cell.dataset.createAssist = '1';
      cell.classList.add('assist-clean', 'assist-create');
      if (highlighted === 1) cell.classList.add('assist-best');
      cell.title = `${IS_AR ? 'ضع' : 'Place'} ${label} | ${SPLIT_MOVE_WORDS.when(cell.dataset.day, cell.dataset.start, cell.dataset.end)}`;
      if (highlighted <= 10) {
        const badge = document.createElement('span');
        badge.className = 'slot-assist-badge';
        badge.textContent = IS_AR ? 'ضع' : 'Place';
        cell.appendChild(badge);
      }
    });
  });
  if (rankedCandidates.length) {
    rankedCandidates.forEach(candidate => {
      const pane = paneEl(candidate.paneIdx);
      if (!pane) return;
      const cell = slotCellForCandidate(candidate.paneIdx, candidate, candidate.kind || 'lect');
      if (!cell || !createAssistCandidateIsVisibleAndEmpty(candidate)) return;
      cell.closest('.week-labs')?.classList.remove('collapsed');
      highlighted += 1;
      const tone = createAssistTone(candidate);
      const key = createAssistCandidateKey(candidate);
      cell.dataset.createAssist = '1';
      cell.dataset.createAssistKey = key;
      cell.classList.add('assist-create');
      if (tone === 'avoid') cell.classList.add('assist-avoid');
      else if (tone === 'risky') cell.classList.add('assist-risky');
      else cell.classList.add('assist-clean');
      if (highlighted === 1 && tone !== 'avoid') cell.classList.add('assist-best');
      if (candidateHasEvidence(candidate, ['students', 'cross_board_students'])) cell.classList.add('assist-student');
      if (candidateHasEvidence(candidate, ['instructor', 'same_course'])) cell.classList.add('assist-instructor');
      cell.title = `${IS_AR ? 'ضع' : 'Place'} ${label} | ${createAssistTargetLabel(candidate)} | ${createAssistDetail(candidate)}`;
      if (highlighted <= 12) {
        const badge = document.createElement('span');
        badge.className = 'slot-assist-badge';
        const meetingCount = createAssistCandidateMeetings(candidate).length;
        badge.textContent = meetingCount > 1 ? `1/${meetingCount}` : candidateGridBadge(candidate, tone);
        cell.appendChild(badge);
      }
      createAssistCandidateCells(candidate).slice(1).forEach((extraCell, meetingIdx) => {
        extraCell.dataset.createAssist = '1';
        extraCell.dataset.createAssistKey = key;
        extraCell.classList.add('assist-create');
        if (tone === 'avoid') extraCell.classList.add('assist-avoid');
        else if (tone === 'risky') extraCell.classList.add('assist-risky');
        else extraCell.classList.add('assist-clean');
        extraCell.title = cell.title;
        const badge = document.createElement('span');
        badge.className = 'slot-assist-badge';
        badge.textContent = `${meetingIdx + 2}/${createAssistCandidateMeetings(candidate).length}`;
        extraCell.appendChild(badge);
      });
    });
  }
  renderCreateSectionSummary(firstPaneEl, payload, highlighted, rankedCandidates);
  const key = payload.course_key || payload.course_code;
  if (key) {
    const escapedKey = window.CSS?.escape ? CSS.escape(key) : String(key).replace(/"/g, '\\"');
    document.querySelector(`.tws-sec-item[data-key="${escapedKey}"]`)?.classList.add('create-active');
  }
  const status = $('twsStatusHover');
  if (status) {
    status.textContent = highlighted
      ? `${IS_AR ? 'اختر خانة فارغة لوضع' : 'Click a highlighted empty slot to place'} ${label}`
      : `${label}: ${IS_AR ? PAGE_WORDS.noSlots : 'no empty target slots visible'}`;
    const best = rankedCandidates.find(candidate => {
      const cell = slotCellForCandidate(candidate.paneIdx, candidate, candidate.kind || 'lect');
      return cell && !cell.classList.contains('filled') && createAssistTone(candidate) !== 'avoid';
    });
    if (S.createAssist.loading) {
      status.textContent = `${IS_AR ? 'جاري حساب أفضل الأهداف' : 'Finding best targets for'} ${label}...`;
    } else if (best) {
      status.textContent = `${IS_AR ? 'أفضل هدف' : 'Best target'} ${label}: ${createAssistTargetLabel(best)} | ${createAssistDetail(best)}`;
    }
  }
}

function createAssistPreviewParams(payload) {
  const params = new URLSearchParams({
    course_code: payload.course_code || '',
    course_key: payload.course_key || payload.course_code || '',
    section_label: payload.section_label || 'S1',
    limit: '50',
  });
  if (payload.credit_hours) params.set('credit_hours', String(payload.credit_hours));
  if (payload.max_per_section) params.set('max_per_section', String(payload.max_per_section));
  if (payload.kind) params.set('kind', String(payload.kind));
  return params;
}

async function refreshCreateSectionCandidates(token) {
  if (!S.createAssist.active || !S.createAssist.payload) return;
  const payload = S.createAssist.payload;
  const targets = createAssistTargetPanes(payload);
  const params = createAssistPreviewParams(payload);
  const rows = [];
  const messages = [];
  await Promise.all(targets.map(async ({ idx, pane }) => {
    const boardId = pane.boardId;
    if (!boardId) return;
    const data = await api(`/ops/tw/boards/${boardId}/planned-slot-candidates/?${params.toString()}`, { _preview: `create-assist-${idx}` });
    if (!data) return;
    if (data.message && data.status !== 'ready') messages.push(serverSaid(data.message));
    (data.candidates || []).forEach(candidate => {
      rows.push({
        ...candidate,
        paneIdx: idx,
        boardId,
        boardLabel: data.board?.label || pane.boardData?.board?.label || '',
      });
    });
  }));
  if (!S.createAssist.active || token !== S.createAssist.requestToken) return;
  S.createAssist.loading = false;
  S.createAssist.candidates = new Map();
  rows.sort(compareCreateAssistCandidates).forEach(candidate => {
    S.createAssist.candidates.set(createAssistCandidateKey(candidate), candidate);
  });
  paintCreateSectionTargets();
  if (!rows.length && messages.length) notify.warning(messages[0]);
}

async function applyCreateAssistCandidate(candidate) {
  if (!candidate || !S.createAssist.active || !S.createAssist.payload) return null;
  const cell = slotCellForCandidate(candidate.paneIdx, candidate, candidate.kind || 'lect');
  // A target filled since it was offered is now a clash, which a manual
  // placement may keep; only a target off the visible grid is refused.
  if (!cell || !createAssistCandidateIsVisible(candidate)) {
    notify.warning(IS_AR ? 'اختر خانة ظاهرة' : 'Choose a visible slot');
    return null;
  }
  document.querySelectorAll('.tws-pane .cell.assist-preview').forEach(el => el.classList.remove('assist-preview'));
  createAssistCandidateCells(candidate).forEach(targetCell => targetCell.classList.add('assist-preview'));
  const data = await createPlannedPlacementFromCandidate(candidate, S.createAssist.payload);
  if (data) clearCreateSectionAssist();
  return data;
}

function beginCreateSectionAssist(payload) {
  if (globalThis.TimetableMeetingPolicy?.isEnglish(payload)) { chooseEnglishSplitCreate(payload); return true; }
  if (!payload?.course_code) return false;
  clearPlacementSelection({ announce: false });
  clearSlotAssist();
  S.createAssist.active = true;
  S.createAssist.payload = payload;
  S.createAssist.targetPaneIdxs = [];
  S.createAssist.candidates = new Map();
  S.createAssist.loading = true;
  const token = ++S.createAssist.requestToken;
  paintCreateSectionTargets();
  refreshCreateSectionCandidates(token);
  return true;
}

function splitSlotDetail(candidate) {
  if (!candidate) return '';
  const students = Number(candidate.student_affected_count || candidate.studentAffected || 0);
  const impact = candidateImpactSummary(candidate);
  const evidenceText = candidateEvidenceText(candidatePrimaryEvidence(candidate));
  const tags = candidateSignalTags(candidate);
  const signals = tags.length ? SPLIT_MOVE_WORDS.signals(tags) : '';
  const main = students
    ? `${SPLIT_MOVE_WORDS.affected(students)}${evidenceText ? ` | ${evidenceText}` : ''}`
    : candidate.critical
      ? (evidenceText || SPLIT_MOVE_WORDS.conflicts(candidate.critical))
      : candidate.warning
        ? (evidenceText || SPLIT_MOVE_WORDS.warnings(candidate.warning))
        : (candidate.studentAware ? SPLIT_MOVE_WORDS.affected(0) : SPLIT_MOVE_WORDS.noLocal);
  const mainWithImpact = [impact, main, signals].filter(Boolean).join(' | ');
  if (!candidate.pair) return mainWithImpact;
  if (candidate.pair.protected) {
    return `${mainWithImpact}${SPLIT_MOVE_WORDS.pairHeld(candidate.pair.protected)}`;
  }
  const pairStatus = candidate.pair.critical
    ? SPLIT_MOVE_WORDS.pairConflicts(candidate.pair.critical)
    : candidate.pair.warning
      ? SPLIT_MOVE_WORDS.pairWarnings(candidate.pair.warning)
      : SPLIT_MOVE_WORDS.pairClean;
  const beside = SPLIT_MOVE_WORDS.beside(candidate.pair.relation, candidate.pair.start, candidate.pair.end);
  return `${mainWithImpact}${SPLIT_MOVE_WORDS.pairAt(candidate.pair.companion.section || '', beside, pairStatus)}`;
}

function slotAssistTone(candidate) {
  const exact = candidateExactRepair(candidate);
  if (exact?.enabled) {
    if (Number(exact.existing_lost || 0) > 0) return 'avoid';
    if (!candidateExactRepairSolved(candidate)) return 'avoid';
    if (Number(exact.blocked_recovered || 0) > 0) return 'clean';
    if (Number(exact.requested_courses_recovered || 0) > 0) return 'clean';
    return 'risky';
  }
  if (candidateHasDeepRepair(candidate)) return 'avoid';
  if (slotAssistExactRepairLoading(candidate)) return 'risky';
  const outcome = candidateOutcome(candidate);
  if (outcome) {
    const clashDelta = Number(outcome.actual_clash_delta || 0);
    const unresolvedDelta = Number(outcome.unresolved_course_delta || 0);
    const blockedDelta = Number(outcome.blocked_students_delta || 0);
    const worsened = Number(outcome.worsened_student_count || 0);
    if (clashDelta > 0) return 'avoid';
    if (unresolvedDelta > 0 || blockedDelta > 0) return 'avoid';
    if (worsened > 0) return 'risky';
    if (clashDelta < 0 || unresolvedDelta < 0 || blockedDelta < 0) return 'clean';
  }
  if (candidateHasEvidence(candidate, ['instructor', 'same_course'])) return 'avoid';
  const outcomeTone = candidate?.student_outcome_tone;
  if (outcomeTone === 'worsens') return 'avoid';
  if (outcomeTone === 'improves') return 'clean';
  if (outcomeTone === 'stable') return 'risky';
  const tone = candidate?.tone;
  if (tone === 'avoid' || tone === 'critical') return 'avoid';
  if (tone === 'risky' || tone === 'watch') return 'risky';
  if (tone === 'clean' || tone === 'stable') return 'clean';
  if (candidate?.critical) return 'avoid';
  if (candidate?.warning) return 'risky';
  return 'clean';
}

function clearSlotAssistDecorations() {
  document.querySelectorAll('.tws-pane .cell[data-slot-assist-key], .tws-pane .cell[data-slot-assist-title], .tws-pane .cell.assist-clean, .tws-pane .cell.assist-risky, .tws-pane .cell.assist-avoid, .tws-pane .cell.assist-loading, .tws-pane .cell.assist-best, .tws-pane .cell.assist-preview, .tws-pane .cell.assist-room, .tws-pane .cell.assist-student, .tws-pane .cell.assist-instructor').forEach(cell => {
    cell.classList.remove('assist-clean', 'assist-risky', 'assist-avoid', 'assist-loading', 'assist-best', 'assist-preview', 'assist-room', 'assist-student', 'assist-instructor');
    delete cell.dataset.slotAssistKey;
    delete cell.dataset.slotAssistTitle;
    cell.removeAttribute('title');
    cell.querySelectorAll('.slot-assist-badge').forEach(el => el.remove());
  });
  document.querySelectorAll('.tws-pane.assist-active').forEach(pane => pane.classList.remove('assist-active'));
  document.querySelectorAll('.tws-assist-summary').forEach(el => el.remove());
}

function clearSlotAssist() {
  clearSlotAssistDecorations();
  abortPreview('slot-outcome');
  abortPreview('slot-analysis');
  abortPreview('move-best');
  S.slotAssist.active = false;
  S.slotAssist.paneIdx = null;
  S.slotAssist.placementId = null;
  S.slotAssist.kind = null;
  S.slotAssist.candidates = new Map();
  S.slotAssist.requestToken += 1;
  S.slotAssist.pendingMove = null;
  S.slotAssist.deepRepairRun = null;
  S.slotAssist.deepRepairLoading = false;
}

function clearCreateSectionAssistDecorations() {
  document.querySelectorAll('.tws-pane .cell[data-create-assist], .tws-pane .cell.assist-create').forEach(cell => {
    cell.classList.remove('assist-clean', 'assist-risky', 'assist-avoid', 'assist-best', 'assist-preview', 'assist-create', 'assist-student', 'assist-instructor');
    delete cell.dataset.createAssist;
    delete cell.dataset.createAssistKey;
    cell.removeAttribute('title');
    cell.querySelectorAll('.slot-assist-badge').forEach(el => el.remove());
  });
  document.querySelectorAll('.tws-pane.create-assist-active').forEach(pane => pane.classList.remove('assist-active', 'create-assist-active'));
  document.querySelectorAll('.tws-create-assist-summary').forEach(el => el.remove());
  document.querySelectorAll('.tws-sec-item.create-active').forEach(el => el.classList.remove('create-active'));
}

function clearCreateSectionAssist({ announce = false } = {}) {
  const wasActive = S.createAssist.active;
  for (const idx of S.createAssist.targetPaneIdxs) abortPreview(`create-assist-${idx}`);
  clearCreateSectionAssistDecorations();
  S.createAssist.active = false;
  S.createAssist.payload = null;
  S.createAssist.targetPaneIdxs = [];
  S.createAssist.candidates = new Map();
  S.createAssist.loading = false;
  S.createAssist.requestToken += 1;
  if (announce && wasActive) {
    const status = $('twsStatusHover');
    if (status) status.textContent = IS_AR ? 'تم إلغاء وضع الشعب' : 'Section placement mode cleared';
  }
  return wasActive;
}

/* The section being placed, started again from its course's budget row as
   read now (SB.budget), once the course's weekly meetings changed: the row
   says how many meetings a section needs and whether only a whole weekly
   pattern places it, and the targets are read again for the shape the
   course is taught in now (two 100-minute meetings, or its credit hours'
   pattern). A course no longer in the budget (or a budget that could not be
   read) ends the placing instead. */
function restartCreateSectionAssist() {
  if (!S.createAssist.active) return false;
  const key = S.createAssist.payload?.course_key;
  const row = key ? SB.budget.find(b => courseKeyOf(b) === key) : null;
  if (row) return beginCreateSectionAssist(createPayloadFromBudgetRow(row));
  clearCreateSectionAssist({ announce: true });
  return false;
}

function hasActivePlacementSelection() {
  return S.selectedPlacementId != null
    || !!document.querySelector('.tws-pane .cell.selected')
    || S.slotAssist.active
    || S.createAssist.active;
}

function clearPlacementSelection({ announce = true } = {}) {
  const hadSelection = hasActivePlacementSelection();
  document.querySelectorAll('.tws-pane .cell.selected').forEach(cell => cell.classList.remove('selected'));
  SPLIT_KEYS?.letGo();
  S.selectedPlacementId = null;
  S.selectedPaneIdx = null;
  clearSlotAssist();
  clearCreateSectionAssist();
  if (RP.open && RP.tab === 'selection') renderRpanel();
  if (announce && hadSelection) {
    const status = $('twsStatusHover');
    if (status) status.textContent = IS_AR ? 'تم إلغاء التحديد' : 'Selection cleared';
  }
  return hadSelection;
}

function showSlotAssistCellStatus(cell) {
  if (!S.slotAssist.active || !cell?.dataset.slotAssistKey) return;
  const candidate = S.slotAssist.candidates.get(cell.dataset.slotAssistKey);
  if (!candidate) return;
  $('twsStatusHover').textContent = SPLIT_MOVE_WORDS.slot(splitSlotLabel(candidate), SPLIT_MOVE_WORDS.when(candidate.day, candidate.start, candidate.end), splitSlotDetail(candidate));
}

function slotCellForCandidate(paneIdx, candidate, kind = null) {
  const pane = paneEl(paneIdx);
  if (!pane || !candidate) return null;
  const slotKind = normaliseSlotKind(kind || candidate.kind || S.slotAssist.kind || 'lect');
  const grid = slotKind === 'lab' ? '.lab-grid' : '.lect-grid';
  if (candidate.pattern_id || durationMinutes(candidate.start, candidate.end) === 180) {
    const english = pane.querySelector(`.english-grid .cell[data-day="${candidate.day}"][data-start="${candidate.start}"][data-end="${candidate.end}"]`);
    if (english) return english;
  }
  // In a student group's week an English class covers several rows.
  const over = slotKind === 'lab' ? null : pane.querySelector(`.week-grid .week-slot[data-day="${candidate.day}"][data-covers~="${candidate.start}"] .cell`);
  return over || pane.querySelector(`${grid} .cell[data-day="${candidate.day}"][data-start="${candidate.start}"]`)
    || pane.querySelector(`.block-grid .cell[data-day="${candidate.day}"][data-start="${candidate.start}"]`);
}

/* The cell a suggestion of the class selected is shown in. In a week a lab's is
   the row painted with it; one that only the lab times hold unfolds them. */
function shownCandidateCell(paneIdx, candidate, kind) {
  const key = slotAssistKey(kind, candidate.day, candidate.start);
  const cell = paneEl(paneIdx)?.querySelector(`.week-grid .cell[data-slot-assist-key="${key}"]`) || slotCellForCandidate(paneIdx, candidate, kind);
  cell?.closest('.week-labs')?.classList.remove('collapsed');
  return cell;
}

function createAssistCandidateCells(candidate) {
  if (!candidate) return [];
  return createAssistCandidateMeetings(candidate)
    .map(meeting => slotCellForCandidate(candidate.paneIdx, meeting, meeting.kind))
    .filter(Boolean);
}

function createAssistCandidateIsVisible(candidate) {
  if (candidate.paneIdx >= paneCount() || S.panes[candidate.paneIdx]?.boardId !== candidate.boardId) return false;
  const meetings = createAssistCandidateMeetings(candidate);
  return meetings.length > 0 && createAssistCandidateCells(candidate).length === meetings.length;
}

function createAssistCandidateIsVisibleAndEmpty(candidate) {
  return createAssistCandidateIsVisible(candidate)
    && createAssistCandidateCells(candidate).every(cell => !cell.classList.contains('filled'));
}

function slotKindForCell(cell) {
  return cell?.closest('.lab-grid') ? 'lab' : 'lect';
}

/* The candidate a cell stands for, by its key ('' for none). A week's rows are
   the lecture times: for a lab, the best of the lab times drawn in the row. */
function slotAssistCellKey(paneIdx, cell, placement) {
  const { day, start, end } = cell.dataset;
  if (S.slotAssist.kind !== 'lab' || !cell.closest('.week-grid')) return slotAssistKey(slotKindForCell(cell), day, start);
  const slots = boardLectureSlots(S.panes[paneIdx]?.boardData);
  const candidates = weekLabTimes(paneIdx, { start, end }, placement)
    .filter(slot => slots[window.TimetableGroupWeek.column(slots, slot.start, slot.end)]?.start === start)
    .map(slot => S.slotAssist.candidates.get(slotAssistKey('lab', day, slot.start)))
    .filter(Boolean);
  const best = candidates.sort(compareOutcomeCandidates)[0];
  return best ? slotAssistKey('lab', day, best.start) : '';
}

function paneHasPlacementAtSlot(paneIdx, kind, day, start) {
  const placements = S.panes[paneIdx]?.boardData?.placements || [];
  const slotKind = normaliseSlotKind(kind || 'lect');
  return placements.some(placement =>
    normaliseSlotKind(slotKindForPlacement(placement)) === slotKind
    && String(placement.day || '').toUpperCase() === String(day || '').toUpperCase()
    && String(columnStart(placement) || '') === String(start || '')
  );
}

/* The line at the foot while a time is tried for the class selected. */
function sayMovePreview(located, { day, start, end }, candidate) {
  const label = located ? SPLIT_MOVE_WORDS.name(placementShortLabel(located.placement)) : SPLIT_MOVE_WORDS.theClass;
  const pairText = canBundleCandidate(candidate)
    ? SPLIT_MOVE_WORDS.bundleWith(placementShortLabel(candidate.pair.companion), SPLIT_MOVE_WORDS.beside(candidate.pair.relation, candidate.pair.start, candidate.pair.end))
    : '';
  $('twsStatusHover').textContent = SPLIT_MOVE_WORDS.preview(label, SPLIT_MOVE_WORDS.when(day, start, end), splitSlotDetail(candidate), pairText);
}

function restorePendingMovePreview() {
  const pending = S.slotAssist.pendingMove;
  if (!pending || String(pending.placementId) !== String(S.slotAssist.placementId)) return;
  const key = slotAssistKey(S.slotAssist.kind, pending.day, pending.start);
  const cell = shownCandidateCell(pending.paneIdx, pending, S.slotAssist.kind);
  if (cell && !cell.classList.contains('filled')) {
    cell.classList.add('assist-preview');
    const candidate = S.slotAssist.candidates.get(key);
    const located = findPlacement(pending.placementId);
    if (candidate) sayMovePreview(located, pending, candidate);
  }
}

function paintSlotAssistCandidates(paneIdx, placement, candidates, opts = {}) {
  const pane = paneEl(paneIdx);
  pane?.classList.add('assist-active');
  const emptyRanked = new Map();
  let visibleBadgeRank = 0;
  candidates.forEach(candidate => {
    const kind = normaliseSlotKind(candidate.kind || S.slotAssist.kind);
    const key = slotAssistKey(kind, candidate.day, candidate.start);
    S.slotAssist.candidates.set(key, { ...candidate, kind });
    const cell = slotCellForCandidate(paneIdx, candidate, kind);
    if (!cell || cell.classList.contains('filled')) return;
    visibleBadgeRank += 1;
    emptyRanked.set(key, visibleBadgeRank);
  });
  let emptyHighlighted = 0;
  pane?.querySelectorAll('.block-grid .cell').forEach(cell => {
    const key = slotAssistCellKey(paneIdx, cell, placement);
    const candidate = S.slotAssist.candidates.get(key);
    if (!candidate) return;
    cell.dataset.slotAssistKey = key;
    cell.dataset.slotAssistTitle = splitSlotDetail(candidate);
    const exactLoading = slotAssistExactRepairLoading(candidate);
    const when = SPLIT_MOVE_WORDS.when(candidate.day, candidate.start, candidate.end);
    cell.title = exactLoading
      ? `${when} | ${SPLIT_MOVE_WORDS.exactIsRunning}`
      : `${when} | ${splitSlotLabel(candidate)} | ${splitSlotDetail(candidate)}`;
    const tone = slotAssistTone(candidate);
    if (tone === 'avoid') cell.classList.add('assist-avoid');
    else if (tone === 'risky') cell.classList.add('assist-risky');
    else cell.classList.add('assist-clean');
    if (exactLoading) cell.classList.add('assist-loading');
    if (candidateHasEvidence(candidate, ['cross_board_room', 'room'])) cell.classList.add('assist-room');
    if (Number(candidate.student_affected_count || candidate.studentAffected || 0) > 0 || candidateHasEvidence(candidate, ['students', 'cross_board_students'])) cell.classList.add('assist-student');
    if (candidateHasEvidence(candidate, ['instructor'])) cell.classList.add('assist-instructor');
    if (!exactLoading && candidate.rank === 1 && !cell.classList.contains('filled')) cell.classList.add('assist-best');
    const badgeRank = emptyRanked.get(key) || 0;
    if (!cell.classList.contains('filled') && badgeRank > 0) {
      emptyHighlighted += 1;
      const badge = document.createElement('span');
      badge.className = 'slot-assist-badge';
      badge.textContent = candidateGridBadge(candidate, tone);
      cell.appendChild(badge);
    }
  });
  renderSlotAssistSummary(pane, placement, candidates, opts);
  const actionable = candidates.filter(c => {
    const cell = slotCellForCandidate(paneIdx, c, c.kind || S.slotAssist.kind);
    return cell && !cell.classList.contains('filled');
  });
  const statRows = actionable.length ? actionable : candidates;
  const clean = statRows.filter(c => slotAssistTone(c) === 'clean').length;
  const affected = candidates.reduce((sum, c) => sum + Number(c.student_affected_count || c.studentAffected || 0), 0);
  const deepRows = candidates.filter(candidateHasDeepRepair);
  const exactRows = deepRows.filter(c => candidateExactRepair(c)?.enabled);
  const outcomeRows = candidates.filter(c => candidateOutcome(c));
  const helps = deepRows.length
    ? exactRows.filter(c => Number(candidateExactRepair(c)?.blocked_recovered || 0) > 0).length
    : outcomeRows.filter(c => c.student_outcome_tone === 'improves').length;
  const worsens = deepRows.length
    ? deepRows.filter(c => Number(candidateExactRepair(c)?.existing_lost || 0) > 0 || !candidateExactRepairSolved(c)).length
    : outcomeRows.filter(c => c.student_outcome_tone === 'worsens').length;
  const bestSafe = actionable.find(candidateIsValidatedSafe);
  const best = bestSafe
    || actionable.find(candidate => slotAssistTone(candidate) === 'clean')
    || actionable.find(candidate => slotAssistTone(candidate) === 'risky')
    || actionable[0]
    || candidates[0];
  const bestText = best ? SPLIT_MOVE_WORDS.bestTime(SPLIT_MOVE_WORDS.when(best.day, best.start, best.end), bestSafe) : SPLIT_MOVE_WORDS.none;
  const pairText = best?.pair ? SPLIT_MOVE_WORDS.withPair(best.pair.companion.section || '', SPLIT_MOVE_WORDS.beside(best.pair.relation, best.pair.start, best.pair.end)) : '';
  const exactLoading = slotAssistExactRepairLoading();
  const source = exactLoading
    ? SPLIT_MOVE_WORDS.exactOn(actionable.length)
    : deepRows.length
    ? SPLIT_MOVE_WORDS.exactFound(helps, worsens)
    : outcomeRows.length
    ? ''
    : (opts.studentAware ? SPLIT_MOVE_WORDS.pressure(affected) : '');
  const actionText = emptyHighlighted
    ? (exactLoading
      ? SPLIT_MOVE_WORDS.waitExact
      : exactRows.length
      ? SPLIT_MOVE_WORDS.pickExact
      : (opts.sticky ? SPLIT_MOVE_WORDS.pick : SPLIT_MOVE_WORDS.dropOn))
    : SPLIT_MOVE_WORDS.noSlots;
  const held = SPLIT_MOVE_WORDS[opts.sticky ? 'selected' : 'dragging'](placementShortLabel(placement));
  const statusLead = exactLoading
    ? `${held} | ${SPLIT_MOVE_WORDS.solving}`
    : `${held} | ${SPLIT_MOVE_WORDS.counted(clean, bestText)}${pairText}`;
  $('twsStatusHover').textContent = `${statusLead}${source} | ${actionText}`;
  restorePendingMovePreview();
}

function normaliseStudentAwareCandidate(row) {
  return {
    ...row,
    studentAware: true,
    critical: Number(row.critical_count || 0),
    warning: Number(row.warning_count || 0),
    studentAffected: Number(row.student_affected_count || 0),
  };
}

function studentOutcomeCandidatePayload(candidates) {
  return candidates.slice(0, 60).map(candidate => {
    const row = {
      kind: candidate.kind || S.slotAssist.kind,
      day: candidate.day,
      start: candidate.start,
      end: candidate.end,
    };
    if (canBundleCandidate(candidate)) {
      row.pair = {
        placement_id: candidate.pair.companion.id,
        day: candidate.day,
        start: candidate.pair.start,
        end: candidate.pair.end,
      };
    }
    return row;
  });
}

function moveOutcomeCandidatePayload(candidate, placement) {
  const row = {
    kind: candidate.kind || slotKindForPlacement(placement),
    day: candidate.day,
    start: candidate.start,
    end: candidate.end,
  };
  if (canBundleCandidate(candidate)) {
    row.pair = {
      placement_id: candidate.pair.companion.id,
      day: candidate.day,
      start: candidate.pair.start,
      end: candidate.pair.end,
    };
  }
  return row;
}

/* What moving a class to each of its empty times does to the students, for a move that one
   press applies: candidateIsValidatedSafe accepts none without it. It moves this class alone.
   By hand a second section of the course can move along, to stay beside it, but the exact
   analysis cannot judge such a pair. One read has all the times, the blocked ones too, for
   they can be opened while the answer is kept. Not asked, so nothing is offered: on a
   timetable that cannot be changed, and for an English class (the read moves one of its
   meetings, a move all of them). `failed`: why there is no answer. */
async function readMovesToOffer({ paneIdx, placement }) {
  const times = splitReadOnly() || globalThis.TimetableMeetingPolicy?.isEnglish(placement) ? []
    : buildSplitSlotCandidates(paneIdx, placement).filter(c => moveTargetIsEmpty(paneIdx, placement, c));
  if (!times.length) return { candidates: [] };
  let failed = '';
  const data = await api(`/ops/tw/placements/${placement.id}/student-outcome-candidates/`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ candidates: times.map(c => moveOutcomeCandidatePayload({ ...c, pair: null }, placement)) }),
    _preview: true,
  }, why => { failed = why; });
  if (data?.student_outcome_available === false) failed = PAGE_WORDS.noStudents;
  return data && !failed ? data : { candidates: [], failed };
}

/* The queue and the guided fix ask for the same classes, and one after the other: a class is
   read once until the timetable changes (that empties the cache), also while its answer is on
   its way. Only after a failure it is asked for again. */
function movesToOffer(located) {
  const { cache, unread } = RP.fixQueue, { id } = located.placement;
  cache[id] ||= readMovesToOffer(located).then(data => {
    if (data.failed) {
      delete cache[id];
      unread[id] = (unread[id] || 0) + 1;
    }
    return data;
  });
  return cache[id];
}

/* The best seating before and after the previewed move (the Move preview):
   the student-outcome read with ?best=1 for this one move, its bundled
   meeting too (what applying it moves). The server proves the counts by an
   exact count within one budget; they are shown only, so nothing ranks,
   tones or applies a move by them. `pending.best`: {state: 'loading'}, then
   {state: 'ready', before, after} or {state: 'failed'} (no answer: the line
   goes). */
const MOVE_BEST_WHY = {
  too_large: IS_AR ? 'طرق التوزيع أكثر من أن تُفحص' : 'too many ways to seat the students to check',
  out_of_time: IS_AR ? 'لم يُثبت في الوقت المتاح' : 'not proven in the time allowed',
  assessment_failed: IS_AR ? 'تعذّر الحساب الدقيق' : 'the exact count failed',
};

async function loadPendingMoveBest(pending, placement, candidate) {
  if (!pending || !placement || !candidate) return;
  pending.best = { state: 'loading' };
  let best = null;
  try {
    const payload = moveOutcomeCandidatePayload(candidate, placement);
    const data = await api(`/ops/tw/placements/${pending.placementId}/student-outcome-candidates/?best=1`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ candidates: [payload] }),
      _preview: { kind: 'move-best' }, _quiet: true,
    });
    // The server answers every candidate it has when it reads none of these.
    const row = (data?.candidates || []).find(item => item.day === payload.day && item.start === payload.start);
    best = row?.student_outcome?.best || null;
  } catch {
    best = null;
  }
  // Another move previewed since, or none: the answer is not this one's.
  if (S.slotAssist.pendingMove !== pending) return;
  pending.best = best?.before && best?.after
    ? { state: 'ready', before: best.before, after: best.after }
    : { state: 'failed' };
  if (RP.open && RP.tab === 'selection') renderRpanel();
}

/* The Move preview's best seating line, {text, title}, or null for none:
   each count the best seating leaves unseated, now -> after the move (the
   rows above 0 in either), or why it is unknown. */
function moveBestLine(best) {
  const lead = IS_AR ? 'أفضل توزيع' : 'Best seating';
  if (best?.state === 'loading') return { text: `${lead}: ${IS_AR ? 'جارٍ الحساب…' : 'counting…'}`, title: '' };
  if (best?.state !== 'ready') return null;
  const { before, after } = best;
  if (!before.assessed || !after.assessed) {
    const why = MOVE_BEST_WHY[(after.assessed ? before : after).reason] || (IS_AR ? 'لم يُثبت' : 'not proven');
    return { text: `${lead}: ${IS_AR ? 'غير معروف' : 'unknown'} (${why})`, title: '' };
  }
  const tiered = before.layout === 'tiered';
  const order = !tiered ? '' : IS_AR ? ' (المعرضون للخطر أولاً، ثم الأساسية، ثم المرنة)' : ' (at-risk first, then required, then flexible)';
  const title = IS_AR
    ? `أفضل توزيع للطلاب على هذه الشعب والأوقات، مُثبت بحساب دقيق${order}: ما يتركه بلا مقعد الآن، ثم بعد هذا النقل.`
    : `The best seating of the students into these sections and times, proven by an exact count${order}: what it leaves unseated now, then after this move.`;
  const rows = tiered
    ? [['high_risk', IS_AR ? 'المعرضون للخطر' : 'at-risk'], ['required', IS_AR ? 'الأساسية' : 'required'], ['flexible', IS_AR ? 'المرنة' : 'flexible']]
    : [['total', '']];
  // An arrow that points from the count now to the count after, in either direction of text.
  const arrow = IS_AR ? '←' : '→';
  const shown = rows.filter(([key]) => Number(before[key]) > 0 || Number(after[key]) > 0)
    .map(([key, label]) => `${label ? `${label} ` : ''}${Number(before[key]).toLocaleString('en-US')} ${arrow} ${Number(after[key]).toLocaleString('en-US')}`);
  if (!shown.length) {
    return { text: `${lead}: ${IS_AR ? 'كل الطلبات لها مقاعد، الآن وبعد هذا النقل' : 'every request seated, now and after this move'}`, title };
  }
  return { text: `${IS_AR ? 'بلا مقعد في أفضل توزيع' : 'Unseated in the best seating'}: ${shown.join(' · ')}`, title };
}

async function refreshStudentAwareSlotAssist(placementId, token, opts = {}) {
  const localCandidates = Array.from(S.slotAssist.candidates.values());
  const data = await api(`/ops/tw/placements/${placementId}/student-outcome-candidates/`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ candidates: studentOutcomeCandidatePayload(localCandidates) }),
    _preview: { kind: 'slot-outcome', debounce: true },
  });
  if (!data || !S.slotAssist.active || token !== S.slotAssist.requestToken) return;
  if (String(S.slotAssist.placementId) !== String(placementId)) return;
  const located = findPlacement(placementId);
  if (!located) return;
  const placement = located.placement;
  const rows = (data.candidates || []).map(normaliseStudentAwareCandidate);
  if (!rows.length) return;
  rows.forEach(row => {
    const key = slotAssistKey(row.kind || S.slotAssist.kind, row.day, row.start);
    const existing = S.slotAssist.candidates.get(key) || {};
    const pair = row.pair && existing.pair
      ? { ...existing.pair, ...row.pair, companion: existing.pair.companion || row.pair.companion }
      : (row.pair || existing.pair);
    S.slotAssist.candidates.set(key, { ...existing, ...row, pair });
  });
  clearSlotAssistDecorations();
  const candidates = Array.from(S.slotAssist.candidates.values())
    .sort(compareOutcomeCandidates);
  paintSlotAssistCandidates(S.slotAssist.paneIdx, placement, candidates, { ...opts, studentAware: true });
}

function normaliseDeepRepairCandidate(row, runId) {
  const metrics = row?.metrics || {};
  return {
    deepRepair: true,
    deepRepairRunId: runId || '',
    deepRepairCandidateId: row?.candidate_id || '',
    day: row?.day || '',
    start: row?.start_time || row?.start || '',
    end: row?.end_time || row?.end || '',
    room: row?.room || '',
    status: row?.status || '',
    solver_status: row?.solver_status || '',
    score_rank: row?.score_rank || null,
    metrics,
    exact_repair: metrics.exact_repair || {},
    decision: row?.decision || {},
    preflight: row?.preflight || {},
    student_change_count: row?.student_change_count || 0,
    explanation: row?.explanation || {},
    badge: row?.badge || '',
  };
}

/* For beginSlotAssist: the analysis judges the move of this one meeting, whatever the tab
   Repair is set to. That is what one press moves in the guided fix and the queue of moves. */
const ONE_MEETING = { sticky: true, moveScope: 'single_session' };

/* The server takes one such question at a time, and keeps the answer until the timetable
   changes. `times`: how many the class has. */
function askExactAnalysis(placementId, times, moveScope, options, onError) {
  return api('/ops/tw/repair/analyse/', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      placement_id: placementId,
      blocked_student_ids: [],
      blocked_requests: [],
      mode: 'conservative',
      move_scope: moveScope,
      // These are the class's own times: "Lectures only" does not move a lab.
      selected_moves: true,
      active_plan_filter: activePlanFilter(),
      limits: {
        max_candidates: Math.min(80, Math.max(1, times)),
        max_solver_seconds: 5,
        max_total_solver_seconds: 45,
      },
    }),
    ...options,
  }, onError);
}

async function refreshDeepRepairSlotAssist(placementId, token, opts = {}) {
  const localCandidates = Array.from(S.slotAssist.candidates.values());
  if (!localCandidates.length) return;
  S.slotAssist.deepRepairLoading = true;
  const moveScope = opts.moveScope || RP.repair.moveScope;
  const { exact } = RP.fixQueue;
  let data = null;
  try {
    // A selection is analysed only once the clicking stops.
    data = await askExactAnalysis(placementId, localCandidates.length, moveScope, { _preview: { kind: 'slot-analysis', debounce: true } });
  } catch {
    data = null;
  }
  if (data && moveScope === ONE_MEETING.moveScope) keepExactVerdicts(exact, placementId, data);
  // One given up for another class says nothing of that one's.
  if (token === S.slotAssist.requestToken) S.slotAssist.deepRepairLoading = false;
  if (!data || !S.slotAssist.active || token !== S.slotAssist.requestToken || String(S.slotAssist.placementId) !== String(placementId)) {
    if (S.slotAssist.active && token === S.slotAssist.requestToken && String(S.slotAssist.placementId) === String(placementId)) {
      const retryLocated = findPlacement(placementId);
      if (retryLocated) {
        clearSlotAssistDecorations();
        const pendingCandidates = Array.from(S.slotAssist.candidates.values()).sort(compareOutcomeCandidates);
        paintSlotAssistCandidates(S.slotAssist.paneIdx, retryLocated.placement, pendingCandidates, opts);
      }
    }
    return;
  }
  const located = findPlacement(placementId);
  if (!located) return;
  S.slotAssist.deepRepairRun = data;
  const runId = data?.run?.id || '';
  const rank = candidate => Number(candidate.score_rank || 999999);
  (data.candidates || []).forEach(row => {
    const deep = normaliseDeepRepairCandidate(row, runId);
    if (!deep.day || !deep.start) return;
    const key = slotAssistKey(deep.kind || S.slotAssist.kind, deep.day, deep.start);
    const existing = S.slotAssist.candidates.get(key) || {};
    // "Lectures only" has an option for each set of days: a time holds its best.
    if (existing.deepRepair && rank(existing) <= rank(deep)) return;
    S.slotAssist.candidates.set(key, { ...existing, ...deep, kind: existing.kind || S.slotAssist.kind });
  });
  clearSlotAssistDecorations();
  const candidates = Array.from(S.slotAssist.candidates.values()).sort(compareOutcomeCandidates);
  paintSlotAssistCandidates(S.slotAssist.paneIdx, located.placement, candidates, {
    ...opts,
    studentAware: true,
    deepRepair: true,
  });
}

function beginSlotAssist(paneIdx, placementId, opts = {}) {
  // The other times of a lesson are for whoever may move it.
  if (splitViewOnly()) return;
  clearCreateSectionAssist();
  const located = findPlacement(placementId);
  if (!located) return;
  const placement = located.placement;
  const sourcePaneIdx = Number.isFinite(paneIdx) ? paneIdx : located.paneIdx;
  const candidates = buildSplitSlotCandidates(sourcePaneIdx, placement);
  clearSlotAssistDecorations();
  S.slotAssist.active = true;
  S.slotAssist.paneIdx = sourcePaneIdx;
  S.slotAssist.placementId = placementId;
  S.slotAssist.kind = slotKindForPlacement(placement);
  S.slotAssist.requestToken += 1;
  // A new slot assist has no move previewed: the old one's best seating stops counting.
  abortPreview('move-best');
  S.slotAssist.pendingMove = null;
  S.slotAssist.deepRepairRun = null;
  S.slotAssist.deepRepairLoading = !!opts.sticky && candidates.length > 0;
  const token = S.slotAssist.requestToken;
  S.slotAssist.candidates = new Map(candidates.map(c => [slotAssistKey(c.kind, c.day, c.start), c]));
  paintSlotAssistCandidates(sourcePaneIdx, placement, candidates, opts);
  if (!opts.sticky) refreshStudentAwareSlotAssist(placementId, token, opts);
  if (opts.sticky) {
    S.slotAssist.analysis = refreshDeepRepairSlotAssist(placementId, token, opts).then(() => {
      syncFixQueueApply();
      const { resolver } = RP.builder;
      if (resolver?.status !== 'ready') return;
      if (resolver.mode === 'time' && exactVerdictAgainst(resolver.placement, resolver.candidate)) replaceGuidedMove();
      // A guided fix on the screen has waited for it (guidedResolverHtml).
      else if (document.querySelector('.tws-guided-resolver.loading')) renderRpanel();
    });
  }
  syncFixQueueApply();
}

/* While a class is being analysed no time counts as safe (candidateIsValidatedSafe),
   so whatever looks for a safe one waits: until the newest analysis is back, also
   when it failed or was given up. */
async function slotAnalysisBack() {
  for (let last = null; last !== S.slotAssist.analysis;) {
    last = S.slotAssist.analysis;
    await last;
  }
}

function applySlotDragHint(cell) {
  if (S.slotAssist.active && cell?.dataset.slotAssistKey) {
    const candidate = S.slotAssist.candidates.get(cell.dataset.slotAssistKey);
    const tone = slotAssistTone(candidate);
    if (tone === 'avoid') cell.classList.add('drop-critical');
    else if (tone === 'risky') cell.classList.add('drop-warning');
    else cell.classList.add('drop-valid');
    showSlotAssistCellStatus(cell);
    return;
  }
  if (cell.classList.contains('filled')) cell.classList.add('drop-warning');
  else cell.classList.add('drop-valid');
}

/* A pane's groups: the board's programme lanes (the board's programmes in
   order, then Shared, then sections no sort has seen), or one group per
   section label. Each group knows its term sections. */
function groupPlacements(placements, boardId = null) {
  const lanes = splitBoardLanes(boardId);
  if (lanes) {
    const latest = S.lanes?.latest?.[String(boardId)]?.sections || {};
    const by = new Map();
    placements.forEach(p => {
      const id = String(p.term_section_id);
      const lane = lanes.sections?.[id]?.lane || latest[id]?.lane || SPLIT_UNSORTED;
      if (!by.has(lane)) by.set(lane, []);
      by.get(lane).push(p);
    });
    const known = [...(lanes.programmes || []), SPLIT_SHARED, SPLIT_UNSORTED];
    const extra = [...by.keys()].filter(lane => !known.includes(lane)).sort(splitCompareProgrammes);
    return [...(lanes.programmes || []), ...extra, SPLIT_SHARED, SPLIT_UNSORTED]
      .filter(lane => by.has(lane))
      .map(lane => ({ id: lane, lane: true, placements: by.get(lane), ids: new Set(by.get(lane).map(p => p.term_section_id)) }));
  }
  const bySec = {};
  placements.forEach(p => {
    const sec = p.section || 'S1';
    if (!bySec[sec]) bySec[sec] = [];
    bySec[sec].push(p);
  });
  return Object.keys(bySec).sort().map(sec => ({ id: sec, lane: false, placements: bySec[sec], ids: new Set(bySec[sec].map(p => p.term_section_id)) }));
}

/* ── Scenario loading ── */
function persistWorkspaceScenario(scenarioId, boardId = null) {
  const url = new URL(window.location.href);
  if (scenarioId) url.searchParams.set('scenario', String(scenarioId));
  else url.searchParams.delete('scenario');
  if (scenarioId && boardId) url.searchParams.set('board', String(boardId));
  else url.searchParams.delete('board');
  const state = { ...window.history.state };
  if (COPY_ACTIVITY.copiedScenarioId) state.timetableCopiedScenario = COPY_ACTIVITY.copiedScenarioId;
  window.history.replaceState(state, '', url.pathname + url.search + url.hash);
}
async function loadScenarios(preferredScenarioId = null) {
  if (COPY_ACTIVITY.pending) return;
  COPY_ACTIVITY.loading++;
  syncCopyScenarioControl();
  try { await loadSplitScenarios(preferredScenarioId); }
  finally { COPY_ACTIVITY.loading--; syncCopyScenarioControl(); }
}

let splitScenarioRevision = 0;
let boardSummaryRevision = 0;

async function loadSplitScenarios(preferredScenarioId = null) {
  const revision = ++splitScenarioRevision;
  const requested = preferredScenarioId || S.scenarioId || INITIAL_SCENARIO || '';
  const qs = (DEFAULT_YEAR && DEFAULT_TERM)
    ? `?year=${DEFAULT_YEAR}&term=${DEFAULT_TERM}`
    : '';
  let reason = '';
  const data = await api(`/ops/tw/scenarios/${qs}`, {}, message => { reason = message; });
  if (revision !== splitScenarioRevision) return;
  if (!data) {
    showSplitLoadFailure(IS_AR ? 'تعذّر تحميل السيناريوهات.' : 'The scenarios could not be loaded.', reason,
      () => loadScenarios(preferredScenarioId));
    return;
  }
  S.scenarios = data.scenarios || [];
  // Direct links and newly-created scenarios can belong to another term.
  // Resolve the requested scenario before selecting a default list entry.
  if (requested && !S.scenarios.some(scenario => String(scenario.id) === String(requested))) {
    // A scenario that is gone (404) is not asked for again.
    const detail = await api(`/ops/tw/scenarios/${encodeURIComponent(requested)}/`, {},
      (message, _body, status) => { if (status !== 404) reason = message; });
    if (revision !== splitScenarioRevision) return;
    if (detail?.scenario) {
      const scope = new URLSearchParams({ year: detail.scenario.academic_year, term: detail.scenario.term });
      const scoped = await api(`/ops/tw/scenarios/?${scope}`);
      if (revision !== splitScenarioRevision) return;
      S.scenarios = scoped?.scenarios || [detail.scenario];
      if (!S.scenarios.some(scenario => String(scenario.id) === String(requested))) S.scenarios.unshift(detail.scenario);
    } else {
      notify.warning(IS_AR ? 'تعذر فتح السيناريو المحدد.' : 'The requested scenario could not be opened.');
    }
  }
  const sel = $('twsScenario');
  sel.innerHTML = `<option value="">${T.selectScenario}</option>`;
  S.scenarios.forEach(s => {
    const opt = document.createElement('option');
    const text = `${s.name} (${serverSaid(s.status)})`;
    opt.value = s.id; opt.textContent = globalThis.TimetableAccess?.optionText(s, text) || text;
    sel.appendChild(opt);
  });
  const want = requested
    ? (S.scenarios.some(scenario => String(scenario.id) === String(requested)) ? String(requested) : '')
    : String(S.scenarios.find(scenario => !scenario.part_url)?.id || '');
  if (want) {
    sel.value = want;
    await onScenarioChange();
  } else if (requested) {
    sel.value = '';
    await onScenarioChange();
    if (reason) showSplitLoadFailure(IS_AR ? 'تعذر فتح السيناريو المحدد.' : 'The requested scenario could not be opened.', reason,
      () => loadScenarios(requested));
  } else {
    // This term has none: a failure the panes still say is over.
    for (let i = 0; i < paneCount(); i++) renderPaneEmpty(i);
  }
}

async function onScenarioChange(copyToken = null) {
  if (COPY_ACTIVITY.writes || (COPY_ACTIVITY.pending && copyToken !== COPY_ACTIVITY.pending)) {
    $('twsScenario').value = String(S.scenarioId || '');
    return false;
  }
  if (globalThis.TimetableAccess?.openPart(S.scenarios, $('twsScenario').value)) return false;
  COPY_ACTIVITY.loading++;
  syncCopyScenarioControl();
  try {
    const loaded = await loadSplitScenario();
    if (loaded) persistWorkspaceScenario(S.scenarioId, S.panes[0].boardId);
    return loaded;
  }
  finally { COPY_ACTIVITY.loading--; syncCopyScenarioControl(); }
}

async function loadSplitScenario() {
  const revision = ++splitScenarioRevision;
  // Undo/redo stacks are scoped to a scenario's placements; carrying them
  // across scenarios would let an undo mutate a different scenario's data.
  S.undoStack = [];
  S.redoStack = [];
  updateUndoRedoButtons();
  clearPlacementSelection({ announce: false });
  // Every cached structure belongs to the previous scenario and would
  // paint stale data if left in place — invalidate before loading new.
  RP.capacity = {};
  RP.studentBlockers = {
    token: RP.studentBlockers.token + 1,
    scenarioId: null,
    data: null,
    activeCourse: null,
  };
  if ($('twsRpCountStudents')) $('twsRpCountStudents').textContent = '0';
  RP.fixQueue.cache = {};
  RP.fixQueue.unread = {};
  RP.fixQueue.items = [];
  forgetExactVerdicts();
  keepUnjudgedMove(null);
  RP.fixQueue.token += 1;
  RP.builder.token += 1;
  RP.builder.resolverToken += 1;
  RP.builder.readiness = null;
  RP.builder.actions = [];
  RP.builder.activeAction = null;
  RP.builder.resolver = null;
  RP.builder.roomCache = {};
  RP.builder.studentCache = {};
  RP.globalRepair.plan = null;
  RP.globalRepair.busy = false;
  RP.globalRepair.token += 1;
  SB.budget = [];
  SB.budgetFor = null;
  SB.budgetReads += 1;
  // The weekly-meetings line said the previous scenario's courses, and its
  // "Use programme defaults" would act on whatever scenario is current when
  // clicked: drawn empty now, before anything of the next one is read (and
  // when no scenario is chosen).
  renderSplitMeetingSummary();
  SB.search = '';
  S.search = '';
  resetPlanLens();
  const search = $('twsSectionSearch'); if (search) search.value = '';
  const canvasSearch = $('twsSearch'); if (canvasSearch) canvasSearch.value = '';
  // If a drawer is open it's pointing at a now-invalid placement id.
  if (typeof DRAWER !== 'undefined' && DRAWER.placementId != null) closeDrawer();

  const sid = $('twsScenario').value;
  if (!sid || sid !== String(S.scenarioId)) clearLoadedSplitScenario();
  if (!sid) return false;
  let reason = '';
  const data = await api(`/ops/tw/scenarios/${sid}/`, {}, message => { reason = message; });
  if (revision !== splitScenarioRevision) return false;
  const bdata = data?.scenario && await api(`/ops/tw/boards/?scenario_id=${sid}`, {}, message => { reason = message; });
  if (revision !== splitScenarioRevision) return false;
  if (!Array.isArray(bdata?.boards)) {
    if (!S.scenarioId) $('twsScenario').value = '';
    showSplitLoadFailure(IS_AR ? 'تعذّر فتح هذا السيناريو.' : 'This scenario could not be opened.', reason,
      () => { $('twsScenario').value = sid; return onScenarioChange(); });
    return false;
  }
  S.scenarioId = data.scenario.id;
  S.scenarioMeta = data.scenario;
  loadProtections();
  // The lens is a heavy preview: the boards never wait for it, and the panes
  // repaint with its plan badges when it arrives.
  loadPlanLens({ rerender: true });
  readSplitGroups();
  S.boards = bdata.boards;
  S.scenarioSummary = bdata.scenario_summary || null;
  S.crossBoardClashCount = Number(bdata.cross_board_clashes || 0);
  S.crossBoardAffectedCount = Number(bdata.cross_board_affected_students || 0);

  for (let i = 0; i < S.panes.length; i++) {
    S.panes[i].boardId = i < paneCount() && S.boards[i] ? S.boards[i].id : null;
    resetPaneGroup(S.panes[i]);
    S.panes[i].boardData = null;
    if (i < paneCount()) renderPaneEmpty(i);
  }
  if (INITIAL_BOARD) {
    const idx = S.boards.findIndex(b => String(b.id) === String(INITIAL_BOARD));
    if (idx >= 0) S.panes[0].boardId = S.boards[idx].id;
  }

  $('twsSub').textContent = IS_AR
    ? `${SPLIT_MOVE_WORDS.evidence(data.scenario.name)} · ${serverSaid(data.scenario.status)} · اللوحات: ${S.boards.length}`
    : `${data.scenario.name} · ${data.scenario.status.toUpperCase()} · ${S.boards.length} boards`;
  $('twsStBoards').textContent = S.boards.length;
  syncSplitScenarioActions();

  updateAggregateMetrics();
  renderSlotBar();
  let fullyLoaded = true;
  for (let i = 0; i < paneCount(); i++) {
    if (await loadAndRenderPane(i) === false) fullyLoaded = false;
    if (revision !== splitScenarioRevision) return false;
  }
  if (RP.open) renderRpanel();
  if (SB.open) loadSidebarBudget();
  return fullyLoaded;
}

function syncSplitScenarioActions() {
  const loaded = Boolean(S.scenarioId);
  const editable = loaded && !splitReadOnly();
  if ($('twsViewOnly')) $('twsViewOnly').hidden = !(loaded && splitViewOnly());
  // Nor are the keys that change something named to who may only view.
  document.querySelectorAll('[data-changes]').forEach(key => { key.hidden = splitViewOnly(); });
  for (const id of ['twsPublish', 'twsGlobalRepairPlan', 'twsNewBoard', 'twsSlots', 'twsBlockMode']) {
    if ($(id)) $(id).disabled = !editable;
  }
  for (const id of ['twsExport', 'twsElectives']) {
    if ($(id)) $(id).disabled = !loaded;
  }
  for (const id of ['twsOptimise', 'twsOptimiseMenu']) {
    if ($(id)) $(id).disabled = !loaded || COPY_ACTIVITY.optimising || splitViewOnly();
  }
  if (!editable && S.blockMode) setBlockMode(false);
  // Nor are there hover block toggles then: the ones drawn go (splitBlockToggleHtml).
  if (!editable) document.querySelectorAll('.tws-pane .tws-block-toggle').forEach(toggle => toggle.remove());
}

function clearLoadedSplitScenario() {
  S.scenarioId = null;
  S.scenarioMeta = null;
  S.boards = [];
  S.scenarioSummary = null;
  S.crossBoardClashCount = 0;
  S.crossBoardAffectedCount = 0;
  S.selectedPaneIdx = null;
  S.selectedPlacementId = null;
  RP.capacity = {};
  S.panes.forEach(pane => { pane.boardId = null; pane.boardData = null; resetPaneGroup(pane); });
  resetProtections();
  closeDrawer();
  persistWorkspaceScenario(null);
  $('twsSub').textContent = '';
  $('twsStBoards').textContent = '—';
  syncSplitScenarioActions();
  updateAggregateMetrics();
  renderSlotBar();
  for (let i = 0; i < paneCount(); i++) renderPaneEmpty(i);
  if (RP.open) renderRpanel();
  if (BP.open) renderBpanel();
  if (SB.open) renderSidebar();
}

function updateAggregateMetrics() {
  let total = 0, placed = 0;
  S.boards.forEach(b => {
    total += (b.primary_count || 0) + (b.visitor_count || 0);
    placed += (b.placement_count || 0);
  });
  const summary = S.scenarioSummary || {};
  const uniqueStudents = Number(summary.unique_students || 0);
  const boardLinks = Number(summary.board_student_links_total || total || 0);
  const placementCount = Number(summary.placements || placed || 0);
  const fallback = '-';
  if ($('twsStStudents')) $('twsStStudents').textContent = uniqueStudents || fallback;
  if ($('twsStLinks')) $('twsStLinks').textContent = boardLinks || fallback;
  if ($('twsStPlaced')) $('twsStPlaced').textContent = placementCount || fallback;
  if ($('twsStCross')) {
    const affected = Number(summary.cross_board_affected_students ?? S.crossBoardAffectedCount ?? 0);
    const pairs = Number(summary.cross_board_conflicts ?? S.crossBoardClashCount ?? 0);
    const incidences = Number(summary.cross_board_student_conflict_incidences || 0);
    $('twsStCross').textContent = affected ? (IS_AR ? `محتمل: ${affected}` : `${affected} potential`) : String(pairs || 0);
    const metric = $('twsStCross').closest('.metric');
    if (metric) {
      metric.title = IS_AR
        ? `${affected ? `طلاب يحتاجون إلى مقررين متداخلين بين اللوحات: ${affected}. حالات الطلب: ${incidences}. ` : ''}التداخلات المحتملة بين اللوحات: ${pairs}. لا يعني ذلك أن الطالب مسجل في الشعبتين.`
        : affected
        ? `${affected} students with common course demand across ${pairs} potential cross-board overlaps (${incidences} demand incidences). Assignment to both sections is not confirmed.`
        : `${pairs} potential course-demand overlaps across boards; section assignment is not confirmed`;
    }
  }
}

/* ── Slot bar (boards-on-canvas) ── */
function renderSlotBar() {
  const wrap = $('twsBoardsGrid');
  if (!S.boards.length) {
    wrap.innerHTML = `<span class="lbl" style="color:var(--t4)">${T.noScenario}</span>`;
    return;
  }
  // Only render slots for currently visible panes — the 16-slot array is
  // pre-allocated, but panes beyond cols×rows are hidden and shouldn't
  // appear in the board-bar.
  wrap.innerHTML = S.panes.slice(0, paneCount()).map((p, i) => {
    const paneLetter = String.fromCharCode(65 + i);
    const opts = ['<option value="">—</option>']
      .concat(S.boards.map(b => `<option value="${b.id}"${b.id === p.boardId ? ' selected' : ''}>${esc(boardName(b.label))}</option>`))
      .join('');
    const off = !p.boardId;
    return `
      <div class="tws-bslot t${i}${off ? ' off' : ''}" data-pane="${i}">
        <div class="pos" title="${esc(POS_LABELS[i])}">${paneLetter}</div>
        <div class="seg">
          <select data-role="board-select" aria-label="${esc(IS_AR ? `${POS_LABELS[i]}: اختر لوحة` : `${POS_LABELS[i]} board`)}">${opts}</select>
        </div>
        <button class="off-toggle" data-role="off-toggle"
                aria-label="${off ? (IS_AR ? 'عرض اللوحة' : 'Show pane') : (IS_AR ? 'إخفاء اللوحة' : 'Hide pane')}"
                title="${off ? (IS_AR ? 'عرض' : 'Show pane') : (IS_AR ? 'إخفاء' : 'Hide pane')}">${off ? '+' : '×'}</button>
      </div>`;
  }).join('');
  // Event delegation — no window globals
  wrap.querySelectorAll('.tws-bslot').forEach(slot => {
    const paneIdx = parseInt(slot.dataset.pane);
    slot.querySelector('select[data-role="board-select"]')
        ?.addEventListener('change', (e) => setPaneBoard(paneIdx, e.target.value));
    slot.querySelector('button[data-role="off-toggle"]')
        ?.addEventListener('click', () => togglePaneOff(paneIdx));
  });
}

async function setPaneBoard(idx, boardId) {
  const nextId = boardId ? parseInt(boardId) : null;
  if (S.panes[idx].boardId !== nextId
      && (S.selectedPaneIdx === idx || S.slotAssist.active || S.createAssist.active)) {
    clearPlacementSelection();
  }
  S.panes[idx].boardId = nextId;
  resetPaneGroup(S.panes[idx]);
  S.panes[idx].boardData = null;
  renderSlotBar();
  await loadAndRenderPane(idx);
}
async function togglePaneOff(idx) {
  if (S.panes[idx].boardId) return setPaneBoard(idx, null);
  const used = new Set(S.panes.filter(p => p.boardId).map(p => p.boardId));
  const nextBoard = S.boards.find(b => !used.has(b.id)) || S.boards[0];
  return setPaneBoard(idx, nextBoard?.id);
}

/* ── Pane loading + rendering ── */
function paneEl(idx) { return document.querySelector(`.tws-pane[data-idx="${idx}"]`); }

async function loadAndRenderPane(idx) {
  COPY_ACTIVITY.loading++;
  syncCopyScenarioControl();
  try { return await loadSplitPane(idx); }
  finally { COPY_ACTIVITY.loading--; syncCopyScenarioControl(); }
}

async function loadSplitPane(idx) {
  const p = S.panes[idx];
  const revision = ++p.loadRevision;
  const scenarioRevision = splitScenarioRevision;
  const scenarioId = S.scenarioId;
  const boardId = p.boardId;
  const el = paneEl(idx);
  if (!el) return false;
  if (!boardId || !scenarioId) { renderPaneEmpty(idx); return true; }
  if (!p.boardData) renderPaneEmpty(idx, IS_AR ? 'جارٍ تحميل اللوحة…' : 'Loading board…');
  // Board detail carries slot config + placements; the conflicts list is a
  // separate endpoint so we fetch both in parallel.
  let reason = '', unchecked = '';
  const [bdata, cdata] = await Promise.all([
    api(`/ops/tw/boards/${boardId}/`, {}, message => { reason = message; }),
    api(`/ops/tw/boards/${boardId}/conflicts/`, {}, message => { unchecked = message; }),
    splitGroupsRead?.groups === S.studentGroups && !S.studentGroups.held ? splitGroupsRead.soon : null,
  ]);
  if (p.loadRevision !== revision || p.boardId !== boardId
      || S.scenarioId !== scenarioId || splitScenarioRevision !== scenarioRevision) return false;
  // Maximising a pane can move this same pane object while its request is in flight.
  const currentIndex = S.panes.indexOf(p);
  if (currentIndex < 0) return false;
  if (!bdata) {
    const message = splitLoadFailureText(IS_AR ? 'تعذر تحميل اللوحة.' : 'Could not load board.', reason);
    if (p.boardData) notify.error(message);
    else renderPaneFailure(currentIndex, message, () => loadAndRenderPane(S.panes.indexOf(p)));
    return false;
  }
  if (unchecked) REQUEST_FAILURE?.say(unchecked);
  p.boardData = bdata;
  // conflicts endpoint spreads its fields at the response root.
  p.boardData.conflicts = cdata
    ? { overlaps: cdata.overlaps || [], instructor_clashes: cdata.instructor_clashes || [],
        room_clashes: cdata.room_clashes || [], teacher_rule_violations: cdata.teacher_rule_violations || [],
        cross_board: cdata.cross_board_conflicts || [],
        student_impact: cdata.student_impact || {} }
    : {};
  renderPane(currentIndex);
  showUnjudgedMove();
  if (S.createAssist.active) paintCreateSectionTargets();
  if (activeSplitSearch()) refreshSplitSearch();
  return !!cdata;
}

function renderPaneEmpty(idx, message = T.selectBoard) {
  const el = paneEl(idx);
  if (!el) return;
  el.innerHTML = `
    <div class="pane-hd">
      <span class="term-pick"><span class="caret">▾</span></span>
      <span class="kpis"></span>
      <span class="icons">
        <button data-action="reload" title="${T.reloadPane}" aria-label="${T.reloadPane}">↻</button>
        <button data-action="maximise" title="${T.maximisePane}" aria-label="${T.maximisePane}">⤢</button>
      </span>
    </div>
    <div class="empty-pane">${esc(message)}</div>
  `;
  bindPaneControls(idx);
  updateMaximiseButtons();
}

/* A loading that failed (the scenarios, one scenario, a board) is said where
   the timetable would be, with the button that asks again. The panes that
   show a timetable keep it, and a toast says the failure. */
const splitLoadFailureText = (lead, reason) => [lead, reason].filter(Boolean).join(' ');
function showSplitLoadFailure(lead, reason, retry) {
  const message = splitLoadFailureText(lead, reason);
  if (S.scenarioId) { notify.error(message); return; }
  // The panes fail as one: a screen reader hears it once.
  for (let i = 0; i < paneCount(); i++) renderPaneFailure(i, message, retry, i === 0);
}
function renderPaneFailure(idx, message, retry, spoken = true) {
  renderPaneEmpty(idx);
  const pane = paneEl(idx);
  const box = pane?.querySelector('.empty-pane');
  if (!box) return;
  const text = document.createElement('span');
  if (spoken) text.setAttribute('role', 'alert');
  text.style.color = 'var(--t1)';
  text.textContent = message;
  const again = document.createElement('button');
  again.type = 'button';
  again.className = 'tws-btn';
  const words = IS_AR ? 'حاول مرة أخرى' : 'Try again';
  again.textContent = words;
  again.addEventListener('click', async () => {
    if (again.getAttribute('aria-busy') === 'true') return;
    again.setAttribute('aria-busy', 'true');
    again.textContent = IS_AR ? 'جارٍ التحميل…' : 'Loading…';
    await retry();
    // Not asked for while a save runs (onScenarioChange): the button waits.
    if (again.isConnected) { again.removeAttribute('aria-busy'); again.textContent = words; return; }
    // The button went with the redraw: its keyboard goes on in the same pane.
    const active = document.activeElement;
    if (active && active !== document.body) return;
    const next = pane.querySelector('.empty-pane button');
    if (next) next.focus(); else focusPane(pane.dataset.idx);
  });
  box.style.flexDirection = 'column';
  box.style.gap = '10px';
  box.replaceChildren(text, again);
}

function renderPane(idx) {
  const p = S.panes[idx];
  const el = paneEl(idx);
  if (!el || !p.boardData) return;
  const data = p.boardData;
  const board = S.boards.find(b => b.id === p.boardId) || { label: '—' };

  const slots = boardLectureSlots(data);
  const labSlots = boardLabSlots(data);
  const allPlacements = data.placements || [];
  const lensPlacements = allPlacements.filter(itemMatchesPlanLens);
  const placements = lensPlacements.filter(itemMatchesSplitSearch);
  const lensHidden = allPlacements.length - lensPlacements.length;
  const lensActive = activePlanFilter();
  const searchActive = activeSplitSearch();
  const searchHidden = lensPlacements.length - placements.length;

  // Split into lecture vs lab by duration
  const lectP = placements.filter(pl => !isLabPlacement(pl));
  const labP = placements.filter(pl => isLabPlacement(pl));
  const student = allPlacements.length ? splitStudentGroups(p.boardId) : null;
  const groups = student ? splitWeekGroups(student, allPlacements) : groupPlacements(placements, p.boardId);
  // The group the pane shows: the one chosen by name (a lane keeps its pane
  // through a redraw or a re-sort), else by place, else the first.
  const named = p.groupKey == null ? -1 : groups.findIndex(g => g.id === p.groupKey);
  if (named >= 0) p.group = named;
  else if (p.group >= groups.length) p.group = 0;
  const activeGroup = groups[p.group];
  p.groupKey = activeGroup ? activeGroup.id : null;
  const week = activeGroup?.week || null;
  const laneMode = Boolean(activeGroup?.lane);
  const groupWord = week ? week.name || SPLIT_GROUP_WORDS.other : activeGroup?.lane ? splitLaneName(activeGroup.id) : `G${p.group + 1}`;

  // Groups inside a lane (display only): the lane's packing, over every section
  // of the lane on the board (a search or lens does not change the groups).
  const groupOwner = `${p.boardId}|${p.groupKey}`;
  if (p.laneGroupOf !== groupOwner) { p.laneGroup = null; p.laneGroupOf = groupOwner; }
  let lanePack = null;
  if (laneMode) {
    const whole = groupPlacements(allPlacements, p.boardId).find(g => g.id === activeGroup.id);
    const pack = splitPackLane(whole ? whole.placements : [], p.boardId);
    if (pack.groups.length > 1 || pack.pinned.length) lanePack = pack;
  }
  if (!lanePack || p.laneGroup > lanePack.groups.length) p.laneGroup = null;
  const shownIds = lanePack && p.laneGroup ? new Set(lanePack.groups[p.laneGroup - 1]) : null;
  const inShown = pl => !shownIds || shownIds.has(pl.term_section_id);
  const groupLect = activeGroup ? lectP.filter(pl => activeGroup.ids.has(pl.term_section_id) && inShown(pl)) : [];
  // Under a week the lab table is there to place on: it holds the labs that are
  // at one of its times. Any other is in the week alone, its cell here stays free.
  const atLabTime = pl => labSlots.some(slot => slot.start === columnStart(pl));
  const groupLab = activeGroup ? labP.filter(pl => activeGroup.ids.has(pl.term_section_id) && inShown(pl) && (!week || atLabTime(pl))) : [];

  const issueMap = placementIssueMap(data.conflicts || {}, p.boardId);

  // Group-level clash detection: does any placement in each group collide?
  // (A student group's: do two of its own classes meet at the same time?)
  const groupHasClash = groups.map(g => (g.week ? g.week.clashes.length > 0
    : g.placements.some(pl => placementIssuesFromMap(issueMap, pl.id).length)));

  // Group tab label = "Gn  Xc · Yst" — mockup format with student counts.
  // Students per group = peak (max) registered/available_capacity across
  // the group's placements, not a sum — because one student takes every
  // course in their group, the group's size equals the biggest single
  // placement, not the total seats.
  const gtabsHtml = groups.map((g, gi) => {
    if (g.week) return splitWeekTab(g, gi, gi === p.group);
    if (g.lane) {
      // A lane's tab: its programme (its colour on every board) and its sections.
      return safeHtml`<span class="gtab gtab-lane${gi === p.group ? ' on' : ''}" data-group="${gi}"><span class="tws-lane-chip" data-lane-tone="${splitLaneTone(g.id)}"><span class="tws-lane-dot" aria-hidden="true"></span>${splitLaneName(g.id)}</span> <span class="cx">${g.ids.size}</span>${groupHasClash[gi] ? safeHtml`<span class="clash-dot"></span>` : ''}${splitLaneHealth(p.boardId, g.id) ? safeHtml`<span class="tws-lane-health" aria-hidden="true"></span><span class="visually-hidden">${LANE_WORDS.cantRegister(splitLaneHealth(p.boardId, g.id))}</span>` : ''}</span>`;
    }
    const courses = new Set(g.placements.map(pl => pl.course_code)).size;
    const stu = g.placements.reduce(
      (m, pl) => Math.max(m, pl.registered_count || splitSeatLimit(pl) || 0),
      0,
    );
    return `
      <span class="gtab${gi === p.group ? ' on' : ''}" data-group="${gi}">
        G${gi + 1} <span class="cx">${esc(SPLIT_MOVE_WORDS.tab(courses, stu))}</span>${groupHasClash[gi] ? '<span class="clash-dot"></span>' : ''}
      </span>
    `;
  }).join('');

  const shown = activeGroup ? activeGroup.placements.filter(inShown) : [];
  const hasGroupClash = groupHasClash[p.group];

  const scrolled = ['.pane-body', '.lab-grid'].map(part => [part, el.querySelector(part)?.scrollTop || 0]);
  el.innerHTML = `
    <div class="pane-hd">
      <span class="term-pick" title="${esc(boardName(board.label))}">
        ${esc(boardName(board.label))}<span class="caret">▾</span>
      </span>
      <div class="gtabs${week ? ' week-tabs' : ''}">${gtabsHtml || '<span class="gtab on">—</span>'}</div>
      <span class="kpis">
        ${lensActive !== 'ALL' ? `<span class="kpi lens">${esc(planLensName(lensActive))} <b>${placements.length}/${allPlacements.length}</b></span>` : ''}
        ${searchActive ? `<span class="kpi lens">${T.search} <b>${placements.length}/${lensPlacements.length}</b></span>` : ''}
        <span class="kpi">${T.placed} <b>${shown.length}</b></span>
        ${week
          ? safeHtml`${week.clashes.length ? safeHtml`<span class="kpi"><b class="warn">${SPLIT_GROUP_WORDS.clashes(week.clashes.length)}</b></span>` : ''}`
          : `<span class="kpi ${hasGroupClash ? '' : 'clean'}">${hasGroupClash ? `<b class="warn">${T.clashShort}</b>` : `<b>${T.noClash}</b>`}</span>`}
      </span>
      <span class="icons">
        <button data-action="reload" title="${T.reloadPane}" aria-label="${T.reloadPane}">↻</button>
        <button data-action="maximise" title="${T.maximisePane}" aria-label="${T.maximisePane}">⤢</button>
      </span>
    </div>
      <div class="pane-body">
      <div class="lect-block">
        ${safeHtml`${week ? renderWeekHTML(slots, activeGroup, issueMap) : renderGridHTML(slots, groupLect, issueMap, 'lect')}`}
      </div>
      <div class="lab-block${week ? ' week-labs' : ''}${(week ? p.labsOpen || S.blockMode : groupLab.length) ? '' : ' collapsed'}">
        <div class="block-head" data-action="toggle-lab">
          <span class="caret">▾</span>
          <span class="lab-tag">▣ ${week ? SPLIT_GROUP_WORDS.labTimes : T.labs}</span>
          <span class="spacer"></span>
          <span class="note">${safeHtml`${saidHtml(week || groupLab.length
            ? [...(week ? [] : [`${groupLab.length} ${T.placed.toLowerCase()}`]), ...labSlots.map(s => repairCode(`${s.start}–${s.end}`))].join(' · ')
            : T.noLab)}`}</span>
        </div>
        ${safeHtml`${renderGridHTML(labSlots, groupLab, issueMap, 'lab')}`}
      </div>
    </div>
    <div class="pane-status">
      <span class="dot${hasGroupClash ? ' warn' : ''}"></span>
      <span>${esc(boardName(board.label))} · ${esc(groupWord)}${p.laneGroup ? ` · ${esc(LANE_WORDS.group(p.laneGroup))}` : ''}</span>
      ${safeHtml`${week?.group ? safeHtml`<span>${SPLIT_GROUP_WORDS.regular(week.group.students)}</span>` : ''}${S.groupBy === 'groups' ? safeHtml`<span class="pane-groups">${splitGroupsStatusHtml(p.boardId)}</span>` : ''}`}
      ${laneMode && splitLaneHealth(p.boardId, activeGroup.id) ? `<span class="pane-health">${esc(LANE_WORDS.cantRegister(splitLaneHealth(p.boardId, activeGroup.id)))}</span>` : ''}
      <span>${(board.primary_count || 0)}${(board.visitor_count || 0) ? '+' + board.visitor_count : ''} ${T.students}</span>
      ${lensHidden ? `<span>${lensHidden} ${T.hiddenByLens}</span>` : ''}
      ${searchHidden ? `<span>${searchHidden} ${T.hiddenBySearch}</span>` : ''}
      <span class="sp"></span>
      ${week ? '' : groups.length > 1
        ? `<span>${groups.length - 1} ${laneMode ? LANE_WORDS.moreLanes : IS_AR ? 'مجموعات أخرى' : 'more groups'} ↓</span>`
        : `<span>${(board.placement_count || placements.length)} ${T.placed.toLowerCase()}</span>`
      }
    </div>
  `;
  if (lanePack) el.querySelector('.pane-hd')?.after(splitGroupSubtabs(activeGroup.id, lanePack, p.laneGroup));
  // Every class counted as placed is drawn, or named as one without a cell.
  const drawn = new Set([...el.querySelectorAll('.cell.filled')].map(cell => Number(cell.dataset.placementId)));
  if (allPlacements.length) el.querySelector('.pane-hd')?.insertAdjacentHTML('afterend', safeHtml`${splitPaneNotes(p.boardId, week, shown.filter(pl => !drawn.has(pl.id)))}`);
  // The tables stay where the user scrolled them, and a week's tab in sight.
  scrolled.forEach(([part, top]) => { el.querySelector(part).scrollTop = top; });
  if (week) {
    const on = el.querySelector('.week-tabs .gtab.on');
    const tabs = on.parentElement;
    if (on.offsetTop + on.offsetHeight > tabs.offsetTop + tabs.offsetHeight) tabs.scrollTop = on.offsetTop - tabs.offsetTop;
  }
  bindPaneControls(idx);
  updateMaximiseButtons();
}

/* The row of group buttons under a lane's pane header (DOM calls only). */
function splitGroupSubtabs(lane, pack, chosen) {
  const row = document.createElement('div');
  row.className = 'gsubtabs';
  row.setAttribute('role', 'group');
  row.setAttribute('aria-label', LANE_WORDS.groupsOf(splitLaneName(lane)));
  const add = (number, text, label, clash) => {
    const button = document.createElement('button');
    button.type = 'button';
    button.className = 'gsubtab';
    button.dataset.laneGroup = String(number);
    button.setAttribute('aria-pressed', (chosen || 0) === number ? 'true' : 'false');
    if (label) button.setAttribute('aria-label', label);
    button.append(text);
    if (clash) {
      const dot = document.createElement('span');
      dot.className = 'clash-dot';
      dot.setAttribute('aria-hidden', 'true');
      button.append(dot);
    }
    row.append(button);
  };
  add(0, LANE_WORDS.allGroups, '', false);
  pack.groups.forEach((_ids, index) => {
    const clash = pack.clashes[index].length;
    add(index + 1, LANE_WORDS.group(index + 1), LANE_WORDS.groupLabel(index + 1, clash), clash > 0);
  });
  return row;
}

function renderGridHTML(slots, placements, issueMap, kind, blockCtx = splitBlockContext(splitScenarioColumns(slots))) {
  if (kind === 'lect' && globalThis.TimetableMeetingPolicy) {
    const english = placements.filter(TimetableMeetingPolicy.isEnglish);
    if (english.length) {
      return safeHtml`${renderGridHTML(slots, placements.filter(row => !TimetableMeetingPolicy.isEnglish(row)), issueMap, 'ordinary-lect', blockCtx)}<div class="tw-english-heading">${IS_AR ? 'الإنجليزية · ثلاث ساعات متصلة' : 'English · three continuous hours'}</div>${renderGridHTML(TimetableMeetingPolicy.gridSlots(english), english, issueMap, 'english', blockCtx)}`;
    }
  }
  // Mockup layout: slots on Y-axis (rows), days on X-axis (columns).
  // pane-ruler: one header row — "SLOT"/"LAB" corner + day labels.
  // slot-row × N: one per slot — slot number + cells for each day.
  const isLab = kind === 'lab';
  const held = new Map();
  placements.forEach(pl => {
    const cell = `${pl.day}|${gridRowOf(slots, pl)}`;
    held.set(cell, [...(held.get(cell) || []), pl]);
  });
  const rows = slots.map((slot, si) => safeHtml`<div class="slot-row" title="${repairCode(`${slot.start}–${slot.end}`)}">${kind === 'english'
    // The English table's rows come from its meetings, not from the columns,
    // so they are no period of their own to block (syncBlockHeads).
    ? safeHtml`<div class="slbl">${slot.start}–${slot.end}</div>`
    // Always label with a compact number/prefix — full time lives in the
    // title tooltip and (for labs) in the lab-head ruler meta line.
    : splitPeriodHtml(isLab ? `L${si + 1}` : si + 1, slot, blockCtx)}${DAYS.map(day => {
    const isBlocked = blockCtx.blocked.has(`${day}|${slot.start}`);
    const toggle = splitBlockToggleHtml('cell', day, slot.start, slot.end, isBlocked);
    const cards = (held.get(`${day}|${si}`) || []).map((pl, _i, all) => splitCardHtml(pl, day, slot, issueMap, all.length > 1 ? '' : toggle));
    if (cards.length > 1) return splitSharedCellHtml(day, [slot], cards, toggle);
    return cards[0] || splitFreeCellHtml(day, slot, isBlocked, toggle);
  })}</div>`);
  return safeHtml`<div class="block-grid ${isLab ? 'lab-grid' : 'lect-grid'}${kind === 'english' ? ' english-grid' : ''}">${splitRulerHtml(isLab ? 'LAB' : 'SLOT', blockCtx)}${rows}</div>`;
}
/* The row of such a table a class is drawn in: the one with its time, else the
   first that starts as it does; one that starts with none (its slot is no column
   any more) in the row it shares most minutes with. */
function gridRowOf(slots, p) {
  const { start, end } = p.regular_slot || { start: p.start_time, end: p.end_time };
  const same = (a, b) => toMinutes(a) === toMinutes(b);
  const rows = slots.flatMap((slot, index) => (same(slot.start, start) ? [index] : []));
  return rows.find(index => same(slots[index].end, end)) ?? rows[0] ?? window.TimetableGroupWeek.columnOf(slots, p);
}
/* The parts of a pane's tables. In block mode a day name blocks its whole day
   and a period number its whole period (syncBlockHeads). */
function splitRulerHtml(corner, blockCtx) {
  const word = IS_AR ? (corner === 'LAB' ? PAGE_WORDS.lab : PAGE_WORDS.slot) : corner;
  return safeHtml`<div class="pane-ruler"><div class="cor">${word}</div>${DAYS.map((day, di) => safeHtml`<div class="dh${blockCtx.dayFull.has(day) ? ' blocked-all' : ''}" data-block-day="${day}">${DAY_LABELS[di]}${splitBlockToggleHtml('day', day, '', '', blockCtx.dayFull.has(day))}</div>`)}</div>`;
}
function splitPeriodHtml(label, slot, blockCtx, style = '') {
  const full = blockCtx.periodFull.has(slot.start);
  return safeHtml`<div class="slbl${full ? ' blocked-all' : ''}" style="${style}" data-block-start="${slot.start}" data-block-end="${slot.end}">${label}${splitBlockToggleHtml('period', '', slot.start, slot.end, full)}</div>`;
}
/* The cell of several classes, one under the other, or of one that covers several
   rows (`covers`): every card is a class like any other, and the cell stays one,
   with each row's block toggle. */
function splitSharedCellHtml(day, covers, cards, toggles, style = '') {
  return safeHtml`<div class="week-slot" style="${style}" data-day="${day}" data-covers="${covers.map(slot => slot.start).join(' ')}">${cards}${toggles}</div>`;
}
function splitFreeCellHtml(day, slot, isBlocked, toggle, style = '') {
  return safeHtml`<div class="cell${isBlocked ? ' blocked' : ''}" style="${style}" data-day="${day}" data-start="${slot.start}" data-end="${slot.end}" title="${isBlocked ? BLOCK_WORDS.cellBlocked : repairCode(`${slot.start}–${slot.end}`)}">${toggle}</div>`;
}
/* A class's cell, in its course's colour (the XLSX export's). `inWeek`: what a
   student group's week adds: its place in the table (`style`), `ownTime` when
   its time is not the row's, `sameTime` when another class of the week meets at
   that time, and the other `board` it is taught on. In the other tables a class
   says its time where it does not start with its row (Change time). */
function splitCardHtml(placement, day, slot, issueMap, toggle, inWeek = null) {
  const issues = inWeek?.board ? [] : placementIssuesFromMap(issueMap, placement.id);
  const tone = issues.some(i => i.tone === 'critical') ? 'critical' : issues.some(i => i.tone === 'warn') ? 'warn' : 'cross';
  const english = globalThis.TimetableMeetingPolicy?.isEnglish(placement);
  const room = english ? TimetableMeetingPolicy.roomLabel(placement, IS_AR) : roomSaid(placement.room) || '';
  const seats = splitSeatLimit(placement) || '';
  const board = inWeek?.board ? SPLIT_GROUP_WORDS.onBoard(inWeek.board) : '';
  const time = `${placement.start_time}–${placement.end_time}`;
  const ownTime = inWeek ? inWeek.ownTime : toMinutes(placement.start_time) !== toMinutes(slot.start);
  const what = [
    placementShortLabel(placement),
    IS_AR && (english || room !== placement.room) ? room : room ? `${IS_AR ? 'قاعة' : 'Room'} ${repairCode(room)}` : '',
    seats ? PAGE_WORDS.seats(seats) : '',
    ...(inWeek || ownTime ? [ltrIsolate(time)] : []),
    ...(inWeek ? [board, inWeek.sameTime ? SPLIT_GROUP_WORDS.sameTime : ''] : []),
  ].filter(Boolean).join(' · ');
  const evidence = issues.length ? `${IS_AR ? 'افتح دليل التعارض: ' : 'Open clash evidence: '}${[...new Set(issues.map(i => i.kind))].join(' | ')}` : '';
  const title = inWeek || ownTime ? [what, evidence].filter(Boolean).join(' · ') : evidence || what;
  const accent = courseColorBorder(placement.course_code);
  const colour = board ? `border-color:${accent}` : `background:${courseColor(placement.course_code)};border-inline-start-color:${accent}`;
  return safeHtml`<div class="cell filled${issues.length ? ` clash clash-${tone}` : ''}${placement.is_locked ? ' locked' : ''}${board ? ' away' : ''}${inWeek?.sameTime ? ' week-clash' : ''}" data-day="${day}" data-start="${slot.start}" data-end="${slot.end}" title="${title}" data-placement-id="${placement.id}" draggable="${placement.is_locked || board || splitViewOnly() ? 'false' : 'true'}" style="${inWeek?.style || ''}${colour}"><span class="cid">${placement.course_code} ${placement.section || ''}</span>${
    ownTime ? safeHtml`<bdi class="ctime" dir="ltr">${time}</bdi>` : ''}${
    english ? safeHtml`<span class="tw-pattern-label">${saidHtml(TimetableMeetingPolicy.label(placement, IS_AR))}</span>` : ''}<span class="cmeta">${room}${seats ? `·${seats}` : ''}</span>${
    board ? safeHtml`<span class="cboard">${board}</span>` : planLensBadgesHtml(placement)}${toggle}</div>`;
}

/* The scenario's columns, lecture and lab (online windows included): the
   ones a whole-day block writes (`_scenario_column_starts` in the views). A
   grid's own columns stand in until the scenario's are known. */
function splitScenarioColumns(fallback) {
  const columns = [...boardLectureSlots(S.scenarioMeta), ...boardLabSlots(S.scenarioMeta)];
  return columns.length ? columns : (fallback || []);
}

/* The scenario's blocked cells, and which whole days and whole periods they
   fill. A day is blocked in full when every column start of the scenario is
   blocked on it; a period when its start is blocked on every teaching day. */
function splitBlockContext(columns) {
  const blocked = new Set(((S.scenarioMeta && S.scenarioMeta.blocked_slots) || []).map(b => `${b.day}|${b.start}`));
  const starts = [...new Set((columns || []).map(column => column && column.start).filter(Boolean))];
  const dayFull = new Set(DAYS.filter(day => starts.length && starts.every(start => blocked.has(`${day}|${start}`))));
  const periodFull = new Set(starts.filter(start => DAYS.every(day => blocked.has(`${day}|${start}`))));
  return { blocked, dayFull, periodFull };
}

/* ── Hover block toggles (owner, 2026-12-06: as on the exam timetable) ──
   Every cell, day name and period number holds a small no-entry toggle. It
   shows while the pointer is over its cell or label, a pressed one (blocked)
   always shows on a cell, and a click blocks or unblocks that cell, or the
   whole day or period at once (as the label itself does in block mode, where
   the labels' toggles are hidden: syncBlockHeads). They are for the pointer
   only (tabindex -1): the keyboard blocks in block mode. A touch screen has
   no hover: the stylesheet hides them there, and Block slots mode blocks by
   tapping. A published scenario draws none. */
function splitBlockTogglesDrawn() {
  return Boolean(S.scenarioId && S.scenarioMeta && !splitReadOnly());
}

function splitBlockToggleHtml(kind, day, start, end, pressed, style = '') {
  if (!splitBlockTogglesDrawn()) return '';
  const dayName = day ? DAY_LABELS[DAYS.indexOf(day)] || day : '';
  const range = start ? `${start}–${end}` : '';
  const label = kind === 'cell' ? BLOCK_WORDS.toggleCell(dayName, range)
    : kind === 'day' ? BLOCK_WORDS.toggleDay(dayName) : BLOCK_WORDS.blockPeriod(range);
  const title = kind === 'cell' ? (pressed ? BLOCK_WORDS.unblockCell : BLOCK_WORDS.blockCell)
    : kind === 'day' ? (pressed ? BLOCK_WORDS.unblockDay(dayName) : BLOCK_WORDS.blockDay(dayName))
      : (pressed ? BLOCK_WORDS.unblockPeriod(range) : BLOCK_WORDS.blockPeriod(range));
  return safeHtml`<button type="button" class="tws-block-toggle" tabindex="-1" style="${style}" data-block-toggle="${kind}" data-day="${day}" data-start="${start}" aria-pressed="${pressed ? 'true' : 'false'}" aria-label="${label}" title="${title}"><svg class="tws-block-icon" viewBox="0 0 16 16" aria-hidden="true" focusable="false"><circle cx="8" cy="8" r="6.25"/><path d="M4.75 8h6.5"/></svg></button>`;
}

/* A click (or double-click) that a hover block toggle has handled already. */
function fromBlockToggle(event) {
  return Boolean(event.target?.closest?.('.tws-block-toggle'));
}

function bindPaneControls(idx) {
  const el = paneEl(idx);
  if (!el) return;
  // Group tabs
  el.querySelectorAll('.gtab').forEach(tab => {
    tab.addEventListener('click', () => {
      const gi = parseInt(tab.dataset.group);
      if (!Number.isFinite(gi)) return;
      S.panes[idx].group = gi;
      S.panes[idx].groupKey = null;
      S.panes[idx].laneGroup = null;
      renderPane(idx);
      el.querySelector('button.gtab.on')?.focus();
    });
  });
  // Groups inside a lane
  el.querySelectorAll('.gsubtab').forEach(button => {
    button.addEventListener('click', () => {
      const number = parseInt(button.dataset.laneGroup, 10);
      if (!Number.isFinite(number)) return;
      S.panes[idx].laneGroup = number || null;
      renderPane(idx);
      el.querySelector(`.gsubtab[data-lane-group="${number}"]`)?.focus();
    });
  });
  // Header actions
  el.querySelectorAll('.pane-hd .icons button, .pane-hd .ri button').forEach(btn => {
    const action = btn.dataset.action;
    btn.addEventListener('click', () => {
      if (action === 'reload') reloadPane(idx);
      else if (action === 'maximise') maximisePane(idx);
    });
  });
  // Lab toggle
  const labHead = el.querySelector('[data-action="toggle-lab"]');
  if (labHead) labHead.addEventListener('click', () => {
    const block = labHead.closest('.lab-block');
    if (!block) return;
    const compactHeight = window.matchMedia && window.matchMedia('(max-height: 760px)').matches;
    if (compactHeight && !block.classList.contains('collapsed') && !block.classList.contains('week-labs')) {
      block.classList.toggle('compact-open');
    } else {
      block.classList.toggle('collapsed');
      S.panes[idx].labsOpen = !block.classList.contains('collapsed');
    }
  });
  // Cell interactions — click to select, drag/drop, sync-hover
  // Block-slots mode: a day name or a period number blocks or unblocks all of it.
  el.querySelectorAll('.block-grid [data-block-day], .block-grid [data-block-start]').forEach(head => {
    head.addEventListener('click', e => {
      if (!S.blockMode) return;
      e.stopPropagation();
      doBlockScope(head);
    });
    head.addEventListener('keydown', e => {
      if (!S.blockMode || (e.key !== 'Enter' && e.key !== ' ')) return;
      e.preventDefault();
      doBlockScope(head);
    });
  });
  syncBlockHeads(el);
  // Hover block toggles: a cell, or a whole day or period, in any mode. The
  // cell's own handlers leave a toggle's click alone; a label's toggle is
  // hidden in block mode (syncBlockHeads), where the label itself blocks.
  el.querySelectorAll('.block-grid .tws-block-toggle').forEach(toggle => {
    // The pointer's own control: pressing it leaves the keyboard where it was
    // (and never starts dragging the meeting under it).
    toggle.addEventListener('mousedown', e => e.preventDefault());
    toggle.addEventListener('click', e => {
      // A double-click blocks once; it never blocks and then unblocks.
      if (e.detail > 1) return;
      if (toggle.dataset.blockToggle === 'cell') doToggleBlockedSlot(toggle.dataset.day, toggle.dataset.start);
      else doBlockScope(toggle.closest('[data-block-day], [data-block-start]'));
    });
  });
  el.querySelectorAll('.cell').forEach(cell => {
    cell.addEventListener('mouseenter', () => {
      broadcastHover(idx, cell.dataset.day, cell.dataset.start);
      showSlotAssistCellStatus(cell);
    });
    cell.addEventListener('mouseleave', () => broadcastHover(idx, null, null));
    cell.addEventListener('dragover', (e) => {
      e.preventDefault();
      applySlotDragHint(cell);
    });
    cell.addEventListener('dragleave', () =>
      cell.classList.remove('drop-valid', 'drop-warning', 'drop-critical'));
    cell.addEventListener('drop', (e) => onCellDrop(idx, cell, e));
    cell.addEventListener('click', async (e) => {
      if (fromBlockToggle(e)) return;
      // Block-slots mode: clicking an empty cell toggles it blocked.
      if (S.blockMode && !cell.classList.contains('filled')) {
        e.stopPropagation();
        await doToggleBlockedSlot(cell.dataset.day, cell.dataset.start);
        return;
      }
      if (await applyCreateAssistToCell(idx, cell)) {
        e.stopPropagation();
        return;
      }
      if (previewSelectedMoveToSlot(idx, cell)) {
        e.stopPropagation();
      }
    });
    if (cell.classList.contains('away')) {
      // A class of the group taught on another board: seen here, changed there.
      const id = Number(cell.dataset.placementId);
      const row = splitStudentGroups(S.panes[idx].boardId)?.elsewhere.find(p => p.id === id);
      cell.addEventListener('click', event => {
        if (fromBlockToggle(event)) return;
        notify.info(SPLIT_WEEK_WORDS.changeThere(splitBoardLabel(row?.board_id)));
        highlightPlacements([id]);
      });
    } else if (cell.classList.contains('filled')) {
      cell.addEventListener('dragstart', (e) => {
        if (cell.classList.contains('locked')) { e.preventDefault(); return; }
        const pid = cell.dataset.placementId;
        const source = { paneIdx: idx, placementId: pid ? parseInt(pid) : null };
        S.dragSource = source;
        // The suggestions once the drag is on: their line moves the table, and
        // Safari gives up a drag whose class is no longer under the pointer.
        setTimeout(() => { if (S.dragSource === source) beginSlotAssist(idx, source.placementId); });
        e.dataTransfer.setData('text/plain', JSON.stringify({ type: 'move', placement_id: S.dragSource.placementId, source_pane: idx }));
        e.dataTransfer.effectAllowed = 'move';
      });
      cell.addEventListener('dragend', () => { S.dragSource = null; clearSlotAssist(); });
      cell.addEventListener('click', (e) => {
        if (fromBlockToggle(e)) return;
        document.querySelectorAll('.tws-pane .cell.selected').forEach(c => c.classList.remove('selected'));
        selectCells(idx, cell.dataset.placementId);
        S.selectedPaneIdx = idx;
        S.selectedPlacementId = parseInt(cell.dataset.placementId);
        $('twsStatusHover').textContent = SPLIT_MOVE_WORDS.selected(cell.querySelector('.cid')?.textContent);
        beginSlotAssist(idx, S.selectedPlacementId, { sticky: true });
        // Conflicted cells open directly into evidence so the marker is actionable.
        if (cell.classList.contains('clash')) openSelectionInspector();
        else if (RP.open && RP.tab === 'selection') renderRpanel();
        if (e.detail === 1) armCardDoubleClick(idx, S.selectedPlacementId);
      });
      cell.addEventListener('dblclick', (e) => {
        if (fromBlockToggle(e)) return;
        e.stopPropagation();
        openDrawer(idx, parseInt(cell.dataset.placementId));
      });
    }
  });
  // What lies between the classes of a shared cell (the line, its block toggle)
  // is that cell too: a class can be let go there.
  el.querySelectorAll('.week-slot').forEach(slot => {
    const between = e => !e.target.closest('.cell');
    slot.addEventListener('dragover', e => { if (between(e)) e.preventDefault(); });
    slot.addEventListener('drop', e => { if (between(e)) onCellDrop(idx, slot.querySelector('.cell'), e); });
  });
  SPLIT_KEYS?.dress(idx);
}
/* Whether a class is drawn in that cell, alone or with others. */
function standsIn(cell, id) {
  return [cell, ...(cell.closest('.week-slot')?.children || [])].some(card => Number(card.dataset.placementId) === Number(id));
}

/* ── Double-click on a section card opens its drawer ──
 * The first click selects the card and mounts the move summary above the grid
 * (and a conflicted card opens the inspector), so the grid moves before the
 * second click lands: that click and the dblclick hit whatever slid under the
 * pointer — the pane body, or another section's card. The browser still counts
 * them as one double-click (detail 2), so they belong to the card the first
 * click selected: the second click is swallowed (it would select or preview
 * elsewhere, and re-run the slot analysis) and the dblclick opens that card's
 * drawer. Any other first click, anywhere on the page, disarms it, so a fast
 * double-click on an empty slot (preview, then move) is untouched. Listening on
 * the document also catches a second click that the opening inspector slid
 * under the pointer. */
const CARD_DBLCLICK = { paneIdx: null, placementId: null };

function armCardDoubleClick(paneIdx, placementId) {
  CARD_DBLCLICK.paneIdx = paneIdx;
  CARD_DBLCLICK.placementId = Number.isFinite(placementId) ? placementId : null;
}

function initCardDoubleClick() {
  document.addEventListener('click', (e) => {
    if (e.detail < 2) { armCardDoubleClick(null, null); return; }
    if (CARD_DBLCLICK.placementId == null) return;
    e.stopPropagation();
    e.preventDefault();
  }, true);
  document.addEventListener('dblclick', (e) => {
    const { paneIdx, placementId } = CARD_DBLCLICK;
    if (placementId == null) return;
    armCardDoubleClick(null, null);
    e.stopPropagation();
    e.preventDefault();
    openDrawer(paneIdx, placementId);
  }, true);
}

/* ── Drag & drop handler — mirrors main-page onDrop semantics ── */
function initPaneHeaderActionDelegation() {
  const quad = $('twsQuad');
  if (!quad) return;
  quad.addEventListener('click', (e) => {
    const btn = e.target?.closest?.('button[data-action]');
    if (!btn || !quad.contains(btn)) return;
    const action = btn.dataset.action;
    if (action === 'refresh-groups') { readSplitGroups({ renew: true }); return; }
    if (action !== 'reload' && action !== 'maximise') return;
    const pane = btn.closest('.tws-pane');
    const paneIdx = Number(pane?.dataset.idx);
    if (!Number.isFinite(paneIdx)) return;
    e.preventDefault();
    e.stopPropagation();
    if (action === 'reload') reloadPane(paneIdx);
    else maximisePane(paneIdx);
  }, true);
}

/* The pane's board as it is now, and the newest student groups. */
function reloadPane(idx) {
  readSplitGroups({ renew: true });
  return loadAndRenderPane(idx);
}

function findPlacement(placementId) {
  for (let i = 0; i < paneCount(); i++) {
    const data = S.panes[i].boardData;
    if (!data) continue;
    const found = (data.placements || []).find(p => String(p.id) === String(placementId));
    if (found) return { placement: found, paneIdx: i };
  }
  return null;
}

// The `validation` block above is BOARD-scoped and keyed on the free-text
// instructor name, so it cannot see an instructor double-booked across two
// boards — and instructors routinely span boards. The backend's scenario-wide
// backstop reports that class of clash; without this the registrar would place a
// section on top of its own instructor and be told "Moved" with no conflict.
// Scoped to the section just touched, so an unrelated legacy clash elsewhere in
// the scenario does not warn on every drag.
function notifyInstructorClashBackstop(data) {
  const b = (data && data.instructor_clash_backstop) || {};
  if (!b.checked) return;
  const rows = b.involving_this_section || [];
  if (!rows.length) return;
  notify.warning(IS_AR
    ? `تعارض للمحاضر: ${rows.length} حصة متداخلة عبر اللوحات`
    : `Instructor double-booked — ${rows.length} overlapping session(s) across boards`);
}

async function movePlacementToSlot({
  placementId,
  targetPaneIdx,
  sourcePaneIdx,
  day,
  start,
  end,
  room,
  allowProtected = false,
  refresh = true,
  clearAssist = true,
  notifyResult = true,
  recordUndo = true,
  force = false,
  // Separate from notifyResult: a hard-rule violation must survive the
  // suppression applied to routine success toasts. Only a rollback leg sets
  // this false, since it restores the prior position and already reports an error.
  reportBackstop = true,
  // The suggested move that this write is part of, if it could not be fully checked.
  unjudgedMove = null,
}) {
  const located = findPlacement(placementId);
  if (!located) { notify.error(IS_AR ? 'تعذر تحديد الموقع' : 'Source placement not found'); return null; }
  const reasons = placementProtectionReasons(located.placement);
  if (!allowProtected && reasons.length) {
    notify.warning(`${repairCode(placementShortLabel(located.placement))} ${IS_AR ? 'محمية' : 'is protected'}: ${reasons.join(PAGE_WORDS.comma)}`);
    return null;
  }
  const oldDay = located.placement.day;
  const oldStart = located.placement.start_time;
  const oldEnd = located.placement.end_time;
  const oldRoom = located.placement.room || '';
  if (globalThis.TimetableMeetingPolicy?.isEnglish(located.placement) && (day !== oldDay || start !== oldStart || end !== oldEnd)) {
    const pattern = TimetableMeetingPolicy.patterns.find(row => row.start === start && row.end === end);
    return switchEnglishSplitPattern(placementId, pattern?.pattern_id, null, { room, refresh, clearAssist, notifyResult, recordUndo, reportBackstop, allowProtected });
  }
  const newRoom = room === undefined ? oldRoom : room;
  // Let go in the column it is in, a class keeps its own time.
  if (!force && day === oldDay && [oldStart, columnStart(located.placement)].includes(start) && newRoom === oldRoom) return null;

  const payload = { day, start_time: start, end_time: end };
  if (room !== undefined) payload.room = room;
  // A refusal api() said in the page's words (a section another scenario
  // owns, B1; this page has no gate for it) is the whole answer: "Move
  // failed" over it would say the same thing again, as an error.
  let worded = false;
  const data = await api(`/ops/tw/placements/${placementId}/move/`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
    _worded: () => { worded = true; },
  });
  if (!data) {
    if (!worded) notify.error(T.moveFail);
    return null;
  }

  const undoAction = {
    type: 'move',
    placement_id: placementId,
    old_day: oldDay, old_start: oldStart, old_end: oldEnd,
    old_room: oldRoom,
    new_day: day, new_start: start, new_end: end,
    new_room: newRoom,
  };
  if (recordUndo) {
    S.undoStack.push(undoAction);
    S.redoStack = [];
    updateUndoRedoButtons();
  }
  if (unjudgedMove) keepUnjudgedMove(unjudgedMove);

  const v = data.validation || {};
  if (notifyResult) {
    const conflicts = manualConflictCount(v);
    if (conflicts > 0) {
      notify.warning(IS_AR ? `تم النقل مع ${conflicts} تعارض` : `Moved with ${conflicts} conflict(s)`, unjudgedMove?.unjudged);
    } else {
      sayMoveMade(T.moveOk, unjudgedMove?.unjudged);
    }
  }
  // OUTSIDE the notifyResult gate on purpose. That gate suppresses the routine
  // success toast for bundled legs (notifyResult is `!auto && !pair`, so in a
  // pair NEITHER leg reports) and for every automated/bulk move. A hard-rule
  // violation is not a routine result — and there is no secondary surface for
  // it, since the split workspace never renders instructor_clashes_scenario. If
  // this were gated, a bundled move that double-books an instructor would reach
  // the registrar completely silently.
  if (reportBackstop) notifyInstructorClashBackstop(data);

  if (clearAssist) clearSlotAssist();
  const sourceIdx = Number.isFinite(sourcePaneIdx) ? sourcePaneIdx : located.paneIdx;
  const boardIds = new Set();
  const targetBoard = S.panes[targetPaneIdx]?.boardId;
  const sourceBoard = S.panes[sourceIdx]?.boardId;
  if (targetBoard) boardIds.add(targetBoard);
  if (sourceBoard) boardIds.add(sourceBoard);
  if (refresh) {
    for (let i = 0; i < paneCount(); i++) {
      if (boardIds.has(S.panes[i].boardId)) await loadAndRenderPane(i);
    }
    await refreshBoardsSummary();
  }
  return data;
}

function canBundleCandidate(candidate) {
  return !!(
    candidate?.pair?.companion
    && !candidate.pair.protected?.length
    && Number(candidate.pair.critical || 0) === 0
  );
}

async function applyCandidateMove({ placementId, targetPaneIdx, sourcePaneIdx, candidate, day, start, end, room, auto = false, unjudged = '' }) {
  const scenarioHistory = S.undoStack;
  const located = findPlacement(placementId);
  if (!located) return null;
  if (globalThis.TimetableMeetingPolicy?.isEnglish(located.placement)) {
    return movePlacementToSlot({ placementId, targetPaneIdx, sourcePaneIdx, day: day || candidate?.day,
      start: start || candidate?.start, end: end || candidate?.end, room, notifyResult: !auto });
  }
  const pair = candidate && canBundleCandidate(candidate) ? candidate.pair : null;
  const bundleLabel = pair ? `${placementShortLabel(located.placement)} + ${placementShortLabel(pair.companion)}` : placementShortLabel(located.placement);
  const targetRoom = room === undefined ? (located.placement.room || '') : room;
  const firstMove = {
    type: 'move',
    placement_id: placementId,
    old_day: located.placement.day,
    old_start: located.placement.start_time,
    old_end: located.placement.end_time,
    old_room: located.placement.room || '',
    new_day: day || candidate?.day,
    new_start: start || candidate?.start,
    new_end: end || candidate?.end,
    new_room: targetRoom,
  };
  const secondMove = pair ? {
    type: 'move',
    placement_id: pair.companion.id,
    old_day: pair.companion.day,
    old_start: pair.companion.start_time,
    old_end: pair.companion.end_time,
    old_room: pair.companion.room || '',
    new_day: day || candidate.day,
    new_start: pair.start,
    new_end: pair.end,
    new_room: pair.companion.room || '',
  } : null;
  // With both writes: each takes away the note of the move before it.
  const unjudgedMove = unjudged ? { placementId, day: firstMove.new_day, start: firstMove.new_start, end: firstMove.new_end, unjudged } : null;
  const first = await movePlacementToSlot({
    placementId,
    targetPaneIdx,
    sourcePaneIdx,
    day: firstMove.new_day,
    start: firstMove.new_start,
    end: firstMove.new_end,
    room,
    refresh: !pair,
    clearAssist: !pair,
    notifyResult: !auto && !pair,
    recordUndo: !pair,
    unjudgedMove,
  });
  if (!first) return null;

  if (pair) {
    const second = await movePlacementToSlot({
      placementId: pair.companion.id,
      targetPaneIdx,
      sourcePaneIdx: targetPaneIdx,
      day: secondMove.new_day,
      start: secondMove.new_start,
      end: secondMove.new_end,
      refresh: true,
      clearAssist: true,
      notifyResult: false,
      recordUndo: false,
      unjudgedMove,
    });
    if (!second) {
      await movePlacementToSlot({
        placementId,
        targetPaneIdx: located.paneIdx,
        sourcePaneIdx: targetPaneIdx,
        day: firstMove.old_day,
        start: firstMove.old_start,
        end: firstMove.old_end,
        room: firstMove.old_room,
        allowProtected: true,
        refresh: true,
        clearAssist: true,
        notifyResult: false,
        recordUndo: false,
        force: true,
        reportBackstop: false,
      });
      notify.error(IS_AR ? 'تعذر نقل الحزمة؛ تمت استعادة الشعبة الأولى.' : 'Bundle move failed; first section was restored.');
      return null;
    }
    // Both writes have landed; the pane refresh may have outlasted the scenario.
    if (S.undoStack !== scenarioHistory) return first;
    S.undoStack.push({ type: 'bundle_move', moves: [firstMove, secondMove], label: bundleLabel });
    S.redoStack = [];
    updateUndoRedoButtons();
    sayMoveMade(auto
      ? `${IS_AR ? 'تم نقل الحزمة' : 'Bundled move applied'}: ${bundleLabel}`
      : `${IS_AR ? 'تم نقل الحزمة' : 'Bundled back-to-back move'}: ${bundleLabel}`, unjudged);
  }
  return first;
}

function openDeepRepairCandidateFromSlot(candidate, placementId) {
  const run = S.slotAssist.deepRepairRun;
  if (!run || !candidate?.deepRepairCandidateId) return false;
  RP.repair.placementId = placementId;
  RP.repair.run = run;
  RP.repair.busy = false;
  openRpanelOn('repair');
  $('twsStatusHover').textContent = REPAIR_WORDS.slotLoaded(candidate.deepRepairCandidateId);
  return true;
}

function deepRepairCandidateForSlot(candidate) {
  const run = S.slotAssist.deepRepairRun || RP.repair.run;
  const candidateId = candidate?.deepRepairCandidateId || candidate?.candidate_id || '';
  if (!run || !candidateId) return { run, candidateId, candidate };
  const full = (run.candidates || []).find(row => String(row.candidate_id) === String(candidateId));
  return { run, candidateId, candidate: full || candidate };
}

function deepRepairSlotReady(candidate) {
  const resolved = deepRepairCandidateForSlot(candidate);
  return !!(resolved.run && resolved.candidateId && resolved.candidate)
    && candidateDirectRepairReady({ ...candidate, ...resolved.candidate, deepRepair: true, deepRepairCandidateId: resolved.candidateId });
}

function candidateDirectRepairReady(candidate) {
  const exact = candidateExactRepair(candidate);
  const status = String(candidate?.status || '').toLowerCase();
  const solverStatus = String(candidate?.solver_status || exact?.solver_status || '').toLowerCase();
  const usefulRecovery = Number(exact?.blocked_recovered || 0) > 0
    || Number(exact?.requested_courses_recovered || 0) > 0;
  return candidate?.deepRepair
    && !!(candidate?.deepRepairCandidateId || candidate?.candidate_id)
    && status === 'feasible'
    && ['optimal', 'feasible'].includes(solverStatus)
    && Number(exact?.existing_lost || 0) === 0
    && usefulRecovery;
}

async function applyDeepRepairCandidateFromSlot(candidate, placementId, cell = null) {
  const resolved = deepRepairCandidateForSlot(candidate);
  const run = resolved.run;
  const candidateId = resolved.candidateId;
  const fullCandidate = resolved.candidate;
  if (!run || !candidateId || !fullCandidate) return false;
  RP.repair.placementId = placementId;
  RP.repair.run = run;
  RP.repair.busy = false;
  const ready = candidateDirectRepairReady({ ...candidate, ...fullCandidate, deepRepair: true, deepRepairCandidateId: candidateId });
  if (!ready) {
    openDeepRepairCandidateFromSlot(candidate, placementId);
    notify.error(IS_AR ? 'هذا الموضع ليس إصلاحاً قابلاً للتطبيق. راجع تفاصيل لوحة الإصلاح.' : 'This slot is not an apply-ready repair. Review the repair panel details.');
    return true;
  }
  const ok = await confirmRepairAction({
    title: REPAIR_WORDS.applyOne(candidateId),
    sub: REPAIR_WORDS.slotSub,
    body: String(safeHtml`<div class="tws-repair-panel">
      ${repairActionMetricsHtml(fullCandidate)}
      ${repairDecisionGateHtml(fullCandidate)}
      ${repairPreflightGateHtml(fullCandidate)}
      <div class="tws-repair-explain">
        <div class="tws-repair-section-title">${REPAIR_WORDS.slotTitle}</div>
        ${repairExplainRow(REPAIR_WORDS.slotTarget, `${repairCandidateWhen({ start_time: candidate.start, end_time: candidate.end, ...fullCandidate })}${fullCandidate.room ? ` · ${repairCode(fullCandidate.room)}` : ''}`)}
        ${repairExplainRow(REPAIR_WORDS.safety, REPAIR_WORDS.slotSafety)}
        ${repairExplainRow(REPAIR_WORDS.rollback, REPAIR_WORDS.slotRollback)}
        ${repairPairNote(fullCandidate) ? repairExplainRow(REPAIR_WORDS.twoSections, repairPairNote(fullCandidate)) : ''}
      </div>
    </div>`),
    confirmLabel: REPAIR_WORDS.applyConfirm,
  });
  if (!ok) return true;
  if (cell) cell.classList.add('assist-loading');
  $('twsStatusHover').textContent = REPAIR_WORDS.slotApplying(candidateId);
  const runId = run?.run?.id;
  if (!runId) {
    if (cell) cell.classList.remove('assist-loading');
    notify.error(IS_AR ? 'لا يوجد تحليل إصلاح نشط.' : 'No active repair run is available for this slot.');
    return true;
  }
  const approved = await api(`/ops/tw/repair/runs/${runId}/candidates/${candidateId}/approve/`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ notes: 'Approved from direct slot optimisation click' }), _quiet: true,
  });
  if (!approved) {
    if (cell) cell.classList.remove('assist-loading');
    notify.error(IS_AR ? 'فشل اعتماد الإصلاح' : 'Repair approval failed');
    openDeepRepairCandidateFromSlot(candidate, placementId);
    return true;
  }
  RP.repair.run = approved;
  S.slotAssist.deepRepairRun = approved;
  const applied = await api(`/ops/tw/repair/runs/${runId}/candidates/${candidateId}/apply/`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({}), _quiet: true,
  });
  if (!applied) {
    if (cell) cell.classList.remove('assist-loading');
    notify.error(IS_AR ? 'فشل تطبيق الإصلاح' : 'Repair apply failed');
    openRpanelOn('repair');
    return true;
  }
  RP.repair.run = applied;
  S.slotAssist.deepRepairRun = applied;
  await refreshAfterRepairMutation();
  clearSlotAssist();
  $('twsStatusHover').textContent = REPAIR_WORDS.slotApplied(candidateId);
  notify.success(IS_AR ? 'تم تطبيق الإصلاح' : `Optimisation ${candidateId} applied`);
  if (RP.open) renderRpanel();
  return true;
}

function previewSelectedMoveToSlot(paneIdx, cell) {
  if (!S.slotAssist.active || !S.selectedPlacementId || cell.classList.contains('filled')) return false;
  if (String(S.slotAssist.placementId) !== String(S.selectedPlacementId)) return false;
  const key = cell.dataset.slotAssistKey || slotAssistKey(S.slotAssist.kind, cell.dataset.day, cell.dataset.start);
  const candidate = S.slotAssist.candidates.get(key);
  if (!candidate) return false;
  const day = cell.dataset.day;
  // A week's rows are the lecture times: a lab takes the lab time offered there.
  const { start, end } = S.slotAssist.kind === 'lab' && cell.closest('.week-grid') ? candidate : cell.dataset;
  const pending = S.slotAssist.pendingMove;
  // An apply-ready repair applies its audited reassignment; any other slot is
  // a plain manual move, allowed with its clashes (owner ruling 2026-10-20).
  if (candidate.deepRepair && candidate.deepRepairCandidateId && deepRepairSlotReady(candidate)) {
    document.querySelectorAll('.tws-pane .cell.assist-preview').forEach(el => el.classList.remove('assist-preview'));
    cell.classList.add('assist-preview');
    applyDeepRepairCandidateFromSlot(candidate, S.selectedPlacementId, cell).catch(() => {
      cell.classList.remove('assist-loading');
      notify.error(IS_AR ? 'فشل تطبيق الإصلاح' : 'Repair apply failed');
    });
    return true;
  }
  if (
    pending
    && String(pending.placementId) === String(S.selectedPlacementId)
    && pending.paneIdx === paneIdx
    && pending.day === day
    && pending.start === start
  ) {
    if (pending.applying) return true;
    pending.applying = true;
    $('twsStatusHover').textContent = SPLIT_MOVE_WORDS.moving(SPLIT_MOVE_WORDS.when(day, start, end));
    applyCandidateMove({
      placementId: S.selectedPlacementId,
      targetPaneIdx: paneIdx,
      sourcePaneIdx: Number.isFinite(S.selectedPaneIdx) ? S.selectedPaneIdx : paneIdx,
      candidate,
      day,
      start,
      end,
      unjudged: suggestedUnjudged(S.selectedPlacementId, moveTime({ day, start })),
    }).finally(() => {
      if (S.slotAssist.pendingMove) S.slotAssist.pendingMove.applying = false;
    });
    return true;
  }

  document.querySelectorAll('.tws-pane .cell.assist-preview').forEach(el => el.classList.remove('assist-preview'));
  cell.classList.add('assist-preview');
  S.slotAssist.pendingMove = { placementId: S.selectedPlacementId, paneIdx, day, start, end };
  const located = findPlacement(S.selectedPlacementId);
  if (located) loadPendingMoveBest(S.slotAssist.pendingMove, located.placement, candidate);
  sayMovePreview(located, S.slotAssist.pendingMove, candidate);
  if (RP.open && RP.tab === 'selection') renderRpanel();
  return true;
}

async function createPlannedPlacementFromMeetings(boardId, payload, meetings) {
  const data = await api('/ops/tw/placements/create-planned/', {
    method: 'POST', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      board_id: boardId,
      course_code: payload.course_code,
      course_key: payload.course_key || payload.course_code,
      course_name: payload.course_name || payload.course_code,
      section_label: payload.section_label,
      meetings,
      capacity: payload.max_per_section || 40,
    }),
  });
  if (!data) return null;
  const conflicts = manualConflictCount(data.validation);
  if (conflicts > 0) {
    notify.warning(IS_AR ? `تم الوضع مع ${conflicts} تعارض` : `Placed with ${conflicts} conflict(s)`);
  } else {
    const count = Array.isArray(data.placements) ? data.placements.length : 1;
    notify.success(count > 1
      ? (IS_AR ? `وُضعت الشعبة بنمطها الكامل، اللقاءات: ${count}` : `Placed full ${count}-meeting pattern`)
      : (IS_AR ? 'تم الوضع' : 'Placed'));
  }
  notifyInstructorClashBackstop(data);
  return data;
}

async function createPlannedPlacementFromCell(paneIdx, cell, payload) {
  if (globalThis.TimetableMeetingPolicy?.isEnglish(payload)) return chooseEnglishSplitCreate(payload, paneIdx);
  const boardId = S.panes[paneIdx].boardId;
  if (!boardId) {
    notify.error(IS_AR ? 'اختر لوحة هنا أولاً' : 'Select a board in this pane first');
    return null;
  }
  // A filled cell is a clash with the section already there: a drop places
  // the section anyway and the result reports the conflict (owner ruling
  // 2026-10-20), exactly as dragging a placed section onto it does.
  const day = cell.dataset.day;
  const start = cell.dataset.start;
  const end = cell.dataset.end;
  const data = await createPlannedPlacementFromMeetings(boardId, payload, [{ day, start_time: start, end_time: end }]);
  if (!data) return null;
  S.undoStack.push({
    type: 'create', placement_id: data.placement.id, board_id: boardId,
    term_section_id: data.placement.term_section_id,
    day, start_time: start, end_time: end, room: '',
  });
  S.redoStack = [];
  updateUndoRedoButtons();
  await loadAndRenderPane(paneIdx);
  await refreshBoardsSummary();
  await loadSidebarBudget();
  return data;
}

async function createPlannedPlacementFromCandidate(candidate, payload) {
  const boardId = S.panes[candidate.paneIdx]?.boardId;
  if (boardId !== candidate.boardId || candidate.paneIdx >= paneCount()) return null;
  const meetings = createAssistCandidateMeetings(candidate).map(meeting => ({
    day: meeting.day,
    start_time: meeting.start,
    end_time: meeting.end,
  }));
  if (!boardId || !meetings.length) {
    notify.warning(IS_AR ? 'اختر خانة فارغة' : 'Choose an empty slot');
    return null;
  }
  const data = await createPlannedPlacementFromMeetings(boardId, payload, meetings);
  if (!data) return null;
  const placements = Array.isArray(data.placements) && data.placements.length
    ? data.placements
    : [data.placement].filter(Boolean);
  if (placements.length > 1) {
    S.undoStack.push({
      type: 'bundle_create',
      placement_ids: placements.map(item => item.id),
      board_id: boardId,
      payload: {
        course_code: payload.course_code,
        course_key: payload.course_key || payload.course_code,
        course_name: payload.course_name || payload.course_code,
        section_label: payload.section_label,
        max_per_section: payload.max_per_section || 40,
      },
      meetings,
      label: createAssistLabel(payload),
      english_pattern: globalThis.TimetableMeetingPolicy?.isEnglish(payload) || false,
    });
  } else if (placements[0]) {
    S.undoStack.push({
      type: 'create',
      placement_id: placements[0].id,
      board_id: boardId,
      term_section_id: placements[0].term_section_id,
      day: meetings[0].day,
      start_time: meetings[0].start_time,
      end_time: meetings[0].end_time,
      room: '',
    });
  }
  S.redoStack = [];
  updateUndoRedoButtons();
  await loadAndRenderPane(candidate.paneIdx);
  await refreshBoardsSummary();
  await loadSidebarBudget();
  return data;
}

async function applyCreateAssistToCell(paneIdx, cell) {
  if (!S.createAssist.active || !cell?.dataset.createAssist || !S.createAssist.payload) return false;
  const key = cell.dataset.createAssistKey || '';
  const candidate = key ? S.createAssist.candidates.get(key) : null;
  const data = candidate
    ? await createPlannedPlacementFromCandidate(candidate, S.createAssist.payload)
    : await createPlannedPlacementFromCell(paneIdx, cell, S.createAssist.payload);
  if (data) clearCreateSectionAssist();
  return true;
}

async function onCellDrop(paneIdx, cell, e) {
  e.preventDefault();
  const assist = { ...S.slotAssist };
  const row = cell.closest('.week-grid') ? weekRowAt(cell, e) : null;
  let dropCandidate = assist.active && cell?.dataset.slotAssistKey
    ? assist.candidates.get(cell.dataset.slotAssistKey)
    : null;
  clearSlotAssist();
  cell.classList.remove('drop-valid', 'drop-warning', 'drop-critical');
  let payload;
  try { payload = JSON.parse(e.dataTransfer.getData('text/plain')); } catch { return; }

  if (payload.type === 'create_planned') {
    // A week's rows do not say how long the section's class is: its own
    // targets are shown to choose from.
    if (row && !globalThis.TimetableMeetingPolicy?.isEnglish(payload)) {
      beginCreateSectionAssist(payload);
      return;
    }
    await createPlannedPlacementFromCell(paneIdx, cell, payload);
    clearCreateSectionAssist();
    return;
  }
  if (payload.type !== 'move' || !payload.placement_id) return;
  // Let go in its own cell, on itself or on a class beside it, nothing moves.
  if (!row && standsIn(cell, payload.placement_id)) return;
  // Before the drag's own suggestions begin, those of the class selected show.
  if (String(assist.placementId) !== String(payload.placement_id)) {
    assist.active = false;
    dropCandidate = null;
  }

  const day = cell.dataset.day;
  const time = row ? weekDropTime(paneIdx, day, row, findPlacement(payload.placement_id)?.placement, dropCandidate) : cell.dataset;
  if (!time) return;
  const { start, end } = time;
  // The suggestion for that time, not for the first row of the class dropped on.
  if (row) dropCandidate = (assist.active && assist.paneIdx === paneIdx && assist.candidates.get(slotAssistKey(assist.kind, day, start))) || null;
  await applyCandidateMove({
    placementId: payload.placement_id,
    targetPaneIdx: paneIdx,
    sourcePaneIdx: Number.isFinite(payload.source_pane) ? payload.source_pane : paneIdx,
    candidate: dropCandidate,
    day,
    start,
    end,
    unjudged: suggestedUnjudged(payload.placement_id, moveTime({ day, start })),
  });
}

async function refreshBoardsSummary() {
  const scenarioId = S.scenarioId;
  if (!scenarioId) return false;
  const scenarioRevision = splitScenarioRevision;
  const revision = ++boardSummaryRevision;
  const bdata = await api(`/ops/tw/boards/?scenario_id=${scenarioId}`);
  if (scenarioId !== S.scenarioId || scenarioRevision !== splitScenarioRevision
      || revision !== boardSummaryRevision) return false;
  if (bdata && bdata.boards) {
    S.boards = bdata.boards;
    S.scenarioSummary = bdata.scenario_summary || null;
    S.crossBoardClashCount = Number(bdata.cross_board_clashes || 0);
    S.crossBoardAffectedCount = Number(bdata.cross_board_affected_students || 0);
    updateAggregateMetrics();
    renderSlotBar();
  }
  // A heavy preview on the server's lane: a write never waits for it, and the
  // panes repaint when it arrives (a burst of writes asks once).
  loadPlanLens({ rerender: true });
  // So are the student groups; the ones drawn stay (readSplitGroups).
  S.studentGroups.data += 1;
  readSplitGroups();
  // Invalidate capacity cache and refresh the panels if open — mutations
  // may have changed conflict counts and capacity deltas.
  RP.capacity = {};
  RP.studentBlockers = {
    token: RP.studentBlockers.token + 1,
    scenarioId: null,
    data: null,
    activeCourse: RP.studentBlockers.activeCourse,
  };
  RP.fixQueue.cache = {};
  RP.fixQueue.unread = {};
  RP.fixQueue.items = [];
  forgetExactVerdicts();
  RP.fixQueue.token += 1;
  RP.builder.token += 1;
  RP.builder.resolverToken += 1;
  RP.builder.readiness = null;
  RP.builder.actions = [];
  RP.builder.activeAction = null;
  RP.builder.resolver = null;
  RP.builder.roomCache = {};
  RP.builder.studentCache = {};
  if (RP.open) renderRpanel();
  if (BP.open) renderBpanel();
  return !!(bdata && bdata.boards);
}

/* ── Cross-pane sync-hover (direct DOM) ── */
function broadcastHover(sourcePaneIdx, day, start) {
  for (let i = 0; i < paneCount(); i++) {
    if (i === sourcePaneIdx) continue;
    const el = paneEl(i);
    if (!el) continue;
    el.querySelectorAll('.cell.sync-hover').forEach(c => c.classList.remove('sync-hover'));
    if (day && start) {
      const sel = `.cell[data-day="${day}"][data-start="${start}"]`;
      el.querySelectorAll(sel).forEach(c => c.classList.add('sync-hover'));
    }
  }
  $('twsStatusHover').textContent = IS_AR
    ? `المؤشر: ${day && start ? `${DAY_LABELS[DAYS.indexOf(day)] || day} ${start}` : '—'}`
    : (day && start) ? `Hovered ${day}/${start}` : 'Hovered —';
}

/* ── Layout ── */
function paneSlotSnapshot() {
  const q = $('twsQuad');
  if (!q) return [];
  return Array.from(q.children)
    .filter(el => el.classList && el.classList.contains('tws-pane'))
    .map(el => ({ el, idx: el.dataset.idx }));
}

function restorePaneSlots(slots) {
  const q = $('twsQuad');
  if (!q || !Array.isArray(slots)) return;
  slots.forEach(slot => {
    if (!slot || !slot.el) return;
    slot.el.dataset.idx = String(slot.idx);
    q.appendChild(slot.el);
  });
}

function updateMaximiseButtons() {
  const restore = !!S.maximised;
  document.querySelectorAll('[data-action="maximise"]').forEach(btn => {
    btn.textContent = restore ? '⤡' : '⤢';
    btn.classList.toggle('active', restore);
    btn.setAttribute('aria-label', restore ? T.restorePanes : T.maximisePane);
    btn.title = restore ? T.restorePanes : T.maximisePane;
  });
}

function restoreMaximisedPane(layoutOverride = null) {
  const snap = S.maximised;
  if (!snap) return false;
  S.maximised = null;
  if (Array.isArray(snap.panes)) S.panes = snap.panes;
  restorePaneSlots(snap.domSlots);
  const cols = layoutOverride?.cols || snap.cols || 2;
  const rows = layoutOverride?.rows || snap.rows || 2;
  applyLayout(cols, rows, { keepMaximisedState: true });
  for (let i = 0; i < paneCount(); i++) {
    const p = S.panes[i];
    if (!p || !p.boardId || !p.boardData) renderPaneEmpty(i);
    else renderPane(i);
  }
  updateMaximiseButtons();
  return true;
}

// Apply an arbitrary C×R layout (clamped to [1..4] on each axis). Viewport
// fit is enforced by the picker before this is called, but we clamp again
// defensively so programmatic callers (shortcuts, maximise) never wedge a
// shape that can't render.
function applyLayout(cols, rows, opts = {}) {
  const c = Math.max(1, Math.min(4, cols | 0));
  const r = Math.max(1, Math.min(4, rows | 0));
  if (S.maximised && !opts.keepMaximisedState) {
    restoreMaximisedPane({ cols: c, rows: r });
    return;
  }
  const prev = paneCount();
  if (prev !== c * r && (S.slotAssist.active || S.createAssist.active)) clearPlacementSelection();
  S.cols = c; S.rows = r;
  const q = $('twsQuad');
  q.style.setProperty('--tws-cols', String(c));
  q.style.setProperty('--tws-rows', String(r));
  // Toggle pane visibility via `hidden` so CSS grid packs only the visible
  // ones. data-idx stays stable so paneEl(i) / S.panes[i] stay in sync.
  const count = c * r;
  document.querySelectorAll('#twsQuad .tws-pane').forEach(el => {
    const i = Number(el.dataset.idx);
    el.hidden = i >= count;
  });
  // Update trigger label + status ribbon.
  const lbl = $('twsLayoutTriggerLbl');
  if (lbl) lbl.textContent = repairCode(`${c}×${r}`);
  const sl = $('twsStatusLayout');
  if (sl) sl.textContent = IS_AR ? `التخطيط ${ltrIsolate(`${c}×${r}`)}` : `Layout ${c}×${r}`;
  // Growing the pane count? Seed the newly-visible slots with unused
  // boards and render them.
  if (prev && count > prev) {
    const used = new Set(S.panes.filter(p => p.boardId).map(p => p.boardId));
    for (let i = 0; i < count; i++) {
      if (!S.panes[i].boardId) {
        const next = S.boards.find(b => !used.has(b.id));
        if (next) { S.panes[i].boardId = next.id; used.add(next.id); }
      }
    }
    renderSlotBar();
    for (let i = 0; i < count; i++) loadAndRenderPane(i);
  } else {
    // Shrinking or same shape — still redraw the boards bar since the
    // slot count it shows is derived from paneCount().
    renderSlotBar();
  }
  updateMaximiseButtons();
}
function maximisePane(idx) {
  if (S.maximised) {
    restoreMaximisedPane();
    return;
  }
  S.maximised = {
    cols: S.cols,
    rows: S.rows,
    panes: S.panes.slice(),
    domSlots: paneSlotSnapshot(),
  };
  if (idx !== 0) {
    // Swap the whole DOM slots (node + data-idx) so paneEl(i) keeps
    // returning the element that holds pane state i. Previously only the
    // S.panes array was swapped, which left data-idx stale and broke
    // every subsequent paneEl() lookup.
    const a = paneEl(0), b = paneEl(idx);
    if (a && b) {
      const aSibling = a.nextSibling;
      b.parentNode.insertBefore(a, b);
      if (aSibling === b) b.parentNode.appendChild(b);
      else b.parentNode.insertBefore(b, aSibling);
      a.dataset.idx = String(idx);
      b.dataset.idx = '0';
    }
    const tmp = S.panes[0]; S.panes[0] = S.panes[idx]; S.panes[idx] = tmp;
  }
  applyLayout(1, 1, { keepMaximisedState: true });
  for (let i = 0; i < paneCount(); i++) renderPane(i);
  updateMaximiseButtons();
}

/* ── Matrix layout picker ──
   Builds a 4×4 grid of cells inside #twsLayoutMatrix. Hovering a cell at
   (c,r) highlights the (1..c × 1..r) region so the user sees exactly what
   layout they're about to pick. Clicking commits with applyLayout(c,r).
   Viewport fit is re-evaluated every time the dropdown opens — cells that
   won't fit get `.disabled` + are not clickable. */
function initLayoutMatrix() {
  const matrix = $('twsLayoutMatrix');
  const dropdown = $('twsLayoutDropdown');
  const trigger = $('twsLayoutTrigger');
  const caption = $('twsLayoutCaption');
  if (!matrix || !dropdown || !trigger) return;

  // Build 4×4 = 16 cells, tagged with their 1-based (c,r) coord.
  matrix.innerHTML = '';
  for (let r = 1; r <= 4; r++) {
    for (let c = 1; c <= 4; c++) {
      const cell = document.createElement('div');
      cell.className = 'tws-layout-cell';
      cell.dataset.c = String(c);
      cell.dataset.r = String(r);
      cell.setAttribute('role', 'gridcell');
      cell.setAttribute('aria-label', repairCode(`${c}×${r}`));
      matrix.appendChild(cell);
    }
  }
  const cells = Array.from(matrix.children);

  function setCaption(c, r, disabled) {
    if (!caption) return;
    const size = repairCode(`${c}×${r}`);
    if (disabled) {
      caption.innerHTML = `<span class="warn">${esc(size)} — ${LANGUAGE_CODE === 'ar' ? 'لا يتسع للشاشة' : 'too big for screen'}</span>`;
    } else {
      caption.textContent = `${size} (${c * r} ${LANGUAGE_CODE === 'ar' ? 'لوحات' : 'panes'})`;
    }
  }

  function refreshDisabled() {
    const maxC = viewportMaxCols(), maxR = viewportMaxRows();
    cells.forEach(cell => {
      const c = Number(cell.dataset.c), r = Number(cell.dataset.r);
      cell.classList.toggle('disabled', c > maxC || r > maxR);
    });
  }

  function highlight(c, r) {
    cells.forEach(cell => {
      const cc = Number(cell.dataset.c), cr = Number(cell.dataset.r);
      cell.classList.toggle('hover', cc <= c && cr <= r);
    });
  }

  function openDropdown() {
    refreshDisabled();
    dropdown.hidden = false;
    trigger.setAttribute('aria-expanded', 'true');
    highlight(S.cols, S.rows);
    setCaption(S.cols, S.rows, false);
  }
  function closeDropdown() {
    dropdown.hidden = true;
    trigger.setAttribute('aria-expanded', 'false');
    highlight(0, 0);
  }

  trigger.addEventListener('click', (e) => {
    e.stopPropagation();
    if (dropdown.hidden) openDropdown(); else closeDropdown();
  });
  // Close on outside click.
  document.addEventListener('click', (e) => {
    if (dropdown.hidden) return;
    if (!e.target.closest('#twsLayoutPicker')) closeDropdown();
  });
  // Close on Escape.
  dropdown.addEventListener('keydown', (e) => {
    if (e.key === 'Escape') { closeDropdown(); trigger.focus(); }
  });

  matrix.addEventListener('mousemove', (e) => {
    const cell = e.target.closest('.tws-layout-cell');
    if (!cell) return;
    const c = Number(cell.dataset.c), r = Number(cell.dataset.r);
    const disabled = cell.classList.contains('disabled');
    highlight(disabled ? 0 : c, disabled ? 0 : r);
    setCaption(c, r, disabled);
  });
  matrix.addEventListener('mouseleave', () => {
    highlight(S.cols, S.rows);
    setCaption(S.cols, S.rows, false);
  });
  matrix.addEventListener('click', (e) => {
    const cell = e.target.closest('.tws-layout-cell');
    if (!cell || cell.classList.contains('disabled')) return;
    const c = Number(cell.dataset.c), r = Number(cell.dataset.r);
    applyLayout(c, r);
    closeDropdown();
  });

  // Re-evaluate viewport fit on resize — if the current layout no longer
  // fits, shrink to the largest that does.
  window.addEventListener('resize', () => {
    const maxC = viewportMaxCols(), maxR = viewportMaxRows();
    if (S.cols > maxC || S.rows > maxR) {
      applyLayout(Math.min(S.cols, maxC), Math.min(S.rows, maxR));
    }
    if (!dropdown.hidden) refreshDisabled();
  });
}

/* ── Presets ── */
function applyPreset(name) {
  if (!S.boards.length) return;
  clearPlacementSelection();
  if (name === 'first4') {
    for (let i = 0; i < paneCount(); i++) S.panes[i].boardId = S.boards[i] ? S.boards[i].id : null;
  } else if (name === 'cross') {
    const sorted = [...S.boards].sort((a, b) => (b.critical || 0) - (a.critical || 0));
    for (let i = 0; i < paneCount(); i++) S.panes[i].boardId = sorted[i] ? sorted[i].id : null;
  }
  for (const p of S.panes) { resetPaneGroup(p); p.boardData = null; }
  renderSlotBar();
  for (let i = 0; i < paneCount(); i++) loadAndRenderPane(i);
}

/* ── Right inspector panel ── */
function toggleRpanel(force) {
  RP.open = (typeof force === 'boolean') ? force : !RP.open;
  const body = $('twsBody');
  const btn = $('twsRpanelToggle');
  const panel = $('twsRpanel');
  body.classList.toggle('rp-open', RP.open);
  if (btn) {
    btn.classList.toggle('primary', RP.open);
    btn.setAttribute('aria-expanded', String(RP.open));
  }
  if (panel) panel.setAttribute('aria-hidden', String(!RP.open));
  if (RP.open) renderRpanel();
}
function closeRpanel({ focusTrigger = false } = {}) {
  if (!RP.open) return;
  toggleRpanel(false);
  if (focusTrigger) document.querySelector('#twsViewMenu > summary')?.focus();
}
function setRpanelTab(tab) {
  RP.tab = tab;
  document.querySelectorAll('.tws-rpanel-tab').forEach(t => {
    t.classList.toggle('active', t.dataset.tab === tab);
  });
  renderRpanel();
}
function aggregateVisibleBoardsData() {
  // Collect conflicts + placements across every pane whose board is loaded.
  // Dedupe by board so the same board shown in two panes only counts once.
  const seen = new Set();
  const items = [];
  S.panes.forEach((p, i) => {
    if (!p.boardData || !p.boardId || seen.has(p.boardId)) return;
    seen.add(p.boardId);
    items.push({
      paneIdx: i,
      boardId: p.boardId,
      boardLabel: boardName((S.boards.find(b => b.id === p.boardId) || {}).label) || '—',
      data: p.boardData,
      conflicts: p.boardData.conflicts || {},
    });
  });
  return items;
}
/* A tab starts empty: the list of the last one never stands under its name,
   also while its own answers are on their way. */
function startTab(panel, body, meta = null) {
  if (panel.drawn === panel.tab) return;
  panel.drawn = panel.tab;
  body.innerHTML = `<div class="tws-empty-state"><span class="ic">◌</span>${IS_AR ? 'جارٍ التحميل…' : 'Loading…'}</div>`;
  if (meta) meta.textContent = '';
}
function renderRpanel() {
  if (!RP.open) return;
  const body = $('twsRpanelBody');
  if (!body) return;
  startTab(RP, body);
  if (RP.tab === 'issues') renderRpanelIssues(body);
  else if (RP.tab === 'students') renderRpanelStudentBlockers(body);
  else if (RP.tab === 'capacity') renderRpanelCapacity(body);
  else if (RP.tab === 'repair') renderRpanelRepair(body);
  else if (RP.tab === 'selection') renderRpanelSelection(body);
  showUnjudgedMove();
}

/* Opened first and turned to its tab after that, the panel would ask the server for the
   lists of the tab it was on. */
function openRpanelOn(tab) {
  setRpanelTab(tab);
  if (!RP.open) toggleRpanel(true);
}
function openSelectionInspector() {
  openRpanelOn('selection');
}

function teacherRuleWhen(row) {
  if (!row?.start || !row?.end) return '';
  return IS_AR ? SPLIT_MOVE_WORDS.when(row.day || '', row.start, row.end).trim() : `${row.day || ''} ${ltrIsolate(`${row.start}–${row.end}`)}`.trim();
}

function issueRowIds(row) {
  return (row?.ids || [row?.placement_a_id, row?.placement_b_id]).filter(id => id != null);
}

// The server decides an overlap's severity once (H15): critical when it is
// same-course or leaves students with no clash-free pair of sections, a
// warning when they can route round it. A row without one stays critical.
function isWarningOverlap(row) {
  return row?.severity === 'warning';
}

function addPlacementIssue(map, id, issue) {
  const key = String(id);
  const list = map.get(key) || [];
  list.push(issue);
  map.set(key, list);
}

function placementIssuesFromMap(map, placementId) {
  return map.get(String(placementId)) || [];
}

function placementIssueMap(conflicts, boardId) {
  const map = new Map();
  const kinds = PAGE_WORDS.issue;
  const sectionsOf = row => (row.sections || []).map(repairCode).join(' / ');
  (conflicts.overlaps || []).forEach(row => {
    const shared = row.shared_students != null ? ` | ${PAGE_WORDS.bothCourses(row.shared_students)}` : '';
    issueRowIds(row).forEach(id => addPlacementIssue(map, id, {
      kind: kinds.overlap,
      tone: isWarningOverlap(row) ? 'warn' : 'critical',
      title: sectionsOf(row) || kinds.overlap,
      detail: `${serverSaid(row.detail || '')}${shared}`,
    }));
  });
  (conflicts.instructor_clashes || []).forEach(row => {
    issueRowIds(row).forEach(id => addPlacementIssue(map, id, {
      kind: kinds.instructor,
      tone: 'critical',
      title: `${row.instructor ? SPLIT_MOVE_WORDS.evidence(row.instructor) : (IS_AR ? 'المدرس' : 'Instructor')} | ${sectionsOf(row)}`,
      detail: serverSaid(row.detail || ''),
    }));
  });
  (conflicts.room_clashes || []).forEach(row => {
    issueRowIds(row).forEach(id => addPlacementIssue(map, id, {
      kind: kinds.room,
      tone: 'warn',
      title: `${row.room ? repairCode(row.room) : (IS_AR ? 'القاعة' : 'Room')} | ${sectionsOf(row)}`,
      detail: serverSaid(row.detail || ''),
    }));
  });
  (conflicts.teacher_rule_violations || []).forEach(row => {
    issueRowIds(row).forEach(id => addPlacementIssue(map, id, {
      kind: TEACHER_RULE_KIND,
      tone: 'warn',
      title: `${SPLIT_MOVE_WORDS.evidence(row.instructor || '—')} | ${ltrIsolate(row.section || '')}`,
      detail: teacherRuleWhen(row) || serverSaid(row.detail || ''),
    }));
  });
  (conflicts.cross_board || []).forEach(row => {
    const isBoardA = String(row.board_a_id) === String(boardId);
    const isBoardB = String(row.board_b_id) === String(boardId);
    if (!isBoardA && !isBoardB) return;
    const otherSection = isBoardA ? row.section_b : row.section_a;
    const otherBoard = isBoardA ? row.board_b_label : row.board_a_label;
    issueRowIds(row).forEach(id => addPlacementIssue(map, id, {
      kind: kinds.cross,
      tone: 'cross',
      title: PAGE_WORDS.versus(isBoardA ? row.section_a : row.section_b, otherSection),
      detail: [
        PAGE_WORDS.bothCourses(row.overlap_count || 0),
        `${IS_AR ? 'بين هذه اللوحة و' : 'across boards with '}${otherBoard ? SPLIT_MOVE_WORDS.evidence(otherBoard) : (IS_AR ? 'لوحة أخرى' : 'Other board')}`,
        ...(row.time ? [serverSaid(row.time)] : []),
      ].join(' | '),
    }));
  });
  return map;
}

function readinessConsoleHtml(readiness) {
  if (!readiness) {
    return `<div class="tws-builder-console loading">${IS_AR ? 'جاري فحص الجاهزية...' : 'Checking readiness...'}</div>`;
  }
  const blockers = readiness.blockers || [];
  const warnings = readiness.warnings || [];
  const ready = !!readiness.ready;
  const rows = [
    { label: IS_AR ? 'الحواجز' : 'Blockers', value: blockers.length, tone: blockers.length ? 'block' : 'ok' },
    { label: IS_AR ? 'تحذيرات' : 'Warnings', value: warnings.length, tone: warnings.length ? 'warn' : 'ok' },
    { label: IS_AR ? 'النشر' : 'Publish', value: ready ? (IS_AR ? 'جاهز' : 'Ready') : (IS_AR ? 'غير جاهز' : 'Blocked'), tone: ready ? 'ok' : 'block' },
  ];
  const details = [...blockers.slice(0, 3).map(text => ({ tone: 'block', text })), ...warnings.slice(0, 2).map(text => ({ tone: 'warn', text }))];
  return `<div class="tws-builder-console ${ready ? 'ready' : 'blocked'}">
    <div class="tws-builder-title">${IS_AR ? 'فحص الجاهزية' : 'Readiness console'}</div>
    <div class="tws-builder-kpis">
      ${rows.map(row => `<span class="${row.tone}"><b>${esc(row.value)}</b>${esc(row.label)}</span>`).join('')}
    </div>
    ${details.length
      ? `<div class="tws-builder-notes">${details.map(d => `<div class="${d.tone}">${safeHtml`${saidHtml(serverSaid(d.text))}`}</div>`).join('')}</div>`
      : `<div class="tws-builder-notes"><div class="ok">${IS_AR ? 'لا توجد حواجز نشر حالياً.' : 'No publish blockers right now.'}</div></div>`}
  </div>`;
}

function builderActionKey(action) {
  return [
    action?.kind || '',
    action?.board_id || '',
    action?.course_code || '',
    (action?.placement_ids || []).join(','),
    action?.title || '',
  ].join('|');
}

function actionPlacementIds(action) {
  return (action?.placement_ids || [])
    .map(v => parseInt(v))
    .filter(Number.isFinite);
}

function isRoomGuidedAction(action) {
  return ['room_clash', 'unassigned_room'].includes(action?.kind || '');
}

function isTimeGuidedAction(action) {
  return ['student_time_clash', 'instructor_clash'].includes(action?.kind || '');
}

function actionCardHtml(action, idx) {
  const ids = (action.placement_ids || []).join(',');
  const severity = action.severity || 'warn';
  const board = action.board_label ? `<span>${esc(boardName(action.board_label))}</span>` : '';
  const course = action.course_code ? `<span>${esc(action.course_code)}</span>` : '';
  const active = RP.builder.activeAction && builderActionKey(RP.builder.activeAction) === builderActionKey(action) ? ' active' : '';
  return `<div class="tws-builder-action ${severity}${active}" data-action-idx="${idx}" data-placement-ids="${esc(ids)}" data-kind="${esc(action.kind || '')}">
    <div class="tws-builder-action-main">
      <b>${safeHtml`${saidHtml(serverSaid(action.title || ''))}`}</b>
      <em>${esc(serverSaid(action.cta || ''))}</em>
    </div>
    <div class="tws-builder-action-detail">${safeHtml`${saidHtml(serverSaid(action.detail || ''))}`}</div>
    <div class="tws-builder-action-meta">${board}${course}<span>${esc(serverSaid(action.kind || ''))}</span></div>
  </div>`;
}

function renderBuilderActionsHtml(actions) {
  if (!actions) {
    return `<div class="tws-fix-empty">${IS_AR ? 'جاري ترتيب الخطوات التالية...' : 'Ranking next actions...'}</div>`;
  }
  if (!actions.length) {
    return `<div class="tws-fix-empty">${IS_AR ? 'لا توجد خطوات عاجلة.' : 'No urgent builder actions.'}</div>`;
  }
  return actions.slice(0, 8).map(actionCardHtml).join('');
}

async function ensureActionBoardVisible(action) {
  const boardId = parseInt(action?.board_id);
  if (!Number.isFinite(boardId)) return null;
  for (let i = 0; i < paneCount(); i++) {
    if (S.panes[i]?.boardId === boardId) return i;
  }
  let targetPane = -1;
  for (let i = 0; i < paneCount(); i++) {
    if (!S.panes[i]?.boardId) {
      targetPane = i;
      break;
    }
  }
  if (targetPane < 0 && Number.isFinite(S.selectedPaneIdx) && S.selectedPaneIdx >= 0 && S.selectedPaneIdx < paneCount()) {
    targetPane = S.selectedPaneIdx;
  }
  if (targetPane < 0) targetPane = 0;
  await setPaneBoard(targetPane, boardId);
  return targetPane;
}

function selectPlacementForGuidance(placementId, paneIdx) {
  openWeeksOf(p => String(p.id) === String(placementId));
  document.querySelectorAll('.tws-pane .cell.selected').forEach(c => c.classList.remove('selected'));
  const sourceCell = document.querySelector(`.tws-pane .cell[data-placement-id="${placementId}"]`);
  if (sourceCell) {
    sourceCell.classList.add('selected');
    sourceCell.scrollIntoView({ behavior: 'smooth', block: 'center' });
  }
  S.selectedPaneIdx = paneIdx;
  S.selectedPlacementId = placementId;
}

function roomCodeKey(roomCode) {
  return String(roomCode || '').trim().toUpperCase();
}

function roomIsAssignable(room) {
  return !!room?.available
    && room.fits_type !== false
    && room.fits_gender !== false
    && room.fits_capacity !== false;
}

/* Owner ruling 2026-10-20: a manual edit is allowed with any clash, and the
   clash is shown. A room that fits the section (type, gender, seats) may be
   assigned by hand even when another section holds it at that time: that is
   a room clash, not a misfit. Suggestions and bulk passes still pick only free
   rooms (roomIsAssignable). */
function roomIsOccupied(room) {
  return Array.isArray(room?.occupied_by) && room.occupied_by.length > 0;
}

function roomFitsSection(room) {
  return !!room
    && (!!room.available || roomIsOccupied(room))
    && room.fits_type !== false
    && room.fits_gender !== false
    && room.fits_capacity !== false;
}

/* Clashes a manual edit kept: critical issues plus room double-bookings (a
   multi-meeting create reports its room clashes per meeting, in items). */
function manualConflictCount(validation) {
  const v = validation || {};
  const roomClashes = Array.isArray(v.room_clashes)
    ? v.room_clashes.length
    : (Array.isArray(v.items) ? v.items.reduce((n, item) => n + (item?.room_clashes?.length || 0), 0) : 0);
  return Number(v.critical_count || 0) + roomClashes;
}

function roomIsScheduleClean(room) {
  return roomIsAssignable(room)
    && (room.schedule_clean ?? room.slot_clean) !== false
    && (room.policy_clean ?? true) !== false
    && room.department_fit !== false
    && Number(room.validation?.critical_count || 0) === 0
    && Number(room.validation?.warning_count || 0) === 0;
}

function bestRoomCandidate(roomData, currentRoom) {
  const rooms = roomData?.candidates || [];
  const current = roomCodeKey(currentRoom);
  return rooms.find(room => roomIsScheduleClean(room) && roomCodeKey(room.room_code) !== current)
    || rooms.find(room => roomIsAssignable(room) && roomCodeKey(room.room_code) !== current)
    || rooms.find(room => roomIsScheduleClean(room))
    || rooms.find(room => roomIsAssignable(room))
    || null;
}

function guidedSlotFromPlacement(placement) {
  return {
    label: PAGE_WORDS.currentSlot,
    day: placement.day,
    start: placement.start_time,
    end: placement.end_time,
  };
}

function guidedSlotFromCandidate(candidate) {
  return {
    label: splitSlotLabel(candidate),
    day: candidate.day,
    start: candidate.start,
    end: candidate.end,
  };
}

async function roomCandidatesForGuidedSlot(placementId, slot) {
  const key = roomCacheKey(placementId, slot);
  if (RP.builder.roomCache[key]) return RP.builder.roomCache[key];
  const qs = new URLSearchParams({ day: slot.day, start_time: slot.start, end_time: slot.end });
  const data = await api(`/ops/tw/placements/${placementId}/room-candidates/?${qs.toString()}`, { _preview: true });
  if (data) RP.builder.roomCache[key] = data;
  return data;
}

function guidedCandidateRank(item) {
  const c = item?.candidate || {};
  return quickFixCandidateRank(c);
}

function guidedRoomRank(item) {
  const room = item?.room || {};
  return (
    (roomIsAssignable(room) ? 100000 : 0)
    + (roomIsScheduleClean(room) ? 20000 : 0)
    - Number(room.score || 0)
  );
}

async function buildGuidedRoomResolver(action, locatedItems) {
  const options = [];
  await Promise.all(locatedItems.map(async item => {
    const slot = guidedSlotFromPlacement(item.placement);
    const roomData = await roomCandidatesForGuidedSlot(item.placement.id, slot);
    const room = bestRoomCandidate(roomData, item.placement.room);
    if (!room) return;
    options.push({
      status: 'ready',
      mode: 'room',
      action,
      placementId: item.placement.id,
      paneIdx: item.paneIdx,
      placement: item.placement,
      slot,
      room,
      roomData,
    });
  }));
  if (!options.length) {
    return {
      status: 'empty',
      mode: 'room',
      action,
      message: IS_AR ? 'لا توجد قاعة متاحة للشعبة المتأثرة.' : 'No available room candidate was found for the affected section.',
    };
  }
  options.sort((a, b) => guidedRoomRank(b) - guidedRoomRank(a));
  return options[0];
}

/* The moves that would solve a time clash are compared first, class by class. Then the class
   with the best one is analysed, and offered is its best time that the analysis has nothing
   against. With none left, the next class has its turn. The class is selected for that while
   the user leaves the one there that the fix has `chosen`; else it is only asked about. */
async function buildGuidedTimeResolver(action, locatedItems, wanted, chosen) {
  const classes = [];
  let failed = '';
  for (const { placement, paneIdx } of locatedItems) {
    if (isPlacementProtected(placement)) continue;
    const data = await movesToOffer({ placement, paneIdx });
    await slotAnalysisBack();
    if (!wanted()) return null;
    failed = data.failed || failed;
    const candidate = bestVisibleQueueCandidate(paneIdx, placement, data);
    if (candidate) classes.push({ placement, paneIdx, data, candidate });
  }
  classes.sort((a, b) => guidedCandidateRank(b) - guidedCandidateRank(a));
  const left = () => String(S.selectedPlacementId) !== String(chosen);
  for (const { placement, paneIdx, data } of classes) {
    if (!left()) {
      const another = chosen !== placement.id;
      chosen = placement.id;
      selectPlacementForGuidance(chosen, paneIdx);
      beginSlotAssist(paneIdx, chosen, ONE_MEETING);
      if (another && RP.open && RP.tab === 'selection') renderRpanel();
    }
    await slotAnalysisBack();
    if (!wanted()) return null;
    if (left()) await judgeMoves({ placement, paneIdx });
    if (!wanted()) return null;
    const candidate = bestVisibleQueueCandidate(paneIdx, placement, data);
    if (!candidate) continue;
    const slot = guidedSlotFromCandidate(candidate);
    const roomData = await roomCandidatesForGuidedSlot(placement.id, slot);
    return {
      status: 'ready',
      mode: 'time',
      action,
      placementId: placement.id,
      paneIdx,
      placement,
      candidate,
      slot,
      room: bestRoomCandidate(roomData, placement.room),
      roomData,
    };
  }
  return {
    status: 'empty',
    mode: 'time',
    action,
    message: failed ? PAGE_WORDS.movesUnread(failed) : IS_AR
      ? 'لا توجد خانة فارغة ظاهرة تحسّن الوضع وتُطبَّق تلقائياً. اعرض لوحة أخرى أو راجع الشعبة يدوياً.'
      : 'No automatically applicable improving empty slot is visible for this action. Open another board pane or review the section manually.',
  };
}

/* The time a guided fix offers, on the table where the times of its class are shown: with
   what the exact analysis found, where it has solved this time. */
function paintGuidedResolverTarget(resolver) {
  const { placementId, candidate: offered } = resolver;
  const located = findPlacement(placementId);
  if (!located || String(S.slotAssist.placementId) !== String(placementId)) return;
  const { placement, paneIdx } = located;
  const key = slotAssistKey(offered.kind || slotKindForPlacement(placement), offered.day, offered.start);
  const slot = S.slotAssist.candidates.get(key);
  const candidate = candidateExactRepairSolved(slot) ? { ...offered, ...slot, pair: null } : offered;
  S.slotAssist.candidates.set(key, candidate);
  S.slotAssist.pendingMove = { placementId, paneIdx, day: candidate.day, start: candidate.start, end: candidate.end };
  clearSlotAssistDecorations();
  paintSlotAssistCandidates(paneIdx, placement, [...S.slotAssist.candidates.values()].sort(compareOutcomeCandidates), { sticky: true, studentAware: true });
  loadPendingMoveBest(S.slotAssist.pendingMove, placement, candidate);
  const [name, when] = [repairCode(placementShortLabel(placement)), SPLIT_MOVE_WORDS.when(candidate.day, candidate.start, candidate.end)];
  $('twsStatusHover').textContent = `${IS_AR ? `معاينة الحل الموجَّه: نقل ${name} إلى ${when}` : `Guided fix preview ${name} -> ${when}`}: ${splitSlotDetail(candidate)}`;
}

async function focusMissingSectionAction(action) {
  toggleSidebar(true);
  SB.search = action.course_code || '';
  const search = $('twsSectionSearch');
  if (search) search.value = SB.search;
  await loadSidebarBudget();
  const actionKey = String(action.course_key || '').trim().toUpperCase();
  const actionCode = String(action.course_code || '').trim().toUpperCase();
  const target = SB.budget.find(b => {
    const sameCourse = actionKey
      ? String(courseKeyOf(b) || '').toUpperCase() === actionKey
      : (!actionCode || String(b.course_code || '').toUpperCase() === actionCode);
    const remaining = Number(b.remaining_sections ?? Math.max(0, Number(b.planned_sections || 0) - Number(b.used_sections || 0)));
    return sameCourse && remaining > 0;
  });
  if (!target) {
    notify.warning && notify.warning(IS_AR
      ? `لا توجد شعبة مطلوبة لم توضع من ${repairCode(action.course_code) || 'هذا المقرر'}`
      : `No remaining required section was found for ${action.course_code || 'this course'}`);
    return null;
  }
  const payload = createPayloadFromBudgetRow(target);
  beginCreateSectionAssist(payload);
  const required = target.required_meetings_per_section || action.required_meetings_per_section || 1;
  const section = repairCode(createAssistLabel(payload));
  notify.info && notify.info(required > 1
    ? (IS_AR ? `اختر نمطاً كاملاً للشعبة ${section}، اللقاءات: ${required}` : `Select a ranked full ${required}-meeting pattern for ${section}`)
    : (IS_AR ? `اختر خانة مضاءة للشعبة ${section}` : `Select a highlighted slot for ${section}`));
  return payload;
}

async function beginGuidedAction(action) {
  if (!action) return;
  const token = ++RP.builder.resolverToken;
  RP.builder.activeAction = action;
  RP.builder.resolver = { status: 'loading', action };

  const placementIds = actionPlacementIds(action);
  if (!placementIds.length) {
    if (action.kind === 'missing_section' && action.board_id) await ensureActionBoardVisible(action);
    if (token !== RP.builder.resolverToken) return;
    const createPayload = action.kind === 'missing_section'
      ? await focusMissingSectionAction(action)
      : null;
    RP.builder.resolver = {
      status: createPayload ? 'manual' : 'empty',
      action,
      message: action.kind === 'missing_section'
        ? ((action.requires_full_section_pattern && !createPayload)
          ? (IS_AR ? 'يحتاج هذا المقرر إلى وضع الشعبة بكل لقاءاتها معاً، ولا يوضع لقاء واحد منها.' : 'This course needs a complete multi-meeting section pattern; single-slot placement is disabled.')
          : createPayload
          ? (IS_AR ? 'انقر خانة فارغة مضاءة لوضع الشعبة الناقصة.' : 'Click a highlighted empty slot to place the missing required section.')
          : (IS_AR ? 'لا توجد في القائمة الجانبية شعبة مطلوبة لم توضع.' : 'No remaining required section is available in the sidebar budget.'))
        : (IS_AR ? 'تحتاج هذه الخطوة إلى إجراء يدوي قبل تحديد لقاء.' : 'This action needs a manual step before a placement can be selected.'),
    };
    if (RP.open) renderRpanel();
    return;
  }

  await ensureActionBoardVisible(action);
  if (token !== RP.builder.resolverToken) return;

  const locatedItems = guidedItems(action);
  if (!locatedItems.length) {
    RP.builder.resolver = {
      status: 'empty',
      action,
      message: IS_AR ? 'اللقاء المتأثر غير ظاهر بعد. اعرض لوحته ثم حاول مرة أخرى.' : 'The affected placement is not visible yet. Load its board and try again.',
    };
    if (RP.open) renderRpanel();
    return;
  }

  const [first] = locatedItems;
  // While a class is being analysed no move counts as safe: they are compared before.
  if (isTimeGuidedAction(action)) { clearSlotAssist(); clearCreateSectionAssist(); }
  selectPlacementForGuidance(first.placement.id, first.paneIdx);
  setRpanelTab('selection');
  await showGuidedFix(action, locatedItems, first.placement.id);
}

// The classes a guided action is about, as they are on the tables.
function guidedItems(action) {
  return actionPlacementIds(action).map(id => findPlacement(id)).filter(Boolean);
}

/* The exact analysis has something against the move that is offered: the next one takes its
   place. The class on the screen is the user's choice and stays. */
function replaceGuidedMove() {
  const { activeAction: action } = RP.builder;
  RP.builder.resolver = { status: 'loading', action };
  showGuidedFix(action, guidedItems(action));
}

// Looks for the fix and offers it. `chosen`: the class that was selected for it.
async function showGuidedFix(action, locatedItems, chosen) {
  const token = RP.builder.resolverToken;
  const wanted = () => token === RP.builder.resolverToken;
  const resolver = isRoomGuidedAction(action)
    ? await buildGuidedRoomResolver(action, locatedItems)
    : await buildGuidedTimeResolver(action, locatedItems, wanted, chosen);
  if (!wanted()) return;
  RP.builder.resolver = resolver;
  // A class the user has chosen meanwhile stays chosen.
  const selected = id => String(S.selectedPlacementId) === String(id);
  if (resolver.mode === 'room' && resolver.placementId && selected(chosen)) selectPlacementForGuidance(resolver.placementId, resolver.paneIdx);
  if (resolver.mode === 'time' && resolver.candidate) paintGuidedResolverTarget(resolver);
  // No move to offer: the other times of the class, for a choice by hand.
  else if (isTimeGuidedAction(action) && selected(chosen) && !S.slotAssist.active) beginSlotAssist(locatedItems[0].paneIdx, chosen, { sticky: true });
  if (RP.open && RP.tab === 'selection') renderRpanel();
}

function guidedResolverHtml(placement) {
  const resolver = RP.builder.resolver;
  const action = RP.builder.activeAction;
  if (!action || !resolver) return '';
  const ids = actionPlacementIds(action).map(String);
  const selectedMatches = !ids.length || ids.includes(String(placement.id)) || String(resolver.placementId || '') === String(placement.id);
  if (!selectedMatches) return '';

  const title = action.title ? serverSaid(action.title) : (IS_AR ? 'الحل الموجَّه' : 'Guided resolver');
  const detail = serverSaid(action.detail || '');
  // A time is offered with the button that applies it, so not while a class is being analysed.
  if (resolver.status === 'loading' || (resolver.status === 'ready' && resolver.mode === 'time' && S.slotAssist.deepRepairLoading)) {
    return `<div class="tws-guided-resolver loading">
      <div class="tws-guided-head"><b>${IS_AR ? 'الحل الموجَّه' : 'Guided resolver'}</b><span>${IS_AR ? 'قيد العمل' : 'working'}</span></div>
      <div class="tws-guided-title">${safeHtml`${saidHtml(title)}`}</div>
      <div class="tws-guided-detail">${IS_AR ? 'جارٍ إعداد الحل الموجَّه…' : 'Building a guided fix...'}</div>
    </div>`;
  }
  if (resolver.status !== 'ready') {
    return `<div class="tws-guided-resolver warn">
      <div class="tws-guided-head"><b>${IS_AR ? 'الحل الموجَّه' : 'Guided resolver'}</b><span>${IS_AR ? 'يدوي' : 'manual'}</span></div>
      <div class="tws-guided-title">${safeHtml`${saidHtml(title)}`}</div>
      <div class="tws-guided-detail">${safeHtml`${saidHtml(resolver.message || detail || (IS_AR ? 'لا يوجد حل تلقائي جاهز.' : 'No automatic fix is ready.'))}`}</div>
    </div>`;
  }

  const slot = resolver.slot || {};
  const room = resolver.room;
  const roomClean = room ? roomIsScheduleClean(room) : false;
  const roomNote = roomClean ? (IS_AR ? 'جدولها بلا تعارض' : 'clean schedule') : (IS_AR ? 'مناسبة' : 'room fits');
  const roomText = room
    ? `${repairCode(room.room_code)}${room.capacity ? ` | ${PAGE_WORDS.seats(room.capacity)}` : ''}${roomClean || roomIsAssignable(room) ? ` | ${roomNote}` : ''}`
    : (IS_AR ? 'بلا تغيير' : 'No room change suggested');
  const buttonText = resolver.applying ? (IS_AR ? 'جارٍ التطبيق…' : 'Applying...') : (IS_AR ? 'تطبيق الحل الموجَّه' : 'Apply guided fix');
  let impactHtml = '';
  if (resolver.mode === 'time') {
    const c = resolver.candidate || {};
    const before = Number(c.current_student_affected_count || 0);
    const after = Number(c.student_affected_count || c.studentAffected || 0);
    const saved = Number(c.student_improvement || before - after || 0);
    const tags = candidateSignalTags(c).slice(0, 4);
    impactHtml = `<div class="tws-guided-metrics">
      <span><b>${before}</b> ${IS_AR ? 'قبل' : 'before'}</span>
      <span><b>${after}</b> ${IS_AR ? 'بعد' : 'after'}</span>
      <span><b>${safeHtml`${saidHtml(repairCode(saved > 0 ? `-${saved}` : `${saved}`))}`}</b> ${IS_AR ? 'الطلاب' : 'students'}</span>
    </div>
    ${tags.length ? `<div class="tws-fix-tags">${tags.map(tag => `<span>${esc(tag)}</span>`).join('')}</div>` : ''}
    ${safeHtml`${unjudgedHtml(resolver.placementId, moveTime(c))}`}`;
  }
  return `<div class="tws-guided-resolver ready">
    <div class="tws-guided-head"><b>${IS_AR ? 'الحل الموجَّه' : 'Guided resolver'}</b><span>${esc(resolver.mode === 'room' ? (IS_AR ? 'القاعة' : 'room') : (IS_AR ? 'الوقت' : 'time'))}</span></div>
    <div class="tws-guided-title">${safeHtml`${saidHtml(title)}`}</div>
    <div class="tws-guided-detail">${safeHtml`${saidHtml(detail)}`}</div>
    <div class="tws-guided-steps">
      <span><b>1</b>${IS_AR ? 'تحديد' : 'Select'} ${esc(repairCode(placementShortLabel(resolver.placement)))}</span>
      <span><b>2</b>${esc(slot.label || (IS_AR ? 'الخانة' : 'Target'))}${IS_AR ? ':' : ''} ${safeHtml`${saidHtml(SPLIT_MOVE_WORDS.when(slot.day || '', slot.start || '', slot.end || ''))}`}</span>
      <span><b>3</b>${IS_AR ? 'القاعة:' : 'Room'} ${esc(roomText)}</span>
    </div>
    ${impactHtml}
    <button class="tws-btn primary tws-guided-apply" id="twsApplyGuidedFix" ${resolver.applying ? 'disabled' : ''}>${esc(buttonText)}</button>
  </div>`;
}

async function applyGuidedResolver() {
  const resolver = RP.builder.resolver;
  if (!resolver || resolver.status !== 'ready' || resolver.applying) return;
  resolver.applying = true;
  if (RP.open && RP.tab === 'selection') renderRpanel();
  let ok = false, unjudged = '';
  if (resolver.mode === 'room') {
    const data = await applyRoomCandidate(resolver.placementId, resolver.room, resolver.slot);
    ok = data !== null;
  } else {
    const { placementId, candidate } = resolver;
    const why = candidateRegressionReason(candidate) || (candidateIsValidatedSafe(candidate) ? '' : PAGE_WORDS.unchecked);
    const pause = why ? PAGE_WORDS.fixPaused(why) : await lastLook(placementId, candidate, PAGE_WORDS.fixPaused);
    if (pause) notify.warning(pause);
    // Another fix was begun meanwhile, or the timetable has changed.
    if (RP.builder.resolver !== resolver) return;
    if (pause) {
      resolver.applying = false;
      // There may be another move, but not when the analysis failed: then this one can be pressed again.
      if (RP.fixQueue.exact[placementId] || isPlacementProtected(resolver.placement)) replaceGuidedMove();
      if (RP.open && RP.tab === 'selection') renderRpanel();
      return;
    }
    unjudged = unjudgedSaid(placementId, moveTime(candidate));
    const located = findPlacement(placementId);
    const roomCode = resolver.room?.room_code && roomCodeKey(resolver.room.room_code) !== roomCodeKey(located.placement.room)
      ? resolver.room.room_code
      : undefined;
    const data = await applyCandidateMove({
      placementId,
      targetPaneIdx: located.paneIdx,
      sourcePaneIdx: located.paneIdx,
      candidate,
      room: roomCode,
      auto: true,
      unjudged,
    });
    ok = !!data;
  }
  if (ok) {
    const needsGuidedToast = resolver.mode === 'time';
    RP.builder.activeAction = null;
    RP.builder.resolver = null;
    if (needsGuidedToast) sayMoveMade(IS_AR ? 'طُبِّق الحل الموجَّه' : 'Guided fix applied', unjudged);
  } else if (RP.builder.resolver) {
    RP.builder.resolver.applying = false;
    if (RP.open && RP.tab === 'selection') renderRpanel();
  }
}

async function refreshBuilderConsole(body) {
  if (!S.scenarioId || !body) return;
  const token = ++RP.builder.token;
  const readinessBox = body.querySelector('#twsReadinessConsole');
  const actionsBox = body.querySelector('#twsNextActions');
  if (readinessBox) readinessBox.innerHTML = readinessConsoleHtml(RP.builder.readiness);
  if (actionsBox) actionsBox.innerHTML = renderBuilderActionsHtml(RP.builder.actions.length ? RP.builder.actions : null);
  const actionsData = await api(`/ops/tw/scenarios/${S.scenarioId}/builder-actions/?limit=12`);
  if (token !== RP.builder.token || !RP.open || RP.tab !== 'issues') return;
  RP.builder.readiness = actionsData?.readiness || null;
  RP.builder.actions = actionsData?.actions || [];
  if (readinessBox) readinessBox.innerHTML = readinessConsoleHtml(RP.builder.readiness);
  if (actionsBox) {
    actionsBox.innerHTML = renderBuilderActionsHtml(RP.builder.actions);
    const actionCount = body.querySelector('#twsNextActionsCount');
    if (actionCount) actionCount.textContent = String(RP.builder.actions.length);
    actionsBox.querySelectorAll('.tws-builder-action[data-placement-ids]').forEach(card => {
      card.addEventListener('click', () => {
        const action = RP.builder.actions[parseInt(card.dataset.actionIdx || '-1')];
        if (!action) return;
        const ids = actionPlacementIds(action);
        if (ids.length) highlightPlacements(ids);
        beginGuidedAction(action);
      });
    });
  }
}

function collectFixQueuePlacementIds(boards) {
  const ids = new Set();
  boards.forEach(b => {
    (b.conflicts.overlaps || []).forEach(o => (o.ids || []).forEach(id => ids.add(id)));
    (b.conflicts.instructor_clashes || []).forEach(o => (o.ids || []).forEach(id => ids.add(id)));
    (b.conflicts.room_clashes || []).forEach(o => (o.ids || []).forEach(id => ids.add(id)));
    (b.conflicts.cross_board || []).forEach(o => issueRowIds(o).forEach(id => ids.add(id)));
  });
  return Array.from(ids).filter(id => {
    const located = findPlacement(id);
    return located && !isPlacementProtected(located.placement);
  });
}

function moveTargetIsEmpty(paneIdx, placement, candidate) {
  const cell = slotCellForCandidate(paneIdx, candidate, candidate.kind || slotKindForPlacement(placement));
  return !!cell && !cell.classList.contains('filled');
}

// Whether a move can go there: the cell is empty and not blocked.
function moveTargetIsFree(paneIdx, placement, candidate) {
  return moveTargetIsEmpty(paneIdx, placement, candidate) && !splitBlockContext().blocked.has(moveTime(candidate));
}

const moveTime = candidate => `${candidate.day}|${candidate.start}`;

/* What the exact analysis says of a time. It has something `against` it when someone would
   lose a course there, or a rule of the timetable refuses it. That nobody gains is nothing
   against it, for the clash is gone all the same; nor is a time it could not judge: too many
   students, no time left, or no room to put the class in. That one is `unjudged`: the
   sentence with which the page says so. */
const ONLY_FOR_WANT_OF_A_ROOM = ['NO_POLICY_CLEAN_ROOM', 'LOCK_RESPECT'];
function exactVerdict(row) {
  const { worse, unjudged } = PAGE_WORDS;
  const refusals = (row.rejection_reasons || []).map(({ code }) => code);
  const lost = Number(candidateExactRepair(row)?.existing_lost || 0);
  const refused = row.solver_status === 'infeasible' || refusals.some(code => !ONLY_FOR_WANT_OF_A_ROOM.includes(code));
  const against = lost > 0 ? worse.lost(lost) : refused ? worse.noExact : '';
  return against || candidateExactRepairSolved(row) ? { against } : { against, unjudged: unjudged(refusals[0] || row.solver_status) };
}

/* Kept from an analysis of one class: by time, what it says of moving the class there. An
   option that moves a second class as well says nothing of moving this one alone. What was
   found before stays where this analysis could not judge the time. */
function keepExactVerdicts(exact, placementId, data) {
  const before = exact[placementId];
  const verdicts = (data.candidates || []).filter(row => !row.metrics?.generation?.partner).map(row => {
    const time = moveTime({ day: row.day, start: row.start_time });
    const verdict = exactVerdict(row), known = before?.[time];
    return [time, verdict.unjudged && known && !known.unjudged ? known : verdict];
  });
  exact[placementId] = Object.fromEntries(verdicts);
  sayUnjudged();
}
function forgetExactVerdicts() {
  RP.fixQueue.exact = {};
  sayUnjudged();
}

/* '' for a class that has not been analysed since the timetable changed. In one that has, a
   time the analysis says nothing of (it has a limit) is not safe either. */
function exactVerdictAgainst(placement, candidate) {
  const verdicts = RP.fixQueue.exact[placement.id];
  return verdicts ? verdicts[moveTime(candidate)]?.against ?? PAGE_WORDS.unchecked : '';
}

/* ── A suggested move that could not be fully checked ──────────
   Before the press its offer has a line that says so, as soon as the page knows; empty, it is
   not seen (the style sheet). */
const unjudgedSaid = (placementId, time) => RP.fixQueue.exact[placementId]?.[time]?.unjudged || '';
const unjudgedHtml = (placementId, time) => safeHtml`<div class="tws-unjudged" data-placement-id="${placementId}" data-time="${time}">${unjudgedSaid(placementId, time)}</div>`;
function sayUnjudged() {
  document.querySelectorAll('.tws-unjudged').forEach(line => { line.textContent = unjudgedSaid(line.dataset.placementId, line.dataset.time); });
}

/* The same of a move that is made on the table (pressed, dragged or with the keys), if it is one
   that the page suggests. Any other is the planner's own. */
function suggestedUnjudged(placementId, time) {
  const suggested = [...RP.fixQueue.items, RP.builder.resolver].some(offer => offer?.candidate
    && String(offer.placementId) === String(placementId) && moveTime(offer.candidate) === time);
  return suggested ? unjudgedSaid(placementId, time) : '';
}

/* After the press it is said with the notice that the move is made. That is gone in seconds,
   so it stays above the tabs where such moves are made, too: until the timetable changes, and
   while the class stands there. A guided fix on the screen speaks for itself. */
function sayMoveMade(text, unjudged) {
  if (unjudged) notify.warning(text, unjudged);
  else notify.success(text);
}
function keepUnjudgedMove(move) {
  RP.fixQueue.unjudgedMove = move;
  showUnjudgedMove();
}
function showUnjudgedMove() {
  const strip = $('twsUnjudgedMove');
  if (!strip) return;
  const { placementId, day, start, end, unjudged } = RP.fixQueue.unjudgedMove || {};
  const placement = unjudged && findPlacement(placementId)?.placement;
  const shown = placement && placement.day === day && placement.start_time === start
    && ['issues', 'selection'].includes(RP.tab) && !document.querySelector('.tws-guided-resolver.ready');
  strip.innerHTML = shown ? safeHtml`<b>${saidHtml(PAGE_WORDS.moved(placementShortLabel(placement), SPLIT_MOVE_WORDS.when(day, start, end)))}</b> ${unjudged}` : '';
}

/* The exact analysis of a class that need not be selected, unless there is one already.
   Answers why it failed, or ''. */
async function judgeMoves({ placement, paneIdx }) {
  const { exact } = RP.fixQueue;
  let failed = '';
  if (!exact[placement.id]) {
    const times = buildSplitSlotCandidates(paneIdx, placement).length;
    const data = await askExactAnalysis(placement.id, times, ONE_MEETING.moveScope, { _preview: true }, why => { failed = why; });
    if (data) keepExactVerdicts(exact, placement.id, data);
  }
  return failed;
}

/* Before one press makes a move: what the exact analysis has against that very move. If its
   class has not been analysed, that comes first and takes a while, in which the timetable can
   change. A time the analysis could not judge has nothing against it (exactVerdict).
   Answers what to say when the move is not made (`paused` puts the reason into a sentence), or ''. */
async function lastLook(placementId, candidate, paused) {
  const { exact } = RP.fixQueue;
  // Not on the tables any more, or protected since the move was offered: null.
  const movable = () => { const found = findPlacement(placementId); return found && !isPlacementProtected(found.placement) ? found : null; };
  const before = movable();
  const failed = before && await judgeMoves(before);
  if (exact !== RP.fixQueue.exact || RP.fixQueue.changing) return paused(PAGE_WORDS.changed);
  const located = movable();
  if (!located) return IS_AR ? 'لم يعد التطبيق السريع متاحاً لهذه الشعبة.' : 'This section is no longer available for quick apply.';
  if (failed) return PAGE_WORDS.moveUnread(failed);
  const why = exactVerdictAgainst(located.placement, candidate)
    || (moveTargetIsFree(located.paneIdx, located.placement, candidate) ? '' : PAGE_WORDS.taken);
  return why && paused(why);
}

function bestVisibleQueueCandidate(paneIdx, placement, data) {
  const kind = slotKindForPlacement(placement);
  const localBySlot = new Map(
    buildSplitSlotCandidates(paneIdx, placement)
      .map(c => [slotAssistKey(c.kind, c.day, c.start), c])
  );
  const candidates = (data?.candidates || []).map(row => {
    const normal = normaliseStudentAwareCandidate(row);
    const local = localBySlot.get(slotAssistKey(normal.kind || kind, normal.day, normal.start)) || {};
    return { ...local, ...normal, pair: null };
  });
  return candidates
    // (Without a count of its clashes it is a time the server never offers, such as an evening window.)
    .filter(c => c.critical_count != null && moveTargetIsFree(paneIdx, placement, c)
      && candidateIsValidatedSafe(c) && !exactVerdictAgainst(placement, c))
    .sort(compareQuickFixCandidates)[0] || null;
}

function compareFixQueueItems(a, b) {
  return compareQuickFixCandidates(a.candidate, b.candidate);
}

function fixQueueCardHtml(item, idx) {
  const c = item.candidate;
  const before = Number(c.current_student_affected_count || 0);
  const after = Number(c.student_affected_count || c.studentAffected || 0);
  const saved = Number(c.student_improvement || before - after);
  const critical = Number(c.critical_improvement || 0);
  const warning = Number(c.warning_improvement || 0);
  const badge = saved > 0 ? (IS_AR ? SPLIT_MOVE_WORDS.fewer(saved) : `Save ${saved}`)
    : critical > 0 ? (IS_AR ? 'يقلل التعارضات الحرجة' : 'Reduce critical')
    : warning > 0 ? (IS_AR ? 'يقلل التحذيرات' : 'Reduce warning') : SPLIT_MOVE_WORDS.improve;
  const studentDelta = saved > 0 ? `-${saved}` : saved < 0 ? `+${Math.abs(saved)}` : '0';
  const tags = candidateSignalTags(c);
  const tagHtml = tags.length
    ? `<div class="tws-fix-tags">${tags.slice(0, 4).map(tag => `<span>${esc(tag)}</span>`).join('')}</div>`
    : '';
  const tone = slotAssistTone(c);
  return `<div class="tws-fix-card ${tone}" data-fix-idx="${idx}">
    <div class="tws-fix-main">
      <span class="tws-fix-badge">${esc(badge)}</span>
      <b>${esc(item.label)}</b>
      <span>${safeHtml`${saidHtml(SPLIT_MOVE_WORDS.when(c.day, c.start, c.end))}`}</span>
    </div>
    <div class="tws-fix-impact">
      <span>${IS_AR ? 'قبل' : 'Before'} <b>${before}</b></span>
      <span>${IS_AR ? 'بعد' : 'After'} <b>${after}</b></span>
      <span>${IS_AR ? 'الطلاب' : 'Students'} <b>${safeHtml`${saidHtml(repairCode(studentDelta))}`}</b></span>
    </div>
    ${tagHtml}
    <div class="tws-fix-evidence">${safeHtml`${saidHtml(splitSlotDetail(c))}`}</div>
    ${safeHtml`${unjudgedHtml(item.placementId, moveTime(c))}`}
    <div class="tws-fix-card-actions">
      <button type="button" class="tws-mini-action tws-fix-preview" data-fix-idx="${idx}">${IS_AR ? 'معاينة' : 'Preview'}</button>
      <button type="button" class="tws-mini-action tws-fix-apply" data-fix-idx="${idx}">${IS_AR ? 'تطبيق' : 'Apply'}</button>
    </div>
  </div>`;
}

async function refreshFixQueue(boards) {
  const container = $('twsFixQueueBody');
  if (!container) return;
  const placementIds = collectFixQueuePlacementIds(boards).slice(0, 18);
  if (!placementIds.length) {
    container.innerHTML = `<div class="tws-fix-empty">${IS_AR ? 'لا توجد مشاكل قابلة للترتيب في اللوحات المعروضة.' : 'No visible issue placements to rank.'}</div>`;
    $('twsFixQueueCount').textContent = '0';
    return;
  }

  const token = ++RP.fixQueue.token;
  // The reads below take seconds. Meanwhile the panel can show another tab
  // (selecting a placement shows Selection), render the queue again, or drop
  // the cache after a write. After each read, a refresh that is no longer the
  // newest, or whose queue has left the page, stops and writes nothing: no
  // items, count or cards.
  const current = () => token === RP.fixQueue.token && container.isConnected;
  container.innerHTML = `<div class="tws-fix-empty">${IS_AR ? 'جاري حساب أفضل النقلات...' : 'Calculating best moves...'}</div>`;
  // One preview at a time: a burst of up to 18 would fill the server's
  // preview lane and be turned away. When two in a row fail, it is not the
  // class: the others are not asked. They are first the next time.
  const moves = new Map(), unread = id => RP.fixQueue.unread[id] || 0;
  let failed = '', inRow = 0;
  for (const id of [...placementIds].sort((a, b) => unread(a) - unread(b))) {
    const located = findPlacement(id);
    if (!located) continue;
    const data = await movesToOffer(located);
    if (!current()) return;
    moves.set(id, data);
    failed = data.failed || failed;
    inRow = data.failed ? inRow + 1 : 0;
    if (inRow > 1) break;
  }
  await slotAnalysisBack();
  if (!current()) return;

  const items = [];
  placementIds.forEach(id => {
    const located = findPlacement(id);
    if (!located) return;
    const candidate = bestVisibleQueueCandidate(located.paneIdx, located.placement, moves.get(id));
    if (!candidate) return;
    items.push({
      placementId: id,
      paneIdx: located.paneIdx,
      label: placementShortLabel(located.placement),
      placement: located.placement,
      candidate,
    });
  });

  items.sort(compareFixQueueItems);
  const seenMoveKeys = new Set();
  const dedupedItems = [];
  items.forEach(item => {
    const key = [
      item.label,
      item.candidate.kind || slotKindForPlacement(item.placement),
      item.candidate.day,
      item.candidate.start,
    ].join('|');
    if (seenMoveKeys.has(key)) return;
    seenMoveKeys.add(key);
    dedupedItems.push(item);
  });
  // Past the last read's check: the queue, and the count rendered with it,
  // are on the page.
  RP.fixQueue.items = dedupedItems.slice(0, 6);
  $('twsFixQueueCount').textContent = String(RP.fixQueue.items.length);
  const note = failed ? PAGE_WORDS.movesUnread(failed) : RP.fixQueue.items.length ? ''
    : (IS_AR ? 'لا توجد نقلة محسنة إلى خانة فارغة حالياً.' : 'No improving move to an empty visible slot right now.');
  container.innerHTML = RP.fixQueue.items.map(fixQueueCardHtml).join('')
    + (note ? `<div class="tws-fix-empty">${safeHtml`${saidHtml(note)}`}</div>` : '');
  container.querySelectorAll('.tws-fix-card').forEach(card => {
    card.addEventListener('click', (e) => {
      if (e.target.closest('button')) return;
      previewFixQueueItem(parseInt(card.dataset.fixIdx));
    });
  });
  container.querySelectorAll('.tws-fix-preview').forEach(btn => {
    btn.addEventListener('click', (e) => {
      e.preventDefault();
      e.stopPropagation();
      previewFixQueueItem(parseInt(btn.dataset.fixIdx));
    });
  });
  container.querySelectorAll('.tws-fix-apply').forEach(btn => {
    btn.addEventListener('click', async (e) => {
      e.preventDefault();
      e.stopPropagation();
      const { textContent } = btn;
      btn.textContent = IS_AR ? 'جارٍ الفحص…' : 'Checking...';
      RP.fixQueue.applying = true;
      syncFixQueueApply();
      try {
        await applyFixQueueItem(parseInt(btn.dataset.fixIdx));
      } finally {
        btn.textContent = textContent;
        RP.fixQueue.applying = false;
        syncFixQueueApply();
      }
    });
  });
  syncFixQueueApply();
}

// The timetable is the same, but not what may be offered on it: the queue anew, from what was read.
function rejudgeFixQueue() {
  if (RP.open) refreshFixQueue(aggregateVisibleBoardsData());
}

function previewFixQueueItem(idx) {
  const item = RP.fixQueue.items[idx];
  if (!item) return;
  openWeeksOf(p => String(p.id) === String(item.placementId));
  document.querySelectorAll('.tws-pane .cell.selected').forEach(c => c.classList.remove('selected'));
  const sourceCell = document.querySelector(`.tws-pane .cell[data-placement-id="${item.placementId}"]`);
  if (sourceCell) sourceCell.classList.add('selected');
  S.selectedPaneIdx = item.paneIdx;
  S.selectedPlacementId = item.placementId;
  beginSlotAssist(item.paneIdx, item.placementId, ONE_MEETING);
  const key = slotAssistKey(item.candidate.kind || slotKindForPlacement(item.placement), item.candidate.day, item.candidate.start);
  const existing = S.slotAssist.candidates.get(key) || {};
  S.slotAssist.candidates.set(key, { ...existing, ...item.candidate });
  const targetCell = shownCandidateCell(item.paneIdx, item.candidate, item.candidate.kind || slotKindForPlacement(item.placement));
  if (targetCell) {
    targetCell.dataset.slotAssistKey = key;
    targetCell.dataset.slotAssistTitle = splitSlotDetail(item.candidate);
    const tone = slotAssistTone(item.candidate);
    targetCell.classList.add(tone === 'avoid' ? 'assist-avoid' : tone === 'risky' ? 'assist-risky' : 'assist-clean');
    previewSelectedMoveToSlot(item.paneIdx, targetCell);
  }
  if (sourceCell) sourceCell.scrollIntoView({ behavior: 'smooth', block: 'center' });
}

/* "Apply" waits, too, while the class just previewed is being analysed. */
function syncFixQueueApply() {
  const waits = S.slotAssist.deepRepairLoading || RP.fixQueue.applying;
  document.querySelectorAll('.tws-fix-apply').forEach(button => {
    button.disabled = waits;
    if (waits) button.title = SPLIT_MOVE_WORDS.exactIsRunning;
    else button.removeAttribute('title');
  });
}

async function applyFixQueueItem(idx) {
  const item = RP.fixQueue.items[idx];
  if (!item) return;
  const regression = candidateRegressionReason(item.candidate);
  if (regression) {
    notify.warning(PAGE_WORDS.movePaused(regression));
    previewFixQueueItem(idx);
    return;
  }
  if (!candidateIsValidatedSafe(item.candidate)) {
    notify.warning(PAGE_WORDS.movePaused(PAGE_WORDS.unchecked));
    previewFixQueueItem(idx);
    return;
  }
  const pause = await lastLook(item.placementId, item.candidate, PAGE_WORDS.moveAgainst);
  if (pause) {
    notify.warning(pause);
    // The class has its next time instead, if there is one.
    rejudgeFixQueue();
    return;
  }
  const unjudged = unjudgedSaid(item.placementId, moveTime(item.candidate));
  const { paneIdx } = findPlacement(item.placementId);
  const result = await applyCandidateMove({
    placementId: item.placementId,
    targetPaneIdx: paneIdx,
    sourcePaneIdx: paneIdx,
    candidate: item.candidate,
    auto: true,
    unjudged,
  });
  if (result) {
    sayMoveMade(PAGE_WORDS.moved(item.label, SPLIT_MOVE_WORDS.when(item.candidate.day, item.candidate.start, item.candidate.end)), unjudged);
    await refreshBoardsSummary();
  }
}

function confirmAutoFixModal({ boardLabel, moves, bundleCount }) {
  return new Promise(resolve => {
    let settled = false;
    const finish = value => {
      if (settled) return;
      settled = true;
      resolve(value);
    };
    const rows = moves.map(item => {
      const c = item.candidate;
      const saved = Number(c.student_improvement || 0);
      const bundle = canBundleCandidate(c) ? ` + ${placementShortLabel(c.pair.companion)}` : '';
      return `<div class="tws-auto-row">
        <b>${esc(item.label)}${esc(bundle)}</b>
        <span>${safeHtml`${saidHtml(SPLIT_MOVE_WORDS.when(c.day, c.start, c.end))}`}</span>
        <em>${esc(saved > 0 ? SPLIT_MOVE_WORDS.fewer(saved) : (IS_AR ? 'تحسين' : 'improve'))}</em>
      </div>`;
    }).join('');
    openModal({
      title: IS_AR ? 'إصلاح لوحة واحدة' : 'Auto-fix one board',
      sub: boardLabel,
      body: `<div class="tws-auto-confirm">
        <p>${IS_AR ? 'سيتم تطبيق النقلات التالية على اللوحة فقط. يمكن التراجع عنها من زر التراجع.' : `This will apply ${moves.length} move(s) on this board only. Undo remains available after applying.`}</p>
        ${bundleCount ? `<p class="note">${bundleCount} ${IS_AR ? 'حزمة متتالية' : 'back-to-back bundle(s)'}.</p>` : ''}
        ${rows}
      </div>`,
      buttons: [
        { label: IS_AR ? 'إلغاء' : 'Cancel', onClick: () => finish(false) },
        { label: IS_AR ? 'تطبيق' : 'Apply moves', variant: 'primary', onClick: () => finish(true) },
      ],
      onClose: () => finish(false),
    });
  });
}

const BULK_ROOM_ASSIGN_LIMIT = 20;

async function collectCleanRoomAssignments(limit = BULK_ROOM_ASSIGN_LIMIT) {
  const data = await api(`/ops/tw/scenarios/${S.scenarioId}/clean-room-assignments/?limit=${encodeURIComponent(limit)}`);
  const items = (data?.assignments || []).map(item => ({
    ...item,
    placementId: item.placement_id,
    boardId: item.board_id,
    boardLabel: item.board_label || PAGE_WORDS.board(item.board_id),
    slot: item.slot || { day: item.day, start: item.start, end: item.end },
  }));
  return {
    items,
    totalActions: Number(data?.total_unassigned || items.length || 0),
    // Classes another batch can still room; copies of one class count once.
    remaining: Number.isFinite(Number(data?.remaining)) ? Number(data.remaining) : null,
    skipped: data?.skipped || [],
  };
}

function confirmBulkRoomModal({ items, totalActions, remaining = null }) {
  return new Promise(resolve => {
    let settled = false;
    const finish = value => {
      if (settled) return;
      settled = true;
      resolve(value);
    };
    const rows = items.map(item => `<div class="tws-auto-row">
      <b>${esc(item.label)}</b>
      <span>${safeHtml`${saidHtml(`${SPLIT_MOVE_WORDS.evidence(item.boardLabel)} · ${SPLIT_MOVE_WORDS.when(item.slot.day, item.slot.start, item.slot.end)}`)}`}</span>
      <em>${esc(item.room.room_code)}</em>
    </div>`).join('');
    const more = remaining ?? Math.max(0, totalActions - items.length);
    openModal({
      title: PAGE_WORDS.cleanRooms,
      sub: IS_AR ? `القاعات الجاهزة للتعيين: ${items.length}` : `${items.length} clean assignment${items.length === 1 ? '' : 's'}`,
      body: `<div class="tws-auto-confirm">
        <p>${IS_AR ? 'تُعيَّن القاعات التي تستوفي المتطلبات ولا تعارض في جدولها فقط. يمكن التراجع عن كل تعيين من زر التراجع.' : 'This applies only room candidates that fit requirements and have a clean schedule. Undo remains available for each assignment.'}</p>
        ${more ? `<p class="note">${IS_AR ? `لقاءات أخرى تُعيَّن قاعاتها في دفعة تالية: ${esc(more)}.` : `${esc(more)} more room action(s) can be handled in another batch.`}</p>` : ''}
        ${rows}
      </div>`,
      buttons: [
        { label: IS_AR ? 'إلغاء' : 'Cancel', onClick: () => finish(false) },
        { label: IS_AR ? 'تعيين القاعات' : 'Assign rooms', variant: 'primary', onClick: () => finish(true) },
      ],
      onClose: () => finish(false),
    });
  });
}

async function bulkAssignCleanRooms() {
  if (!S.scenarioId) return;
  const btn = $('twsBulkCleanRooms');
  if (btn) btn.disabled = true;
  let items = [];
  let totalActions = 0;
  let remaining = null;
  try {
    if (btn) btn.textContent = IS_AR ? 'جارٍ الفحص…' : 'Checking...';
    const result = await collectCleanRoomAssignments();
    items = result.items || [];
    totalActions = result.totalActions || 0;
    remaining = result.remaining ?? null;
  } finally {
    if (btn) {
      btn.disabled = false;
      btn.textContent = PAGE_WORDS.cleanRooms;
    }
  }
  if (!items.length) {
    notify.warning(IS_AR ? 'لا توجد قاعات مناسبة جاهزة للتعيين.' : 'No clean room assignments are ready.');
    return;
  }
  const ok = await confirmBulkRoomModal({ items, totalActions, remaining });
  if (!ok) return;

  if (btn) btn.disabled = true;
  let data = null;
  try {
    data = await api(`/ops/tw/scenarios/${S.scenarioId}/clean-room-assignments/apply/`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ limit: BULK_ROOM_ASSIGN_LIMIT }),
    });
  } finally {
    if (btn) btn.disabled = false;
  }
  const appliedRows = data?.applied || [];
  const applied = Number(data?.applied_count || appliedRows.length || 0);
  // A shared class is roomed on every board copy at once (row.board_ids).
  const touchedBoards = new Set(appliedRows.flatMap(row => [row.board_id, ...(row.board_ids || [])]).map(Number).filter(Boolean));
  if (appliedRows.length) {
    S.undoStack.push({
      type: 'bundle_move',
      label: 'bulk_clean_rooms',
      moves: appliedRows.map(row => ({
        type: 'move',
        placement_id: row.placement_id,
        old_day: row.old_day || row.day,
        old_start: row.old_start || row.start,
        old_end: row.old_end || row.end,
        old_room: row.old_room || '',
        new_day: row.new_day || row.day,
        new_start: row.new_start || row.start,
        new_end: row.new_end || row.end,
        new_room: row.new_room || row.room?.room_code || '',
      })),
    });
    S.redoStack = [];
    updateUndoRedoButtons();
  }
  RP.builder.roomCache = {};
  RP.builder.actions = [];
  for (let i = 0; i < paneCount(); i += 1) {
    if (touchedBoards.has(Number(S.panes[i].boardId))) await loadAndRenderPane(i);
  }
  await refreshBoardsSummary();
  await loadSidebarBudget();
  if (RP.open && RP.tab === 'issues') renderRpanel();
  if (applied) {
    notify.success(IS_AR ? `القاعات التي عُيِّنت: ${applied}` : `Assigned ${applied} clean room${applied === 1 ? '' : 's'}`);
  } else {
    notify.warning(IS_AR ? 'لم تُعيَّن أي قاعة.' : 'No rooms were assigned.');
  }
}

/* English access on Auto-fix (docs/ENGLISH-ACCESS-DOR.md H.37, R4: never
   refuse, always show). The server's preview holds back a move proposed for a
   student clash that would block English access (`held`, reason
   english_access), so the confirm dialog never lists it; the apply skips one
   the board makes costly after all (`skipped`, the same reason); and a move
   made to clear an instructor clash is made anyway (a hard rule beats it) and
   says what it costs (`english_access_delta` on its applied row). After the
   apply, or when nothing is ready, each is listed here in words, as text only:
   the codes, the times and the cost are isolated, so Arabic never reverses
   them. `result` null: no apply ran (the preview's rows only). */
function englishAccessAutoFixRows(preview, result) {
  const held = Array.isArray(result?.held) ? result.held : (preview?.held || []);
  const notMoved = [...held, ...(result?.skipped || [])].filter(row => row && row.reason === 'english_access');
  const moved = (result?.applied || []).filter(row => Number(row?.english_access_delta) > 0);
  return [...notMoved.map(row => ({ row, moved: false })), ...moved.map(row => ({ row, moved: true }))];
}

function englishAccessAutoFixText({ row, moved }) {
  const label = ltrIsolate(row.label || [row.course_code, row.section].filter(Boolean).join('-'));
  const slot = IS_AR ? SPLIT_MOVE_WORDS.when(row.new_day || '', row.new_start || '', row.new_end || '')
    : ltrIsolate(`${row.new_day || ''} ${row.new_start || ''}-${row.new_end || ''}`);
  const cost = ltrIsolate(`+${Number(row.english_access_delta) || 0}`);
  if (moved) {
    return IS_AR
      ? `${label} إلى ${slot}: نُقلت لحل تعارض مدرّس، وهي تحجب إتاحة الإنجليزية (${cost}).`
      : `${label} to ${slot}: moved to clear an instructor clash; it blocks English access (${cost}).`;
  }
  return IS_AR
    ? `${label} إلى ${slot}: لم تُنقل، لأنها تحجب إتاحة الإنجليزية (${cost}).`
    : `${label} to ${slot}: not moved, because it would block English access (${cost}).`;
}

function showEnglishAccessAutoFix(rows, boardLabel) {
  if (!rows.length) return false;
  const box = document.createElement('div');
  box.className = 'tws-auto-confirm tws-english-access';
  const note = document.createElement('p');
  note.className = 'note';
  note.textContent = IS_AR
    ? 'لا يُجري الإصلاح التلقائي نقلة تحجب إتاحة الإنجليزية، إلا لحل تعارض مدرّس. النقل اليدوي يُحفظ دائماً، ويُنبّه إليه فحص النشر.'
    : 'Auto-fix does not make a move that would block English access, except to clear an instructor clash. A move made by hand is always saved, and the publish check warns about it.';
  box.appendChild(note);
  rows.forEach(item => {
    const line = document.createElement('p');
    line.dataset.englishAccess = item.moved ? 'moved' : 'not_moved';
    line.textContent = englishAccessAutoFixText(item);
    box.appendChild(line);
  });
  openModal({
    title: IS_AR ? 'إتاحة الإنجليزية' : 'English access',
    sub: boardLabel,
    body: box,
    buttons: [{ label: IS_AR ? 'حسناً' : 'OK', variant: 'primary' }],
  });
  return true;
}

async function autoFixOneBoard() {
  if (!S.scenarioId) return;
  const selectedBoardId = Number.isFinite(S.selectedPaneIdx)
    ? Number(S.panes[S.selectedPaneIdx]?.boardId || 0)
    : 0;
  const seed = RP.fixQueue.items.find(item => (
    selectedBoardId && Number(S.panes[item.paneIdx]?.boardId || 0) === selectedBoardId
  )) || RP.fixQueue.items[0];
  const boardId = selectedBoardId || Number(seed ? S.panes[seed.paneIdx]?.boardId || 0 : 0);
  if (!boardId) {
    notify.warning(IS_AR ? 'لم تُحدَّد لوحة.' : 'No board is selected.');
    return;
  }
  const boardLabel = boardName((S.boards.find(b => Number(b.id) === Number(boardId)) || {}).label) || PAGE_WORDS.board(boardId);
  const btn = $('twsAutoFixBoard');
  if (btn) btn.disabled = true;
  let preview = null;
  try {
    const qs = new URLSearchParams({ board_id: String(boardId), limit: '3' });
    preview = await api(`/ops/tw/scenarios/${S.scenarioId}/safe-time-moves/?${qs.toString()}`);
  } finally {
    if (btn) btn.disabled = false;
  }
  const moves = (preview?.moves || []).map(row => ({
    ...row,
    placementId: row.placement_id,
    boardId: row.board_id,
    label: row.label || `${row.course_code || PAGE_WORDS.course}-${row.section || ''}`,
    candidate: row.candidate || {
      day: row.new_day,
      start: row.new_start,
      end: row.new_end,
      student_improvement: 0,
    },
  }));
  if (!moves.length) {
    notify.warning(IS_AR ? 'لا توجد نقلات آمنة جاهزة لهذه اللوحة.' : 'No clean safe moves are ready for this board.');
    showEnglishAccessAutoFix(englishAccessAutoFixRows(preview, null), boardLabel);
    return;
  }
  const bundleCount = moves.filter(item => canBundleCandidate(item.candidate)).length;
  const ok = await confirmAutoFixModal({ boardLabel, moves, bundleCount });
  if (!ok) return;

  if (btn) btn.disabled = true;
  let result = null;
  try {
    result = await api(`/ops/tw/scenarios/${S.scenarioId}/safe-time-moves/apply/`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ board_id: boardId, limit: 3 }),
    });
  } finally {
    if (btn) btn.disabled = false;
  }
  const appliedRows = result?.applied || [];
  const applied = Number(result?.applied_count || appliedRows.length || 0);
  if (appliedRows.length) {
    S.undoStack.push({
      type: 'bundle_move',
      label: 'bulk_safe_time_moves',
      moves: appliedRows.map(row => ({
        type: 'move',
        placement_id: row.placement_id,
        old_day: row.old_day,
        old_start: row.old_start,
        old_end: row.old_end,
        old_room: row.old_room || '',
        new_day: row.new_day,
        new_start: row.new_start,
        new_end: row.new_end,
        new_room: row.new_room || '',
      })),
    });
    S.redoStack = [];
    updateUndoRedoButtons();
  }
  RP.fixQueue.cache = {};
  RP.fixQueue.items = [];
  for (let i = 0; i < paneCount(); i += 1) {
    if (Number(S.panes[i].boardId) === Number(boardId)) await loadAndRenderPane(i);
  }
  if (applied) {
    notify.success(IS_AR ? `النقلات التي طُبِّقت: ${applied}` : `Auto-fix applied ${applied} move(s)`);
  } else {
    notify.warning(IS_AR ? 'لم تُطبَّق أي نقلة.' : 'No moves were applied.');
  }
  await refreshBoardsSummary();
  if (RP.open && RP.tab === 'issues') renderRpanel();
  showEnglishAccessAutoFix(englishAccessAutoFixRows(preview, result), boardLabel);
}

function renderRpanelIssues(body) {
  const boards = aggregateVisibleBoardsData();
  if (!boards.length) {
    body.innerHTML = `<div class="tws-empty-state"><span class="ic">ⓘ</span>${IS_AR ? 'لم يتم تحميل أي لوحة' : 'No boards loaded yet'}</div>`;
    $('twsRpCountIssues').textContent = '0';
    return;
  }
  const overlaps = [];
  const iClashes = [];
  const rClashes = [];
  const tRules = [];
  const crossBoard = [];
  boards.forEach(b => {
    (b.conflicts.overlaps || []).forEach(o => overlaps.push({ ...o, _paneIdx: b.paneIdx, _boardLabel: b.boardLabel }));
    (b.conflicts.instructor_clashes || []).forEach(o => iClashes.push({ ...o, _paneIdx: b.paneIdx, _boardLabel: b.boardLabel }));
    (b.conflicts.room_clashes || []).forEach(o => rClashes.push({ ...o, _paneIdx: b.paneIdx, _boardLabel: b.boardLabel }));
    // One meeting seen on two visible boards is one row: ids and board labels
    // joined, the first pane's badge.
    (b.conflicts.teacher_rule_violations || []).forEach(o => {
      const key = [o.term_section_id, o.day, o.start, o.end].join('|');
      const seen = tRules.find(x => x._key === key);
      if (!seen) { tRules.push({ ...o, ids: [...(o.ids || [])], _key: key, _paneIdx: b.paneIdx, _boardLabel: b.boardLabel }); return; }
      (o.ids || []).forEach(id => { if (!seen.ids.includes(id)) seen.ids.push(id); });
      if (!seen._boardLabel.split(' / ').includes(b.boardLabel)) seen._boardLabel += ` / ${b.boardLabel}`;
    });
    (b.conflicts.cross_board || []).forEach(o => {
      // Dedupe by the exact placement pair so the same cross-board clash is
      // never listed twice when both boards are visible.
      const ids = issueRowIds(o).map(String).sort();
      const key = ids.length === 2
        ? ids.join(':')
        : [o.board_a_id, o.board_b_id].sort().join('-') + ':' + (o.section_a || '') + (o.section_b || '');
      if (!crossBoard.some(x => x._key === key)) crossBoard.push({ ...o, _key: key });
    });
  });
  const total = overlaps.length + iClashes.length + rClashes.length + tRules.length + crossBoard.length;
  $('twsRpCountIssues').textContent = String(total);
  if (total === 0) {
    body.innerHTML = `<div id="twsReadinessConsole">${readinessConsoleHtml(RP.builder.readiness)}</div>
      <div class="tws-fix-actions">
        <button class="tws-mini-action" id="twsBulkCleanRooms" type="button"${splitViewOnly() ? ' disabled' : ''}>${PAGE_WORDS.cleanRooms}</button>
      </div>
      <div class="section-head fix">${IS_AR ? 'الخطوات التالية' : 'Next best actions'}<span class="n" id="twsNextActionsCount">...</span></div>
      <div id="twsNextActions" class="tws-builder-actions">${renderBuilderActionsHtml(RP.builder.actions.length ? RP.builder.actions : null)}</div>
      <div class="tws-empty-state"><span class="ic">✓</span>${IS_AR ? 'لا توجد مشاكل' : 'No issues'}</div>`;
    body.querySelector('#twsBulkCleanRooms')?.addEventListener('click', bulkAssignCleanRooms);
    refreshBuilderConsole(body);
    return;
  }
  const issueRow = (kind, title, meta, ids, paneIdx) => {
    const pane = Number.isFinite(paneIdx) ? `<span class="pane-badge">P${paneIdx + 1}</span>` : '';
    return `<div class="tws-issue" data-ids='${JSON.stringify(ids || [])}' data-pane="${paneIdx ?? ''}">
      <span class="dot ${kind}"></span>
      <div class="body">
        <div class="title">${safeHtml`${saidHtml(title)}`}${pane}</div>
        <div class="meta">${safeHtml`${saidHtml(meta || '')}`}</div>
      </div>
    </div>`;
  };
  const crossRow = (c) => {
    const panesInvolved = S.panes.reduce((acc, p, i) => {
      if (p.boardId === c.board_a_id || p.boardId === c.board_b_id) acc.push(i + 1);
      return acc;
    }, []);
    const paneBadges = panesInvolved.map(n => `<span class="pane-badge">P${n}</span>`).join(' ');
    const ids = issueRowIds(c);
    const count = Number(c.overlap_count || c.affected_student_count || 0);
    const headline = PAGE_WORDS.bothCourses(count);
    const pair = PAGE_WORDS.versus(c.section_a, c.section_b);
    const timeParts = String(c.time || '').split(' vs ');
    const timeA = c.time_a || timeParts[0] || '';
    const timeB = c.time_b || timeParts[1] || '';
    const place = (board, time) => `${SPLIT_MOVE_WORDS.evidence(board || '')} ${serverSaid(time)}`;
    const students = Array.isArray(c.affected_students) ? c.affected_students : [];
    const visibleStudents = students.slice(0, 6);
    const studentChips = students.slice(0, 6).map(s => `<span>${esc(s.student_id)} · ${safeHtml`${saidHtml(repairCode(s.program || ''))}`}${s.primary_term ? ` ${IS_AR ? 'المستوى ' : 'T'}${esc(s.primary_term)}` : ''}${s.section ? ` · ${safeHtml`${saidHtml(repairCode(s.section))}`}` : ''}</span>`).join('');
    const hiddenStudentCount = Math.max(0, count - visibleStudents.length);
    const moreStudents = hiddenStudentCount ? `<em>${esc(PAGE_WORDS.moreStudents(hiddenStudentCount))}</em>` : '';
    const crossPayload = { a: c.board_a_id, b: c.board_b_id, sa: c.section_a, sb: c.section_b, ids };
    const fixPayloadA = {
      a: c.board_a_id,
      b: c.board_b_id,
      board_id: c.board_a_id,
      placement_id: c.placement_a_id,
      placement_ids: ids,
      title: headline,
      detail: `${pair} | ${headline}`,
    };
    const fixPayloadB = {
      a: c.board_a_id,
      b: c.board_b_id,
      board_id: c.board_b_id,
      placement_id: c.placement_b_id,
      placement_ids: ids,
      title: headline,
      detail: `${pair} | ${headline}`,
    };
    return `<div class="tws-issue tws-student-clash" data-cross='${esc(JSON.stringify(crossPayload))}'>
      <span class="dot cross"></span>
      <div class="body">
        <div class="title"><b>${esc(headline)}</b>${paneBadges}</div>
        <div class="tws-clash-pair">${safeHtml`${saidHtml(pair)}`}</div>
        <div class="meta">${safeHtml`${saidHtml(`${place(c.board_a_label, timeA)} ${IS_AR ? 'مع' : 'vs'} ${place(c.board_b_label, timeB)}`)}`}</div>
        <div class="tws-student-preview">${studentChips}${moreStudents}</div>
        <div class="tws-clash-actions">
          <button type="button" class="tws-mini-action tws-cross-fix" data-cross-fix='${esc(JSON.stringify(fixPayloadA))}'>${IS_AR ? 'مراجعة نقل' : 'Review move'} ${safeHtml`${saidHtml(repairCode(c.section_a || 'A'))}`}</button>
          <button type="button" class="tws-mini-action tws-cross-fix" data-cross-fix='${esc(JSON.stringify(fixPayloadB))}'>${IS_AR ? 'مراجعة نقل' : 'Review move'} ${safeHtml`${saidHtml(repairCode(c.section_b || 'B'))}`}</button>
        </div>
      </div>
    </div>`;
  };

  let html = `<div id="twsReadinessConsole">${readinessConsoleHtml(RP.builder.readiness)}</div>
    <div class="section-head fix">${IS_AR ? 'الخطوات التالية' : 'Next best actions'}<span class="n" id="twsNextActionsCount">...</span></div>
    <div id="twsNextActions" class="tws-builder-actions">${renderBuilderActionsHtml(RP.builder.actions.length ? RP.builder.actions : null)}</div>
    <div class="section-head fix">${IS_AR ? 'قائمة الإصلاح' : 'Fix queue'}<span class="n" id="twsFixQueueCount">...</span></div>
    <div class="tws-fix-actions">
      <button class="tws-mini-action" id="twsAutoFixBoard" type="button"${splitViewOnly() ? ' disabled' : ''}>${IS_AR ? 'إصلاح لوحة واحدة' : 'Auto-fix one board'}</button>
      <button class="tws-mini-action" id="twsBulkCleanRooms" type="button"${splitViewOnly() ? ' disabled' : ''}>${PAGE_WORDS.cleanRooms}</button>
      <button class="tws-mini-action" id="twsClearProtections" type="button">${IS_AR ? 'مسح الحماية' : 'Clear protections'}</button>
    </div>
    <div id="twsFixQueueBody" class="tws-fix-queue">
      <div class="tws-fix-empty">${IS_AR ? 'جاري حساب أفضل النقلات...' : 'Calculating best moves...'}</div>
    </div>`;
  const sectionsOf = o => (o.sections || []).map(repairCode).join(' / ');
  const whereOf = o => `${SPLIT_MOVE_WORDS.evidence(o._boardLabel)}${o.detail ? ` · ${serverSaid(o.detail)}` : ''}`;
  const overlapRow = (o, kind) => issueRow(kind, sectionsOf(o), whereOf(o), o.ids, o._paneIdx);
  const criticalOverlaps = overlaps.filter(o => !isWarningOverlap(o));
  const warningOverlaps = overlaps.filter(isWarningOverlap);
  if (criticalOverlaps.length) {
    html += `<div class="section-head danger">${IS_AR ? 'تعارض زمني داخل اللوحة' : 'Same-board time clash'}<span class="n">${criticalOverlaps.length}</span></div>`;
    html += criticalOverlaps.map(o => overlapRow(o, 'critical')).join('');
  }
  if (iClashes.length) {
    html += `<div class="section-head danger">${IS_AR ? 'تعارض مدرس' : 'Instructor clash'}<span class="n">${iClashes.length}</span></div>`;
    html += iClashes.map(o => issueRow('critical', `${SPLIT_MOVE_WORDS.evidence(o.instructor || '—')} · ${sectionsOf(o)}`, whereOf(o), o.ids, o._paneIdx)).join('');
  }
  if (warningOverlaps.length) {
    html += `<div class="section-head warn">${IS_AR ? 'تداخل زمني داخل اللوحة لا يمنع النشر' : 'Same-board overlap (non-blocking)'}<span class="n">${warningOverlaps.length}</span></div>`;
    html += warningOverlaps.map(o => overlapRow(o, 'warn')).join('');
  }
  if (rClashes.length) {
    html += `<div class="section-head warn">${IS_AR ? 'تعارض قاعة' : 'Room clash'}<span class="n">${rClashes.length}</span></div>`;
    html += rClashes.map(o => issueRow('warn', `${repairCode(o.room || '—')} · ${sectionsOf(o)}`, whereOf(o), o.ids, o._paneIdx)).join('');
  }
  if (tRules.length) {
    html += `<div class="section-head warn">${esc(TEACHER_RULE_KIND)}<span class="n">${tRules.length}</span></div>`;
    html += tRules.map(o => issueRow('warn', `${SPLIT_MOVE_WORDS.evidence(o.instructor || '—')} · ${ltrIsolate(o.section || '')}`, `${SPLIT_MOVE_WORDS.evidence(o._boardLabel)} · ${teacherRuleWhen(o)}`, o.ids, o._paneIdx)).join('');
  }
  if (crossBoard.length) {
    html += `<div class="section-head cross">${IS_AR ? 'تداخل محتمل في طلب المقررات عبر اللوحات' : 'Potential course-demand overlaps across boards'}<span class="n">${crossBoard.length}</span></div>`;
    html += crossBoard.map(crossRow).join('');
  }
  body.innerHTML = html;
  body.querySelector('#twsAutoFixBoard')?.addEventListener('click', autoFixOneBoard);
  body.querySelector('#twsBulkCleanRooms')?.addEventListener('click', bulkAssignCleanRooms);
  body.querySelector('#twsClearProtections')?.addEventListener('click', () => {
    resetProtections();
    saveProtections();
    RP.fixQueue.cache = {};
    RP.fixQueue.items = [];
    renderRpanel();
    notify.success(IS_AR ? 'تم مسح الحماية' : 'Protections cleared');
  });
  refreshFixQueue(boards);
  refreshBuilderConsole(body);

  // Wire issue row clicks
  body.querySelectorAll('.tws-issue[data-ids]').forEach(row => {
    row.addEventListener('click', () => highlightPlacements(JSON.parse(row.dataset.ids)));
  });
  body.querySelectorAll('.tws-issue[data-cross]').forEach(row => {
    row.addEventListener('click', () => {
      const c = JSON.parse(row.dataset.cross);
      handleCrossBoardClick(c);
    });
  });
  body.querySelectorAll('.tws-cross-fix[data-cross-fix]').forEach(btn => {
    btn.addEventListener('click', async ev => {
      ev.stopPropagation();
      await beginCrossBoardStudentFix(JSON.parse(btn.dataset.crossFix));
    });
  });
}
function highlightPlacements(ids) {
  openWeeksOf(p => ids.some(id => String(id) === String(p.id)));
  document.querySelectorAll('.tws-pane .cell.highlight').forEach(c => c.classList.remove('highlight'));
  let firstCell = null;
  ids.forEach(id => {
    document.querySelectorAll(`.tws-pane .cell[data-placement-id="${id}"]`).forEach(c => {
      c.classList.add('highlight');
      if (!firstCell) firstCell = c;
    });
  });
  if (firstCell) firstCell.scrollIntoView({ behavior: 'smooth', block: 'center' });
  // Auto-clear after 3s
  setTimeout(() => document.querySelectorAll('.tws-pane .cell.highlight').forEach(c => c.classList.remove('highlight')), 3000);
}
async function handleCrossBoardClick(c) {
  // Identify panes showing these boards. If neither is on canvas, load
  // board B into the first empty (or last) pane so user sees both sides.
  const inA = S.panes.findIndex(p => p.boardId === c.a);
  const inB = S.panes.findIndex(p => p.boardId === c.b);
  // Only consider visible panes when looking for an empty slot.
  const visible = S.panes.slice(0, paneCount());
  const lastVisible = paneCount() - 1;
  if (inA < 0 && inB < 0) {
    // Load both into the first two panes
    await setPaneBoard(0, c.a);
    if (paneCount() > 1) await setPaneBoard(1, c.b);
    notify.info && notify.info(IS_AR ? 'تم تحميل اللوحتين' : 'Loaded both boards');
  } else if (inA < 0) {
    const empty = visible.findIndex(p => !p.boardId);
    await setPaneBoard(empty >= 0 ? empty : lastVisible, c.a);
  } else if (inB < 0) {
    const empty = visible.findIndex(p => !p.boardId);
    await setPaneBoard(empty >= 0 ? empty : lastVisible, c.b);
  }
  if (c.ids && c.ids.length) highlightPlacements(c.ids);
  // Scroll into pane A view
  const pi = S.panes.findIndex(p => p.boardId === c.a);
  if (pi >= 0) paneEl(pi)?.scrollIntoView({ block: 'center' });
}

async function beginCrossBoardStudentFix(action) {
  if (!action?.placement_id) return;
  await handleCrossBoardClick({
    a: action.a,
    b: action.b,
    ids: action.placement_ids || [action.placement_id],
  });
  await ensureActionBoardVisible({ board_id: action.board_id });
  if (action.placement_ids?.length) highlightPlacements(action.placement_ids);
  const located = findPlacement(action.placement_id);
  if (!located) {
    notify.warning && notify.warning(IS_AR ? 'حمّل اللوحة المتأثرة أولاً' : 'Load the affected board first');
    return;
  }
  if (isPlacementProtected(located.placement)) {
    notify.warning && notify.warning(`${repairCode(placementShortLabel(located.placement))} ${IS_AR ? 'محمية' : 'is protected'}`);
    return;
  }
  await beginGuidedAction({
    kind: 'student_time_clash',
    severity: 'block',
    title: action.title || (IS_AR ? 'تداخل محتمل في طلب المقررات عبر اللوحات' : 'Potential course-demand overlap across boards'),
    detail: action.detail || (IS_AR ? 'راجع النقلات المرشحة. يظهر تطبيق مباشر فقط عند عدم وجود تراجع.' : 'Review candidate moves. Direct apply appears only when no regression is found.'),
    cta: IS_AR ? 'راجع النقلات' : 'Review moves',
    board_id: action.board_id,
    placement_ids: [action.placement_id],
  });
}

function setStudentBlockersCount(value) {
  const el = $('twsRpCountStudents');
  if (el) el.textContent = String(value || 0);
}

function renderRpanelStudentBlockers(body) {
  if (!S.scenarioId) {
    setStudentBlockersCount(0);
    body.innerHTML = `<div class="tws-empty-state"><span class="ic">ⓘ</span>${IS_AR ? 'اختر سيناريو أولاً' : 'Select a scenario first'}</div>`;
    return;
  }
  const scenarioId = S.scenarioId;
  if (RP.studentBlockers.scenarioId === scenarioId && RP.studentBlockers.data) {
    renderStudentBlockersNow(body, RP.studentBlockers.data);
    return;
  }
  const token = ++RP.studentBlockers.token;
  body.innerHTML = `<div class="tws-fix-empty">${IS_AR ? 'جاري حساب تعارضات الطلاب الفعلية...' : 'Calculating actual student blockers...'}</div>`;
  api(`/ops/tw/scenarios/${scenarioId}/student-blockers/`, {}, (_message, errorBody) => {
    // Not cached: the next visit asks again (the section may be fixed by then).
    if (token !== RP.studentBlockers.token || S.scenarioId !== scenarioId) return;
    if (RP.open && RP.tab === 'students') renderStudentBlockersFailure($('twsRpanelBody'), errorBody);
  }).then(data => {
    if (!data || token !== RP.studentBlockers.token || S.scenarioId !== scenarioId) return;
    RP.studentBlockers.scenarioId = scenarioId;
    RP.studentBlockers.data = data;
    if (RP.open && RP.tab === 'students') renderStudentBlockersNow($('twsRpanelBody'), data);
  });
}

/* The server's words when it answered in words (e.g. 409
   INCOMPLETE_ENGLISH_PATTERN: an English section with no one complete weekly
   pattern, in the page's language); otherwise ours. The count is not known. */
function renderStudentBlockersFailure(body, errorBody) {
  if (!body) return;
  const el = $('twsRpCountStudents');
  if (el) el.textContent = '—';
  const said = errorBody?.error?.message;
  const words = (typeof said === 'string' && said && serverSaid(said))
    || (IS_AR ? 'تعذّر حساب تعارضات الطلاب الفعلية. حاول مرة أخرى.' : 'Student blockers could not be calculated. Try again.');
  body.innerHTML = `<div class="tws-empty-state" role="status"><span class="ic" aria-hidden="true">ⓘ</span>${esc(words)}</div>`;
}

function renderStudentBlockersNow(body, data) {
  if (!body) return;
  const summary = data?.summary || {};
  const courses = data?.courses || [];
  setStudentBlockersCount(summary.issue_students || summary.blocked_students || 0);
  if (!data?.available) {
    body.innerHTML = `<div class="tws-empty-state"><span class="ic">ⓘ</span>${IS_AR ? 'لا توجد بيانات طلاب كافية' : 'No student assignment data available'}</div>`;
    return;
  }
  if (!courses.length) {
    body.innerHTML = `<div class="tws-blocker-totals">
      <div class="m"><b>0</b><span>${IS_AR ? 'طلاب عالقون' : 'blocked students'}</span></div>
      <div class="m"><b>${Number(summary.actual_assigned_clashes || 0)}</b><span>${IS_AR ? 'تعارضات فعلية' : 'assigned clashes'}</span></div>
    </div>
    <div class="tws-empty-state"><span class="ic">✓</span>${IS_AR ? 'لا توجد تعارضات طلاب فعلية' : 'No actual student blockers'}</div>`;
    return;
  }
  const rows = courses.slice(0, 60).map(studentBlockerCourseHtml).join('');
  body.innerHTML = `<div class="tws-blocker-totals">
    <div class="m"><b>${Number(summary.blocked_students || 0)}</b><span>${IS_AR ? 'طلاب عالقون' : 'blocked students'}</span></div>
    <div class="m"><b>${Number(summary.blocked_course_requests || summary.unresolved_courses || 0)}</b><span>${IS_AR ? 'طلبات عالقة' : 'blocked requests'}</span></div>
    <div class="m"><b>${Number(summary.actual_assigned_clashes || 0)}</b><span>${IS_AR ? 'تعارضات مسجلة' : 'assigned clashes'}</span></div>
    <div class="m"><b>${Number(summary.course_count || courses.length)}</b><span>${IS_AR ? 'مقررات' : 'courses'}</span></div>
  </div>
  <div class="section-head cross">${IS_AR ? 'المقررات حسب الطلاب المتأثرين' : 'Courses by actual student impact'}<span class="n">${courses.length}</span></div>
  ${rows}
  ${courses.length > 60 ? `<div class="tws-empty-state" style="padding:8px 0">${esc(IS_AR ? `وغيرها: ${courses.length - 60}` : `+${courses.length - 60} more`)}</div>` : ''}`;

  body.querySelectorAll('.tws-blocker-course').forEach(row => {
    row.addEventListener('click', () => {
      body.querySelectorAll('.tws-blocker-course.active').forEach(el => el.classList.remove('active'));
      row.classList.add('active');
      RP.studentBlockers.activeCourse = row.dataset.courseKey || '';
      let ids = [];
      try { ids = JSON.parse(row.dataset.placementIds || '[]'); } catch {}
      const visible = highlightCoursePlacements(row.dataset.courseKey || '', ids);
      const label = repairCode(row.dataset.courseCode || row.dataset.courseKey) || (IS_AR ? 'المقرر' : 'course');
      const students = Number(row.dataset.students || 0);
      const requests = Number(row.dataset.requests || 0);
      const stuck = IS_AR
        ? `${label} | الطلاب: ${students} | الطلبات العالقة: ${requests} | `
        : `${label}: ${students} students, ${requests} blocked request(s). `;
      $('twsStatusHover').textContent = stuck + (visible
        ? (IS_AR ? `لقاءاته المضاءة على اللوحات: ${visible}` : `Highlighted ${visible} visible placement(s).`)
        : (IS_AR ? 'لا يظهر له لقاء على اللوحات المعروضة' : 'No visible placement for this course on the canvas.'));
    });
  });
}

function studentBlockerCourseHtml(row) {
  const words = PAGE_WORDS.blockers;
  const reasonCounts = row.reason_counts || {};
  const allClash = Number(reasonCounts.all_clash || 0);
  const mixed = Number(reasonCounts.mixed_blockers || 0);
  const full = Number(reasonCounts.full || 0);
  const reserve = Number(reasonCounts.reserve_only || 0);
  const assignedClashStudents = Number(row.assigned_clash_student_count || 0);
  const samples = (row.sample_students || []).slice(0, 4)
    .map(s => `<span>${esc(s.student_id)}${s.program ? ` · ${esc(s.program)}` : ''}${s.risk_tier ? ` · ${esc(s.risk_tier)}` : ''}</span>`)
    .join('');
  const meta = [
    `<span class="danger" title="${IS_AR ? 'كل شعب هذا المقرر تتعارض مع جدول الطالب.' : `Every current section for this course clashes with the student's assigned timetable.`}">${esc(words.clash(allClash))}</span>`,
    mixed ? `<span class="warn" title="${IS_AR ? 'أسباب مختلفة تمنع التسجيل: الوقت أو السعة أو المقاعد المحجوزة أو غيرها.' : 'A mix of time, capacity, reserve, or other blockers prevents assignment.'}">${esc(words.mixed(mixed))}</span>` : '',
    full ? `<span class="warn" title="${IS_AR ? 'كل الشعب التي يمكنه أخذها ممتلئة.' : 'All currently usable sections are full.'}">${esc(words.full(full))}</span>` : '',
    reserve ? `<span title="${IS_AR ? 'لم تبقَ إلا مقاعد محجوزة حسب سياسة الأولوية.' : 'Only reserved seats remain under the current priority policy.'}">${esc(words.reserve(reserve))}</span>` : '',
    assignedClashStudents ? `<span class="danger" title="${IS_AR ? 'طلاب معيَّنون في شعبتين متداخلتين.' : 'Students currently assigned to overlapping sections.'}">${esc(words.assigned(assignedClashStudents))}</span>` : '',
    `<span class="ok">${esc(words.sections(Number(row.section_count || 0)))}</span>`,
  ].filter(Boolean).join('');
  return `<div class="tws-blocker-course${RP.studentBlockers.activeCourse === row.course_key ? ' active' : ''}"
      data-course-key="${esc(row.course_key)}"
      data-course-code="${esc(row.course_code)}"
      data-students="${Number(row.issue_student_count || row.unique_student_count || 0)}"
      data-requests="${Number(row.unresolved_course_count || 0)}"
      data-placement-ids='${esc(JSON.stringify(row.placement_ids || []))}'>
    <div class="tws-blocker-main">
      <div class="tws-blocker-title">
        <b>${esc(row.course_code || row.course_key)}</b>
        <span title="${esc(row.course_name || row.course_key || '')}">${esc(row.course_name || row.course_key || '')}</span>
      </div>
      <div class="tws-blocker-count"><b>${Number(row.issue_student_count || row.unique_student_count || 0)}</b>${IS_AR ? 'طالب' : 'students'}</div>
    </div>
    <div class="tws-blocker-meta">${meta}</div>
    ${samples ? `<div class="tws-blocker-students">${samples}</div>` : ''}
  </div>`;
}

function highlightCoursePlacements(courseKey, placementIds = []) {
  const ids = Array.isArray(placementIds) ? placementIds.filter(id => id != null) : [];
  openWeeksOf(p => ids.some(id => String(id) === String(p.id)));
  document.querySelectorAll('.tws-pane .cell.highlight').forEach(c => c.classList.remove('highlight'));
  let firstCell = null;
  let count = 0;
  ids.forEach(id => {
    document.querySelectorAll(`.tws-pane .cell[data-placement-id="${id}"]`).forEach(cell => {
      cell.classList.add('highlight');
      count += 1;
      if (!firstCell) firstCell = cell;
    });
  });
  if (!count && courseKey) {
    const wanted = normaliseCourseCode(courseKey);
    const wantedCode = normaliseCourseCode(String(courseKey).split('::', 1)[0]);
    const isWanted = placement => normaliseCourseCode(courseKeyOf(placement)) === wanted
      || normaliseCourseCode(placement.course_code) === wantedCode;
    openWeeksOf(isWanted);
    S.panes.slice(0, paneCount()).forEach(pane => {
      (pane.boardData?.placements || []).filter(isWanted).forEach(placement => {
        document.querySelectorAll(`.tws-pane .cell[data-placement-id="${placement.id}"]`).forEach(cell => {
          cell.classList.add('highlight');
          count += 1;
          if (!firstCell) firstCell = cell;
        });
      });
    });
  }
  if (firstCell) firstCell.scrollIntoView({ behavior: 'smooth', block: 'center' });
  setTimeout(() => document.querySelectorAll('.tws-pane .cell.highlight').forEach(c => c.classList.remove('highlight')), 3500);
  return count;
}

function aggregateCapacityCourses(boards) {
  const byCourse = new Map();
  boards.forEach(b => {
    const cap = RP.capacity[b.boardId];
    if (!cap) return;
    (cap.courses || []).forEach(c => {
      const key = c.course_key || c.course_code || '';
      if (!key) return;
      const prev = byCourse.get(key) || {
        course_key: key,
        course_code: c.course_code || key,
        course_name: c.course_name || '',
        demand: 0,
        raw_capacity: 0,
        placed_sections: 0,
        deficit: 0,
      };
      // Demand is scenario-level unique students, so count it once per
      // course. Capacity is physical seats, so sum it across visible boards.
      prev.demand = Math.max(prev.demand || 0, Number(c.demand || 0));
      prev.raw_capacity += Number(c.raw_capacity || 0);
      prev.placed_sections += Number(c.placed_sections || 0);
      if (!prev.course_name && c.course_name) prev.course_name = c.course_name;
      byCourse.set(key, prev);
    });
  });
  const courses = [...byCourse.values()].map(c => ({
    ...c,
    deficit: Math.max(0, Number(c.demand || 0) - Number(c.raw_capacity || 0)),
  })).sort((a, b) => (b.deficit || 0) - (a.deficit || 0) || (b.demand || 0) - (a.demand || 0) || a.course_code.localeCompare(b.course_code) || String(a.course_name || '').localeCompare(String(b.course_name || '')));
  const totals = courses.reduce((acc, c) => {
    acc.demand += Number(c.demand || 0);
    acc.raw_capacity += Number(c.raw_capacity || 0);
    acc.deficit += Number(c.deficit || 0);
    return acc;
  }, { demand: 0, raw_capacity: 0, deficit: 0 });
  return { courses, totals };
}

function renderRpanelCapacity(body) {
  const boards = aggregateVisibleBoardsData();
  if (!boards.length) {
    body.innerHTML = `<div class="tws-empty-state"><span class="ic">ⓘ</span>${IS_AR ? 'لم يتم تحميل أي لوحة' : 'No boards loaded yet'}</div>`;
    return;
  }
  // Token each parallel fetch against the current scenario id so a scenario
  // switch mid-flight doesn't overwrite fresh cache with stale results.
  const token = S.scenarioId;
  const fetches = boards
    .filter(b => !RP.capacity[b.boardId])
    .map(b => api(`/ops/tw/boards/${b.boardId}/capacity/`).then(d => {
      if (d && S.scenarioId === token) RP.capacity[b.boardId] = d;
    }));
  if (!fetches.length) { _renderCapacityNow(body, boards); return; }
  Promise.all(fetches).then(() => {
    // Another tab since, or closed: this one is drawn when it is opened again.
    if (S.scenarioId === token && RP.open && RP.tab === 'capacity') _renderCapacityNow(body, boards);
  });
}
function _renderCapacityNow(body, boards) {
  const { courses, totals } = aggregateCapacityCourses(boards);
  const totalDemand = totals.demand;
  const totalCap = totals.raw_capacity;
  const totalDeficit = totals.deficit;
  if (!courses.length) {
    body.innerHTML = `<div class="tws-empty-state"><span class="ic">ⓘ</span>${IS_AR ? 'لا توجد بيانات' : 'No capacity data'}</div>`;
    return;
  }
  let html = `<div class="tws-cap-totals">
    <div class="m"><span class="v">${totalDemand}</span><span class="l">${IS_AR ? 'الطلب' : 'Demand'}</span></div>
    <div class="m"><span class="v">${totalCap}</span><span class="l">${IS_AR ? 'السعة' : 'Capacity'}</span></div>
    <div class="m"><span class="v${totalDeficit > 0 ? ' deficit' : ''}">${totalDeficit}</span><span class="l">${IS_AR ? 'العجز' : 'Deficit'}</span></div>
  </div>`;
  courses.slice(0, 30).forEach(c => {
    const pct = c.demand > 0 ? Math.min(100, Math.round((c.raw_capacity / c.demand) * 100)) : 100;
    const name = c.course_name && c.course_name !== c.course_code ? `<em>${esc(c.course_name)}</em>` : '';
    html += `<div class="tws-cap-row">
      <div class="hd">
        <span class="code" title="${esc(c.course_key || c.course_code)}">${esc(c.course_code)}${name}</span>
        <span class="nums">${c.demand} / ${c.raw_capacity}${c.deficit > 0 ? ` · <b class="deficit">${esc(repairCode(`-${c.deficit}`))}</b>` : ''}</span>
      </div>
      <div class="bar${c.deficit > 0 ? ' deficit' : ''}"><span style="width:${pct}%"></span></div>
    </div>`;
  });
  if (courses.length > 30) {
    html += `<div class="tws-empty-state" style="padding:8px 0">${IS_AR ? 'وغيرها:' : '+'} ${courses.length - 30}${IS_AR ? '' : ' more'}</div>`;
  }
  body.innerHTML = html;
}

function parseRepairBlockedIds(raw) {
  const seen = new Set();
  return String(raw || '')
    .split(/[\s,;،؛]+/)
    .map(v => v.trim())
    .filter(Boolean)
    .map(v => Number.parseInt(v, 10))
    .filter(v => Number.isFinite(v))
    .filter(v => {
      if (seen.has(v)) return false;
      seen.add(v);
      return true;
    });
}

function buildRepairBlockedRequests(raw, placement) {
  const courseKey = placement?.course_key || placement?.course_code || '';
  return parseRepairBlockedIds(raw).map(studentId => ({
    student_id: studentId,
    course_key: courseKey,
    status: 'blocked',
    priority: 'normal',
    reason: 'manual_repair_panel',
    source: 'split_repair_panel',
  }));
}

function approvalStatusForCandidate(run, candidateId) {
  const rows = run?.approvals || [];
  const row = [...rows].reverse().find(item => String(item.candidate_id || '') === String(candidateId || ''));
  return row?.status || '';
}

function bestRepairCandidate(run) {
  return (run?.candidates || []).find(c => c.status === 'feasible') || null;
}

/* ── The repair panel's words ──────────────────────────────────
   The panel ("Analyse move"), its questions and the whole-board plan, in both
   languages. A count follows its word in Arabic, so no number takes a wrong
   plural. What a text isolates (a code, a time) repairHtml draws in <bdi>. */
const repairCount = (arabic, english) => (IS_AR ? n => `${arabic}: ${n}` : english);
const REPAIR_WORDS = {
  // The form
  noRoom: IS_AR ? 'بلا قاعة' : 'No room',
  conservative: IS_AR ? 'متحفظ' : 'Conservative',
  balanced: IS_AR ? 'متوازن' : 'Balanced',
  simulation: IS_AR ? 'محاكاة' : 'Simulation',
  simulationOnly: IS_AR ? 'محاكاة فقط' : 'Simulation only',
  oneSession: IS_AR ? 'اللقاء المحدد فقط' : 'Selected session only',
  allSessions: IS_AR ? 'كل اللقاءات مع المعمل' : 'All sessions + lab',
  lecturesOnly: IS_AR ? 'المحاضرات فقط' : 'Lectures only',
  blockedIds: IS_AR ? 'أرقام الطلاب العالقين (اختياري)، بينها فواصل' : 'Optional blocked student IDs, separated by commas',
  analysing: IS_AR ? 'جارٍ التحليل…' : 'Analysing...',
  analyse: IS_AR ? 'تحليل النقل' : 'Analyse move',
  // The number boxes
  feasible: IS_AR ? 'خيارات ممكنة' : 'Feasible',
  untested: IS_AR ? 'خيارات لم تُختبر' : 'Not tested',
  recovered: IS_AR ? 'لم يعودوا عالقين' : 'Recovered',
  lost: IS_AR ? 'مقررات تُفقد' : 'Lost',
  moved: IS_AR ? 'طلاب يُنقلون' : 'Moved',
  unresolved: IS_AR ? 'ما زالوا عالقين' : 'Unresolved',
  mode: IS_AR ? 'الوضع' : 'Mode',
  // An analysis, and one of its options
  best: IS_AR ? id => `أفضل خيار: ${ltrIsolate(id)}` : id => `Best candidate ${id}`,
  appliedOne: IS_AR ? id => `تم التطبيق: ${ltrIsolate(id)}` : id => `Applied ${id}`,
  rolledBackOne: IS_AR ? id => `تم الاسترجاع: ${ltrIsolate(id)}` : id => `Rolled back ${id}`,
  cached: IS_AR ? 'نتيجة محفوظة من تحليل سابق' : 'Cached result reused',
  runReport: IS_AR ? 'تقرير التحليل' : 'Run report',
  rollbackApplied: IS_AR ? 'استرجاع ما قبل الإصلاح' : 'Rollback applied repair',
  applied: IS_AR ? 'تم التطبيق' : 'Applied',
  approved: IS_AR ? 'تم الاعتماد' : 'Approved',
  rolledBack: IS_AR ? 'تم الاسترجاع' : 'Rolled back',
  lossBlocked: IS_AR ? 'مرفوض: مقررات تُفقد' : 'Loss blocked',
  notTested: IS_AR ? 'لم يُختبر' : 'Not tested',
  rejected: IS_AR ? 'مرفوض' : 'Rejected',
  inRoom: IS_AR ? room => `القاعة ${ltrIsolate(room)} · ` : room => `Room ${room} · `,
  changeRows: repairCount('سجلات تغيير الطلاب', n => `${n} audited student change row(s)`),
  details: IS_AR ? 'التفاصيل' : 'Details',
  report: IS_AR ? 'التقرير' : 'Report',
  approve: IS_AR ? 'اعتماد' : 'Approve',
  apply: IS_AR ? 'تطبيق' : 'Apply',
  fromTo: IS_AR
    ? (before, after) => (before && after ? `من ${before} إلى ${after}` : after ? `تسجيل جديد في ${after}` : before ? `خروج من ${before}` : 'بلا شعبة')
    : (before, after, arrow = '→', none = '—') => `${before || 'new'} ${arrow} ${after || none}`,
  // Its states
  counted: IS_AR ? (what, n) => `${what}: ${n}` : (what, n) => `${what} ${n}`,
  decision: IS_AR ? state => `القرار: ${state}` : state => `Decision ${state}`,
  preflightIs: IS_AR ? state => `الفحص المسبق: ${state}` : state => `Preflight ${state}`,
  rollbackIs: IS_AR ? state => `الاسترجاع: ${state}` : state => `Rollback ${state}`,
  runIs: IS_AR ? state => `التحليل: ${state}` : state => `Run ${state}`,
  approvalReady: IS_AR ? 'جاهز للاعتماد' : 'approval ready',
  approvalBlocked: IS_AR ? 'الاعتماد موقوف' : 'approval blocked',
  applyReady: IS_AR ? 'جاهز للتطبيق' : 'apply ready',
  applyBlocked: IS_AR ? 'التطبيق موقوف' : 'apply blocked',
  rerun: IS_AR ? 'يلزم تحليل جديد' : 're-run required',
  snapshotMatch: IS_AR ? 'لم تتغير البيانات منذ التحليل' : 'snapshot match',
  fingerprintMatch: IS_AR ? 'لم تتغير البيانات منذ التحليل' : 'fingerprint match',
  fingerprintChanged: IS_AR ? 'تغيّرت البيانات منذ التحليل' : 'fingerprint changed',
  status: IS_AR ? 'الحالة' : 'Status',
  skipped: IS_AR ? 'لم يُجرَ' : 'Skipped',
  preflightTitle: IS_AR ? 'الفحص المسبق للوضع الحالي' : 'Current-state preflight',
  rollbackTitle: IS_AR ? 'جاهزية الاسترجاع' : 'Rollback readiness',
  freshnessTitle: IS_AR ? 'حداثة التحليل' : 'Run freshness',
  timelineTitle: IS_AR ? 'سجل الإصلاح' : 'Audit timeline',
  timelineCut: IS_AR ? 'السجل مختصر' : 'log list truncated',
  // Its rank, its search and the requests behind it
  rank: repairCount('الترتيب', n => `Rank ${n}`),
  rankingTitle: IS_AR ? 'أسباب الترتيب' : 'Ranking evidence',
  reason: IS_AR ? 'السبب' : 'Reason',
  criterion: IS_AR ? (sense, value) => `${ltrIsolate(value)} (${sense})` : (sense, value) => `${sense} ${value}`,
  candidates: IS_AR ? (some, all) => `الخيارات: ${some}/${all}` : (some, all) => `${some}/${all} candidates`,
  solved: repairCount('خيارات حُسبت', n => `${n} solved`),
  ms: IS_AR ? n => `${n} ملّي ثانية` : n => `${n} ms`,
  budget: IS_AR ? n => `المهلة: ${n} ثانية` : n => `${n}s budget`,
  untestedInTime: repairCount('لم تُختبر (انتهى الوقت)', n => `${n} not tested (time ran out)`),
  demandTitle: IS_AR ? 'الطلبات العالقة' : 'Blocked demand',
  activeRequests: repairCount('طلبات قائمة', n => `${n} active request${n === 1 ? '' : 's'}`),
  explicitRequests: repairCount('أُدخلت يدوياً', n => `explicit ${n}`),
  scenarioRequests: repairCount('من السيناريو', n => `scenario ${n}`),
  alreadyRegistered: repairCount('مسجلون من قبل', n => `${n} already registered`),
  registered: IS_AR ? 'مسجل من قبل' : 'already registered',
  ignored: repairCount('مستبعدة', n => `${n} ignored`),
  cascade: IS_AR ? 'تغيير بالتتابع' : 'Cascade',
  courseCount: repairCount('المقررات', n => `${n} courses`),
  cascadeStudents: repairCount('طلاب تتغير لهم عدة مقررات', n => `${n} multi-course student${n === 1 ? '' : 's'}`),
  rejectedTitle: IS_AR ? 'مرفوض قبل الحساب' : 'Rejected before solver',
  unresolvedTitle: IS_AR ? 'لماذا بقوا عالقين' : 'Unresolved reason',
  eligibilityTitle: IS_AR ? 'فحص الأهلية' : 'Eligibility checks',
  stagesTitle: IS_AR ? 'مراحل الحساب' : 'Objective stages',
  stage: IS_AR
    ? (value, ms, branches) => `القيمة ${ltrIsolate(value)} · ${ms} ملّي ثانية · التفرعات ${branches}`
    : (value, ms, branches) => `${value} · ${ms} ms · ${branches} branches`,
  // How the solver worked
  flowArcs: repairCount('مسارات التدفق', n => `${n} flow arcs`),
  relaxed: repairCount('طلاب يمكن نقلهم', n => `${n} relaxed`),
  patterns: repairCount('الأنماط', n => `${n} patterns`),
  hints: repairCount('التلميحات', n => `${n} hints`),
  strategyTitle: IS_AR ? 'طريقة الحساب' : 'Solver strategy',
  activeVars: repairCount('المتغيرات المستخدمة', n => `${n} active vars`),
  studentVars: repairCount('المتغيرات لكل طالب وحده', n => `${n} student vars baseline`),
  budgetTitle: IS_AR ? 'مهلة الحساب' : 'Solver budget',
  candidateBudget: IS_AR ? n => `للخيار الواحد: ${n} ثانية` : n => `${n}s candidate budget`,
  stageBudget: IS_AR ? n => `للمرحلة الواحدة: ${n} ثانية` : n => `${n}s per stage`,
  runtime: IS_AR ? n => `زمن الحساب: ${n} ملّي ثانية` : n => `${n} ms runtime`,
  proved: IS_AR ? 'نتيجة مثبتة' : 'proved',
  bounded: IS_AR ? 'أفضل ما وُجد في المهلة' : 'bounded result',
  warmTitle: IS_AR ? 'البدء من الوضع الحالي' : 'Warm start',
  used: IS_AR ? 'مستخدم' : 'Used',
  notUsed: IS_AR ? 'غير مستخدم' : 'Not used',
  stableProfiles: repairCount('أنماط بلا تغيير', n => `${n} stable profiles`),
  currentAssignments: repairCount('الشعب الحالية', n => `${n} current assignments`),
  flowTitle: IS_AR ? 'اختصار التدفق الأقل كلفة' : 'Min-cost flow shortcut',
  studentCount: repairCount('الطلاب', n => `${n} students`),
  sectionCount: repairCount('الشعب', n => `${n} sections`),
  arcs: repairCount('المسارات', n => `${n} arcs`),
  lnsTitle: IS_AR ? `البحث المحدود (${ltrIsolate('LNS')})` : 'Bounded LNS fallback',
  neighbourhood: IS_AR ? 'مجموعة طلاب' : 'neighbourhood',
  vars: repairCount('المتغيرات', n => `${n} vars`),
  recoveredCount: repairCount('لم يعودوا عالقين', n => `${n} recovered`),
  fixed: repairCount('طلاب ثابتون', n => `${n} fixed`),
  attempts: repairCount('المحاولات', n => `${n} attempts`),
  cascadeTitle: IS_AR ? 'أثر التغيير بالتتابع' : 'Cascade impact',
  multiCourse: IS_AR ? 'تغيير عدة مقررات بالتتابع' : 'Multi-course cascade',
  direct: IS_AR ? 'إصلاح مباشر' : 'Direct repair',
  touchedCourses: repairCount('المقررات المتأثرة', n => `${n} touched courses`),
  requiredChanges: repairCount('التغييرات اللازمة', n => `${n} required changes`),
  courses: IS_AR ? 'المقررات' : 'Courses',
  compressionTitle: IS_AR ? 'جمع الطلاب المتشابهين' : 'Profile compression',
  profileCount: repairCount('الأنماط', n => `${n} profiles`),
  fewerVars: repairCount('متغيرات أقل', n => `${n} fewer vars later`),
  profileSolver: IS_AR ? 'استُخدم الحساب بالأنماط' : 'profile solver used',
  profileStudents: repairCount('الطلاب', n => `${n} student${n === 1 ? '' : 's'}`),
  conflictTitle: IS_AR ? 'قيود التعارض' : 'Conflict constraints',
  conflictEdges: repairCount('أزواج متعارضة', n => `${n} conflict edges`),
  grouped: repairCount('قيود جماعية', n => `${n} grouped`),
  pairwise: repairCount('قيود ثنائية', n => `${n} pairwise`),
  limitReached: IS_AR ? 'بلغ الحد الأعلى' : 'limit reached',
  // The questions before approve, apply and rollback
  repairOne: IS_AR ? id => `الإصلاح ${ltrIsolate(id)}` : id => `Repair ${id}`,
  noChanges: IS_AR ? 'لا يغيّر هذا الخيار شعبة أي طالب.' : 'No student changes were proposed for this candidate.',
  confirmTitle: IS_AR ? 'تأكيد الإصلاح' : 'Confirm repair action',
  confirm: IS_AR ? 'تأكيد' : 'Confirm',
  cancel: IS_AR ? 'إلغاء' : 'Cancel',
  close: IS_AR ? 'إغلاق' : 'Close',
  twoSections: IS_AR ? 'شعبتان' : 'Two sections',
  bothMove: IS_AR ? 'تُنقل الشعبتان معاً، والاسترجاع يعيدهما معاً.' : 'Both sections move together, and Rollback restores both.',
  safety: IS_AR ? 'الأمان' : 'Safety',
  rollback: IS_AR ? 'الاسترجاع' : 'Rollback',
  approveOne: IS_AR ? id => `اعتماد الإصلاح ${ltrIsolate(id)}` : id => `Approve repair ${id}`,
  approveSub: IS_AR ? 'يتحقق الاعتماد من الجدول الحالي ومن شعب الطلاب قبل أن يُتاح التطبيق.' : 'Approval validates current timetable and student assignments before enabling apply.',
  approveGate: IS_AR ? 'قبل الاعتماد' : 'Approval gate',
  preflight: IS_AR ? 'الفحص المسبق' : 'Preflight',
  approvePreflight: IS_AR ? 'يُعاد الآن فحص موعد الشعبة والقاعة وشعب الطلاب.' : 'Placement, room feasibility, and student assignment state will be rechecked now.',
  approveNoWrite: IS_AR ? 'لا يغيّر الاعتماد شيئاً في الجدول ولا في التسجيل.' : 'No timetable or registration write happens during approval.',
  approvalNotes: IS_AR ? 'ملاحظات الاعتماد (اختياري)' : 'Approval notes',
  applyOne: IS_AR ? id => `تطبيق الإصلاح ${ltrIsolate(id)}` : id => `Apply optimisation ${id}`,
  applySub: IS_AR ? 'يُحفظ نقل الشعبة وما يلزمه من تغيير شعب الطلاب.' : 'This writes the section move and audited student assignment changes.',
  applyWrite: IS_AR ? 'ما الذي يُحفظ' : 'Controlled write',
  transaction: IS_AR ? 'دفعة واحدة' : 'Transaction',
  applyTogether: IS_AR ? 'تُطبَّق تغييرات الجدول وشعب الطلاب معاً.' : 'Timetable and student assignment changes are applied together.',
  applyRollback: IS_AR ? 'يبقى الاسترجاع متاحاً ما لم تُغيَّر يدوياً شعب الطلاب التي وضعها الإصلاح.' : 'Rollback stays available as long as repair-owned assignments are not manually changed.',
  applyConfirm: IS_AR ? 'تطبيق الإصلاح' : 'Apply optimisation',
  rollbackOne: IS_AR ? id => `استرجاع ما قبل الإصلاح ${ltrIsolate(id)}` : id => `Rollback repair ${id}`,
  rollbackConfirm: IS_AR ? 'استرجاع ما قبل الإصلاح' : 'Rollback repair',
  rollbackSub: IS_AR ? 'تعود الشعبة إلى موعدها السابق، ويُلغى ما غيّره الإصلاح في شعب الطلاب.' : 'This restores the original placement and reverses repair-owned assignment changes.',
  rollbackSafety: IS_AR ? 'أمان الاسترجاع' : 'Rollback safety',
  ownership: IS_AR ? 'تغييرات الإصلاح وحدها' : 'Ownership check',
  ownershipRule: IS_AR ? 'لا يُسترجع إلا ما غيّره هذا الإصلاح في شعب الطلاب.' : 'Only assignments written by this repair run are rolled back.',
  manualEdits: IS_AR ? 'التعديلات اليدوية' : 'Manual edits',
  manualEditsRule: IS_AR ? 'إذا غُيّرت يدوياً شعبة طالب وضعها الإصلاح، يتوقف الاسترجاع للمراجعة.' : 'If a repair-owned assignment was changed manually, rollback stops for review.',
  // An option pressed on the board
  slotLoaded: IS_AR ? id => `تم تحميل الإصلاح ${ltrIsolate(id)}. راجعه في لوحة الإصلاح، ثم اعتمده وطبّقه منها.` : id => `Move optimisation ${id} loaded. Review, approve, then apply from the repair panel.`,
  slotSub: IS_AR ? 'تُنقل الشعبة المحددة، ويُطبَّق ما حُسب لهذه الخانة من تغيير شعب الطلاب.' : 'This will move the selected section and apply the audited student reassignment for this slot.',
  slotTitle: IS_AR ? 'إصلاح من الخانة مباشرة' : 'Direct slot optimisation',
  slotTarget: IS_AR ? 'الخانة المختارة' : 'Click target',
  slotSafety: IS_AR ? 'تُجرى فحوص الاعتماد والتطبيق كلها قبل أي حفظ.' : 'The existing approval preflight and transactional apply checks will run before any write.',
  slotRollback: IS_AR ? 'يبقى الاسترجاع متاحاً من لوحة الإصلاح بعد التطبيق.' : 'The optimisation remains rollbackable from the repair panel after apply.',
  slotApplying: IS_AR ? id => `جارٍ تطبيق الإصلاح ${ltrIsolate(id)}…` : id => `Applying optimisation ${id}...`,
  slotApplied: IS_AR ? id => `تم تطبيق الإصلاح ${ltrIsolate(id)}. الاسترجاع متاح من لوحة الإصلاح.` : id => `Optimisation ${id} applied. Rollback is available from the repair panel.`,
  // The whole-board plan
  planTitle: IS_AR ? 'خطة إصلاح الطلاب غير المحلولين' : 'Global unresolved-student repair',
  planSub: IS_AR ? 'خطة للسيناريو كله من إصلاحات محسوبة على طلابه' : 'Scenario-level plan using actual student repair runs',
  planAbout: IS_AR ? 'خطة إصلاح للسيناريو كله' : 'Global unresolved-student repair plan',
  planIntro: IS_AR ? 'تُبنى الخطة من طلبات السيناريو الحالية، ولا يُطبَّق شيء قبل اعتمادها. هدفها الأول تقليل عدد الطلاب العالقين.' : 'Build an approval-first plan from current scenario demand. The primary objective is to reduce unresolved students.',
  maxPlacements: IS_AR ? 'أقصى عدد للشعب' : 'Max placements',
  solverSeconds: IS_AR ? 'ثواني الحساب' : 'Solver seconds',
  courseKeys: IS_AR ? 'رموز المقررات (اختياري)، بينها فواصل' : 'Optional course keys, separated by commas',
  planHint: IS_AR ? 'اترك المقررات فارغة ليختار النظام أكثرها طلاباً عالقين. لا يُطبَّق شيء إلا بعد الاعتماد والفحص المسبق.' : 'Leave courses blank to let the system choose unresolved-student hotspots. Apply still requires approval and guarded preflight.',
  newPlan: IS_AR ? 'خطة جديدة' : 'New plan',
  buildPlan: IS_AR ? 'بناء الخطة' : 'Build plan',
  approvePlan: IS_AR ? 'اعتماد الخطة' : 'Approve plan',
  applyPlan: IS_AR ? 'تطبيق الخطة' : 'Apply plan',
  rollbackPlan: IS_AR ? 'استرجاع ما قبل الخطة' : 'Rollback plan',
  scenarioFirst: IS_AR ? 'اختر سيناريو أولاً' : 'Select a scenario first',
  before: IS_AR ? 'العالقون الآن' : 'Scenario unresolved',
  after: IS_AR ? 'العالقون بعد الخطة' : 'After plan',
  studentsRecovered: IS_AR ? 'لم يعودوا عالقين' : 'Students recovered',
  existingLost: IS_AR ? 'مقررات تُفقد' : 'Existing lost',
  items: IS_AR ? 'بنود الخطة' : 'Items',
  objective: IS_AR ? 'الهدف: الطلاب العالقون' : 'Objective: unresolved students',
  selectedOf: IS_AR ? (some, all) => `إصلاحات مختارة: ${some} (عمليات البحث: ${all})` : (some, all) => `${some} selected from ${all} scans`,
  searchesOf: IS_AR ? (some, all) => `عمليات البحث المكتملة: ${some} من ${all}` : (some, all) => `${some} of ${all} searches checked`,
  searchesFailed: repairCount('عمليات بحث لم تكتمل', n => `${n} search${n === 1 ? '' : 'es'} could not finish`),
  optionsUntested: repairCount('خيارات لم تُختبر (انتهى الوقت)', n => `${n} option${n === 1 ? '' : 's'} not tested (time ran out)`),
  pairItems: repairCount('بنود تنقل شعبتين', n => `${n} item${n === 1 ? '' : 's'} move${n === 1 ? 's' : ''} two sections`),
  approvalRequired: IS_AR ? 'يلزم الاعتماد' : 'approval required',
  crossBoard: IS_AR ? 'التعارض بين اللوحات للعلم فقط' : 'cross-board diagnostic only',
  skippedTitle: IS_AR ? 'إصلاحات تُركت' : 'Skipped opportunities',
  noItems: IS_AR
    ? 'لا يوجد إصلاح جاهز للتطبيق في الشعب التي فُحصت. افحص شعباً أكثر، أو استخدم «تحسين الحالي» لتقليل الطلاب العالقين في السيناريو كله.'
    : 'No apply-ready repair items were found for the scanned actual unresolved-student hotspots. Try a wider scan or use Optimise current for scenario-level unresolved-student improvement.',
  placement: IS_AR ? id => `اللقاء ${ltrIsolate(id)}` : id => `Placement ${id}`,
  course: IS_AR ? 'المقرر' : 'Course',
  movesToo: IS_AR ? section => `ينقل ${section} أيضاً` : section => `Moves ${section} too`,
  anotherSection: IS_AR ? 'شعبة أخرى' : 'another section',
  changes: IS_AR ? 'تغييرات الشعب' : 'Changes',
  itemRecovered: repairCount('طلاب لم يعودوا عالقين بهذا البند', n => `${n} distinct target student sample(s) recovered in this item.`),
  // Its building
  building: IS_AR ? 'جارٍ بناء الخطة' : 'Building the plan',
  buildingHow: IS_AR
    ? 'تُفحص كل شعبة مختارة بطريقتين: اللقاء وحده، ثم محاضراتها كلها معاً. وتدخل في ذلك الإصلاحات التي تنقل شعبتين، وتُجرَّب الإصلاحات المختارة معاً قبل عرضها.'
    : 'Every picked section is checked two ways: the meeting alone, and all its lectures together. Repairs that move two sections are included, and the chosen repairs are tried together before you see them.',
  someOf: IS_AR ? (some, all) => `${some} من ${all}` : (some, all) => `${some} of ${all}`,
  searchesDone: IS_AR ? 'عمليات بحث مكتملة' : 'Searches checked',
  choosing: IS_AR ? 'جارٍ اختيار الشعب التي ستُفحص…' : 'Choosing the sections to check…',
  trying: IS_AR ? 'جارٍ تجربة الإصلاحات المختارة معاً…' : 'Checking the chosen repairs together…',
  checking: IS_AR
    ? (section, how, some, all) => `جارٍ فحص ${ltrIsolate(section)}، ${how} (${some} من ${all})…`
    : (section, how, some, all) => `Checking ${section}, ${how} (${some} of ${all})…`,
  tooLong: IS_AR ? 'استغرق بناء الخطة وقتاً أطول من المسموح به.' : 'The plan took too long to build.',
  notBuilt: IS_AR
    ? why => `تعذّر بناء الخطة. راجع حالة السيناريو ثم حاول مرة أخرى.${why ? ` السبب: ${why}` : ''}`
    : why => `The plan could not be built${why ? `: ${why}` : ''}. Check the current scenario state and try again.`,
  planFailed: IS_AR ? 'فشل بناء خطة الإصلاح' : 'Global repair plan failed',
  planReady: IS_AR ? 'خطة الإصلاح جاهزة' : 'Global repair plan ready',
  planApproveFailed: IS_AR ? 'فشل اعتماد خطة الإصلاح' : 'Global repair approval failed',
  planApproved: IS_AR ? 'تم اعتماد خطة الإصلاح' : 'Global repair plan approved',
  planApplyFailed: IS_AR ? 'فشل تطبيق خطة الإصلاح' : 'Global repair apply failed',
  planApplied: IS_AR ? 'تم تطبيق خطة الإصلاح' : 'Global repair plan applied',
  planRollbackFailed: IS_AR ? 'فشل استرجاع ما قبل خطة الإصلاح' : 'Global repair rollback failed',
  planRolledBack: IS_AR ? 'تم استرجاع ما قبل خطة الإصلاح' : 'Global repair plan rolled back',
  // The questions before the plan is applied or rolled back
  planApplyTitle: IS_AR ? 'تطبيق خطة الإصلاح' : 'Apply global repair plan',
  planApplySub: IS_AR ? 'تُطبَّق البنود المعتمدة كلها، وتُحفظ تغييرات الجدول وشعب الطلاب.' : 'This applies all approved repair items and writes timetable/student assignment changes.',
  planWrite: IS_AR ? 'ما الذي يُحفظ' : 'Controlled global write',
  planTarget: IS_AR ? 'الهدف الأول' : 'Primary target',
  planTargetRule: IS_AR ? 'تقليل عدد الطلاب العالقين بإصلاحات حديثة معتمدة.' : 'Reduce unresolved students using fresh approved repair runs.',
  planSafetyRule: IS_AR ? 'يُفحص كل بند من جديد قبل حفظه.' : 'Each item uses the existing candidate preflight before write.',
  planPairRule: IS_AR ? 'بعض البنود تنقل شعبتين معاً، والاسترجاع يعيدهما معاً.' : 'Some items move two sections together; Rollback restores both.',
  planRollbackTitle: IS_AR ? 'استرجاع ما قبل خطة الإصلاح' : 'Rollback global repair plan',
  planRollbackSub: IS_AR ? 'يُلغى ما حفظته الخطة، من آخره إلى أوله.' : 'This rolls back the repair-owned writes in reverse order.',
  planOwnership: IS_AR ? 'تغييرات الخطة وحدها' : 'Ownership',
  planOwnershipRule: IS_AR ? 'لا يُسترجع إلا ما حفظته هذه الخطة.' : 'Only changes written by this global repair plan are rolled back.',
};

/* What the server says to this panel, on the Arabic page: its codes and its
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
  explicit_request: 'طلب مُدخل', explicit_student_id: 'رقم مُدخل', scenario_course_demand: 'طلبات السيناريو', split_repair_panel: 'لوحة الإصلاح',
  manual_repair_panel: 'أُدخل في لوحة الإصلاح', manual_request: 'طلب مُدخل يدوياً', manual_blocked_student_list: 'قائمة مُدخلة يدوياً', scenario_request_rows_target_course: 'طلب المقرر في السيناريو',
  normal: 'عادي', manual_approval: 'تلزمه موافقة', special_case: 'حالة خاصة', cannot_move: 'لا يُنقل', graduating: 'متوقع تخرجه', fixed: 'ثابت', priority_minimise_disruption: 'أقل تغيير ممكن',
  // Why an option cannot be approved, or needs care
  UNKNOWN: 'سبب غير معروف', REPAIR_SIMULATION_ONLY: 'محاكاة فقط', REPAIR_CANDIDATE_NOT_FEASIBLE: 'غير ممكن', REPAIR_CANDIDATE_NOT_SOLVED: 'لم يُحل',
  REPAIR_CANDIDATE_NOT_TESTED: 'لم يُختبر (انتهى الوقت)', REPAIR_MOVES_ANOTHER_SECTION: 'ينقل شعبة أخرى أيضاً', REPAIR_PARTNER_NOT_FULLY_CHECKED: 'الشعبة الأخرى لم تُفحص كاملة',
  REPAIR_EXISTING_LOSS_BLOCKED: 'مقررات مسجلة تُفقد', REPAIR_NO_STUDENT_CHANGES: 'لا تغيير لأي طالب', REPAIR_ALREADY_APPLIED: 'سبق تطبيقه', REPAIR_ALREADY_ROLLED_BACK: 'سبق استرجاعه',
  REPAIR_UNRESOLVED_REMAIN: 'يبقى طلاب عالقون', REPAIR_MOVES_EXISTING_STUDENTS: 'ينقل طلاباً مسجلين', REPAIR_MULTI_COURSE_CASCADE: 'يغيّر عدة مقررات بالتتابع', REPAIR_RUN_STALE: 'التحليل قديم',
  REPAIR_RUN_NOT_COMPLETED: 'التحليل لم يكتمل', REPAIR_RUN_FINGERPRINT_MISSING: 'لا بصمة للتحليل', REPAIR_RUN_FINGERPRINT_ERROR: 'تعذّر حساب البصمة', REPAIR_CANDIDATE_STALE: 'الخيار قديم',
  REPAIR_STALE_PLACEMENT: 'تغيّر موعد الشعبة', REPAIR_TARGET_PLACEMENT_MISSING: 'اللقاء غير موجود', REPAIR_SNAPSHOT_INCOMPLETE: 'الموعد السابق غير محفوظ',
  REPAIR_STALE_STUDENT_ASSIGNMENT: 'تغيّرت شعبة طالب', REPAIR_CHANGE_INVALID: 'تغيير غير صالح', REPAIR_ROLLBACK_STALE_PLACEMENT: 'تغيّر موعد الشعبة بعد الإصلاح',
  REPAIR_ROLLBACK_STALE_STUDENT_ASSIGNMENT: 'تغيّرت شعبة طالب بعد الإصلاح', REPAIR_ROLLBACK_CHANGE_INVALID: 'تغيير لا يمكن استرجاعه', SCENARIO_PUBLISHED: 'السيناريو منشور',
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
  scenario_mutable: 'السيناريو قابل للتعديل', target_placement_applied: 'موعد الشعبة بعد الإصلاح', before_snapshot_available: 'الموعد السابق محفوظ', repair_owned_assignments: 'تغييرات الإصلاح',
  no_applied_repair_candidate: 'لا إصلاح مطبَّق',
  'Cannot rollback a published scenario': 'لا يمكن الاسترجاع في سيناريو منشور',
  'Scenario is still mutable.': 'ما زال السيناريو قابلاً للتعديل.',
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
  analysis_completed: 'اكتمال التحليل', scenario_fingerprint: 'بيانات السيناريو', repair_lifecycle: 'حالة الإصلاح',
  'Repair analysis completed successfully.': 'اكتمل التحليل بنجاح.',
  'Only completed repair analyses can be trusted for approval.': 'لا يُعتمد إلا على تحليل مكتمل.',
  'No analysis fingerprint was stored for this repair run.': 'لم تُحفظ بصمة لهذا التحليل.',
  'Run a fresh analysis so the recommendation can be tied to a scenario fingerprint.': 'أجرِ تحليلاً جديداً لتُحفظ معه بصمة السيناريو.',
  'Current scenario fingerprint could not be calculated.': 'تعذّر حساب بصمة السيناريو الحالي.',
  'Run a fresh analysis; current scenario fingerprint could not be calculated.': 'أجرِ تحليلاً جديداً؛ تعذّر حساب بصمة السيناريو الحالي.',
  'Current timetable, assignments, rooms and eligibility inputs match the analysis snapshot.': 'الجدول وشعب الطلاب والقاعات والأهلية كما كانت عند التحليل.',
  'Current timetable, assignments, rooms or eligibility inputs changed after the analysis.': 'تغيّر الجدول أو شعب الطلاب أو القاعات أو الأهلية بعد التحليل.',
  'Current scenario state changed after this analysis; run a fresh repair analysis before approval.': 'تغيّر السيناريو بعد هذا التحليل؛ أجرِ تحليلاً جديداً قبل الاعتماد.',
  'No applied or rolled-back repair blocks this analysis from being reviewed.': 'لا يمنع مراجعةَ هذا التحليل إصلاحٌ مطبَّق ولا مسترجَع.',
  'The repair candidate has already been applied; use rollback readiness for the operational state.': 'سبق تطبيق الإصلاح؛ انظر جاهزية الاسترجاع لمعرفة وضعه الآن.',
  'The applied repair has been rolled back; run a fresh analysis for new recommendations.': 'استُرجع ما قبل الإصلاح؛ أجرِ تحليلاً جديداً للحصول على خيارات جديدة.',
  'Run a fresh repair analysis before trusting or applying this recommendation.': 'أجرِ تحليلاً جديداً قبل اعتماد هذا الخيار أو تطبيقه.',
  'This repair run still matches the current scenario inputs.': 'ما زال هذا التحليل مطابقاً للسيناريو الحالي.',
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
  'No exact StudentTermSection rows or whole-scenario evaluator assignment baseline exist for this scenario': 'لا توجد شعب محددة للطلاب في هذا السيناريو',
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
  'The other section is now shared with another scenario': 'أصبحت الشعبة الأخرى مشتركة مع سيناريو آخر',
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
  'Cannot modify a published scenario': 'لا يمكن تعديل سيناريو منشور',
  'This repair run has already been applied': 'سبق تطبيق هذا الإصلاح',
  'Candidate must be approved before it can be applied': 'لا يُطبَّق الخيار قبل اعتماده',
  'Cannot materialize evaluator assignment baseline without scenario demand students': 'لا طلبات للطلاب في هذا السيناريو',
  'Current evaluator assignment baseline is unavailable for apply': 'شعب الطلاب الحالية غير متاحة للتطبيق',
  'Repair candidate not found': 'الخيار غير موجود',
  'Scenario not found': 'السيناريو غير موجود', 'Global repair plan not found': 'خطة الإصلاح غير موجودة', 'Invalid global repair plan payload': 'طلب بناء الخطة غير صالح',
  'scenario_id is required': 'لم يُحدد السيناريو', 'course_keys must be an array': 'قائمة المقررات غير صالحة', 'limits must be an object': 'حدود الحساب غير صالحة',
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
  return SPLIT_MOVE_WORDS.evidence(text);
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
const repairChip = (text, tone = '') => safeHtml`<span class="tws-repair-chip${tone && ` ${tone}`}">${repairHtml(text)}</span>`;
/* The same for the rest of the page, whose English stays as it was written. In a
   flex box use esc(text) instead: its parts would lose the spaces between them. */
const saidHtml = text => (IS_AR ? repairHtml(text) : text);

/* ── The rest of the page in both languages ────────────────────
   What its own lists, buttons and notices say more than once, or with a value
   in it. A count follows its word in Arabic, as in the repair panel. */
const PAGE_WORDS = {
  // The code font: in Arabic the style sheet's, which has Naskh letters.
  mono: IS_AR ? 'var(--font-mono)' : safeHtml`'JetBrains Mono',monospace`,
  // (A stored class may be on a day the tables have no column for.)
  day: day => (IS_AR && (DAY_LABELS[DAYS.indexOf(day)] || { FRI: 'الجمعة', SAT: 'السبت' }[day])) || day,
  at: (day, start) => `${PAGE_WORDS.day(day)} ${repairCode(start)}`,
  hours: (start, end) => (IS_AR ? ltrIsolate(`${start}–${end}`) : `${start}-${end}`),
  // The four days an English section meets on
  englishDays: () => ['SUN', 'MON', 'WED', 'THU'].map(PAGE_WORDS.day).join(' / '),
  seconds: n => (IS_AR ? `${n} ث` : `${n}s`),
  credits: n => (IS_AR ? pluralAr(n, { one: 'ساعة واحدة', two: 'ساعتان', few: '{n} ساعات', many: '{n} ساعة', other: '{n} ساعة' }) : `${n}h`),
  term: n => (IS_AR ? `المستوى ${n}` : `T${n}`),
  comma: IS_AR ? '، ' : ', ',
  course: IS_AR ? 'المقرر' : 'Course',
  board: id => `${IS_AR ? 'اللوحة' : 'Board'} ${id}`,
  versus: (one, other) => `${repairCode(one)} ${IS_AR ? 'مع' : 'vs'} ${repairCode(other)}`,
  seats: repairCount('المقاعد', n => `${n} seats`),
  students: repairCount('الطلاب', n => `${n} students`),
  moreStudents: repairCount('وآخرون', n => `+${n} more`),
  bothCourses: repairCount('طلاب يحتاجون إلى المقررين', n => `${n} students with common course demand`),
  issue: {
    overlap: IS_AR ? 'تعارض زمني داخل اللوحة' : 'Same-board time clash',
    instructor: IS_AR ? 'تعارض مدرس' : 'Instructor clash',
    room: IS_AR ? 'تعارض قاعة' : 'Room clash',
    cross: IS_AR ? 'تداخل محتمل في طلب المقررات عبر اللوحات' : 'Potential course-demand overlap across boards',
  },
  currentSlot: IS_AR ? 'الخانة الحالية' : 'Current slot',
  cleanRooms: IS_AR ? 'تعيين القاعات المناسبة' : 'Assign clean rooms',
  // Placing a new section
  critical: repairCount('التعارضات الحرجة', n => `${n} critical conflict(s)`),
  warnings: repairCount('التحذيرات', n => `${n} warning(s)`),
  affected: repairCount('الطلاب المتأثرون', n => `${n} affected student(s)`),
  pattern: IS_AR ? 'النمط:' : 'Pattern',
  lab: IS_AR ? 'معمل' : 'Lab',
  slot: IS_AR ? 'خانة' : 'Slot',
  noSlots: IS_AR ? 'لا توجد خانات فارغة ظاهرة' : 'No empty target slots visible',
  otherSlots: repairCount('خانات فارغة أخرى', n => `${n} empty fallback target(s)`),
  rankedSlots: (n, clean) => (IS_AR ? `الخانات المرشحة: ${n}، السليمة منها: ${clean}` : `${n} ranked target(s), ${clean} clean`),
  // Why a move is not made for the user
  worse: {
    missing: IS_AR ? 'لم يعد هذا الخيار موجوداً' : 'missing candidate',
    teacher: IS_AR ? 'المدرس غير متاح في هذا الوقت' : 'the teacher is not available at this time',
    lost: repairCount('مقررات مسجلة تُفقد', n => `would lose ${n} existing course${n === 1 ? '' : 's'}`),
    noExact: IS_AR ? 'لا حل بالإصلاح الدقيق' : 'no exact repair solution',
    pair: repairCount('تعارضات زائدة مع الشعبة المرافقة', n => `adds ${n} pair conflict${n === 1 ? '' : 's'}`),
    clashes: repairCount('تعارضات زائدة لطلاب', n => `adds ${n} real student clash${n === 1 ? '' : 'es'}`),
    requests: repairCount('طلبات مقررات عالقة زائدة', n => `adds ${n} blocked course request${n === 1 ? '' : 's'}`),
    blocked: repairCount('طلاب عالقون زائدون', n => `adds ${n} blocked student${n === 1 ? '' : 's'}`),
    worsens: repairCount('طلاب يسوء وضعهم', n => `worsens ${n} student${n === 1 ? '' : 's'}`),
    critical: repairCount('مشكلات حرجة زائدة', n => `adds ${n} critical issue${n === 1 ? '' : 's'}`),
    outcome: IS_AR ? 'يسوء وضع الطلاب' : 'worsens student outcome',
    local: IS_AR ? 'تعارض مع المدرس أو المقرر نفسه' : 'creates a hard local conflict',
    target: IS_AR ? 'يبقى تعارض حرج في هذه الخانة' : 'keeps a critical target conflict',
  },
  fixPaused: why => (IS_AR ? `أُوقف الحل الموجَّه: ${why}. راجعه يدوياً.` : `Guided fix paused: ${why}. Review manually.`),
  movePaused: why => (IS_AR ? `أُوقف النقل: ${why}. عاينه يدوياً أولاً.` : `Move paused: ${why}. Preview it manually first.`),
  moveAgainst: why => (IS_AR ? `أُوقف النقل: ${why}.` : `Move paused: ${why}.`),
  movesUnread: why => `${IS_AR ? 'تعذّر فحص بعض النقلات.' : 'Some moves could not be checked.'} ${SPLIT_MOVE_WORDS.evidence(why)}`,
  moveUnread: why => `${IS_AR ? 'تعذّر فحص النقلة، فلم تُنفَّذ.' : 'The move could not be checked, so it was not made.'} ${SPLIT_MOVE_WORDS.evidence(why)}`,
  moved: (label, when) => (IS_AR ? `نُقلت ${ltrIsolate(label)} إلى ${when}` : `Applied ${label} to ${when}`),
  /* A suggested move that the exact analysis could not judge. With why, for the answers of the
     server that say something to a planner; in Arabic in the repair panel's words. */
  unjudged: state => {
    const outOfTime = IS_AR ? 'انتهى الوقت' : 'time ran out', noRoom = IS_AR ? 'لا توجد قاعة متاحة بلا تعارض' : 'no clean room is available';
    const why = {
      too_large: IS_AR ? 'الطلاب المتأثرون أكثر من حد الحساب' : 'too many students are affected',
      budget_exhausted: outOfTime, unknown: outOfTime, NO_POLICY_CLEAN_ROOM: noRoom, LOCK_RESPECT: noRoom,
    }[state];
    return `${IS_AR ? 'تعذّر فحص هذه النقلة فحصاً كاملاً' : 'This move could not be fully checked'}${why ? `: ${why}` : ''}.`;
  },
  changed: IS_AR ? 'تغيّر الجدول المعروض في هذه الأثناء' : 'the timetable on the screen has changed meanwhile',
  noStudents: IS_AR ? 'لا أعداد طلاب محفوظة لهذا الجدول.' : 'This timetable holds no student numbers.',
  unchecked: IS_AR ? 'لم يثبت أنه آمن' : 'not validated safe',
  taken: IS_AR ? 'لم تعد الخانة فارغة' : 'the target slot is no longer empty',
  // Students who cannot register a course
  blockers: {
    clash: repairCount('كل الشعب تتعارض', n => `all clash ${n}`),
    mixed: repairCount('أسباب مختلفة', n => `mixed ${n}`),
    full: repairCount('الشعب ممتلئة', n => `full ${n}`),
    reserve: repairCount('مقاعد محجوزة فقط', n => `reserve ${n}`),
    assigned: repairCount('في شعبتين متداخلتين', n => `assigned clash ${n}`),
    sections: repairCount('الشعب', n => `${n} section(s)`),
  },
};

/* What the server says outside the repair panel: its next actions, publish
   checks, evidence of a time or a room, results of a run and refusals, each by
   its exact text. They stay English in the server and in what it stores;
   tests/test_timetable_split_page_arabic.py collects them there and fails when
   one has no Arabic here or among the repair panel's (REPAIR_SAID_AR). */
const SERVER_SAID_AR = {
  // The next actions
  'Publish blocker': 'حاجز نشر', 'Resolve before publishing': 'يُحل قبل النشر', 'Preview candidate slots': 'معاينة الخانات المرشحة',
  'Move one section': 'نقل إحدى الشعبتين', 'Open room mode': 'اختيار القاعة', 'Full-section wizard required': 'توضع الشعبة بكل لقاءاتها معاً',
  'Click required section': 'انقر الشعبة المطلوبة',
  readiness_blocker: 'جاهزية النشر', student_time_clash: 'تعارض زمني', instructor_clash: 'تعارض مدرس', room_clash: 'تعارض قاعة',
  unassigned_room: 'بلا قاعة', missing_section: 'شعبة ناقصة',
  // The publish checks
  'No boards in this scenario': 'السيناريو بلا لوحات',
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
  scenario_course_requests: 'طلبات السيناريو',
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
  'planner result missing': 'لا توجد نتيجة', 'No student profiles found for scenario': 'لا بيانات طلاب لهذا السيناريو',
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
  'Cannot modify published scenario': 'لا يمكن تعديل سيناريو منشور', 'Cannot modify published scenario.': 'لا يمكن تعديل سيناريو منشور.',
  'Cannot edit published scenario': 'لا يمكن تعديل سيناريو منشور', 'Scenario is already published': 'السيناريو منشور من قبل',
  'Board not found': 'اللوحة غير موجودة', 'Placement not found': 'اللقاء غير موجود', 'TermSection not found': 'الشعبة غير موجودة', 'Section not found': 'الشعبة غير موجودة',
  'Slot template not found': 'قالب الأوقات غير موجود', 'name is required': 'الاسم مطلوب', 'scenario_id and label are required': 'السيناريو واسم اللوحة مطلوبان',
  'year, semester, and program are required': 'السنة والفصل والبرنامج مطلوبة', 'year and semester must be integers': 'السنة والفصل يُكتبان بالأرقام',
  'academic_year must be 4 digits': 'تُكتب السنة بأربعة أرقام', 'term must be 1, 2, or 3': 'الفصل 1 أو 2 أو 3',
  'Some time slots are not valid': 'بعض الأوقات غير صالحة',
  'Flagged default columns (online windows, policy columns) must stay as they are': 'تبقى الأعمدة الخاصة (أوقات المقررات عن بُعد وأعمدة الإنجليزية) كما هي',
  'Unknown timetable engine': 'محرك الجدولة غير معروف',
  'Cannot rebuild a scenario with physical section copies on another scenario; resolve shared section ownership first.':
    'لا يمكن إعادة بناء هذا السيناريو: بعض شعبه موضوعة في سيناريو آخر أيضاً. حدّد أولاً أي سيناريو يملك هذه الشعب المشتركة.',
  'The new scheduler engine builds on its own fixed grid: custom time slots need the current generator.': 'للمحرك الجديد أوقاته الثابتة؛ استخدم المولّد الحالي مع الأوقات المخصصة.',
  "Choose M or F for the scheduler's single-gender timetable.": `اختر ${ltrIsolate('M')} أو ${ltrIsolate('F')}؛ جدول المحرك الجديد لشطر واحد.`,
  'Scheduler requires 1-8 runs, positive finite search/confirmation budgets, and clash_tolerance between 0 and 1.': 'إعدادات المحرك الجديد غير صالحة.',
  'This scenario has no columns to block': 'لا أعمدة أوقات في هذا السيناريو لحجبها', 'start must be a column start of this scenario': 'الوقت ليس بداية عمود في هذا السيناريو',
  'This scenario is being updated by a planner job. Wait for it to finish.': 'تعمل عملية جدولة على هذا السيناريو الآن. انتظر حتى تنتهي.',
  'Another timetable action is using the solver. Retrying shortly.': 'محرك الحساب مشغول بعملية أخرى. ستُعاد المحاولة بعد قليل.',
  'The server is busy with other previews. Retrying shortly.': 'الخادم مشغول بمعاينات أخرى. ستُعاد المحاولة بعد قليل.',
  // Refusals: a section and its time
  'Duplicate placement for this section/day/time': 'لهذه الشعبة لقاء في هذا اليوم والوقت من قبل', 'Duplicate placement for this section/day/time on this board': 'لهذه الشعبة لقاء في هذا اليوم والوقت على هذه اللوحة',
  'Duplicate placement at new position': 'لهذه الشعبة لقاء في الموعد الجديد من قبل', 'Duplicate English section placement': 'شعبة الإنجليزية موضوعة من قبل',
  'Duplicate placement at English pattern destination': 'لشعبة الإنجليزية لقاء في الموعد الجديد من قبل',
  "TermSection is outside this board's scenario or programme": 'الشعبة ليست من سيناريو هذه اللوحة أو برنامجها',
  "Section is outside the target board's scenario or programme.": 'الشعبة ليست من سيناريو هذه اللوحة أو برنامجها.',
  'This section is also placed by another scenario.': 'هذه الشعبة موضوعة في سيناريو آخر أيضاً.',
  'This section is also placed by another scenario, which owns its time and room.': 'هذه الشعبة موضوعة في سيناريو آخر، وهو الذي يحدد وقتها وقاعتها.',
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
  'Programme term must be between 1 and 20.': 'المستوى من 1 إلى 20.', "Change the weekly meetings with the course's weekly-meetings control.": 'غيّر اللقاءات الأسبوعية من خيار اللقاءات في المقرر.',
  'Grouping sections by programme is not enabled.': 'ترتيب الشعب حسب البرنامج غير مفعّل.',
  'This section belongs to another scenario or to the registrar; mark it there.': 'هذه الشعبة لسيناريو آخر أو للقبول والتسجيل؛ غيّرها هناك.',
  "Choose one of this scenario's programmes, or Any.": 'اختر أحد برامج هذا السيناريو، أو «الكل».',
  // Refusals: a copy
  'Could not reserve a copy name. Please try again.': 'تعذّر حجز اسم للنسخة. حاول مرة أخرى.',
  'A scenario with this name already exists for this year and term.': 'يوجد سيناريو بهذا الاسم في السنة والفصل نفسيهما.',
  'Different physical sections share the same course key and section label. Resolve those section identities before copying this scenario.': 'في السيناريو شعبتان مختلفتان بالمقرر والرقم نفسيهما. صحّحهما قبل النسخ.',
  'A referenced section has conflicting instructor allocations in different scopes. Resolve those allocations before copying this scenario.': 'لإحدى الشعب مدرسون مختلفون في أكثر من نطاق. صحّح إسنادها قبل النسخ.',
  'name must not contain a null character.': 'في الاسم رمز غير صالح.', 'name must contain valid Unicode text.': 'في الاسم رمز غير صالح.',
  // Refusals: the electives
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
  .replace(new RegExp(SAID_WHEN, 'g'), (_, day, start, end) => SPLIT_MOVE_WORDS.when(day, start, end))
  .replace(new RegExp(`${SAID_DAY} ${SAID_TIME}`, 'g'), (_, day, start) => PAGE_WORDS.at(day, start));
/* "2 × 100 min" in the digits the course list writes it with. */
const saidLengths = text => `${text.replace(/ min$/, '').replace(/\d/g, digit => '٠١٢٣٤٥٦٧٨٩'[digit])} دقيقة`;
const saidSections = text => text.split(' / ').map(repairCode).join(' / ');
/* What the server names of a longer list, and how many it does not. */
function saidExamples(text, words) {
  const [, named, more] = /^(.*?)(?: \+(\d+) more)?$/.exec(text);
  return `${named.split('; ').map(words).join('؛ ')}${more ? ` (وغيرها: ${more})` : ''}`;
}
/* A name inside its sentence (a board, a teacher, a scenario) stays as it was typed, also one
   that is a word of the server's own, such as a board called F. */
const saidName = name => SPLIT_MOVE_WORDS.evidence(name);
/* Its sentences with a number, a code or a name in them. */
const SERVER_SAID_PATTERNS_AR = [
  // A time, two times, and where they are
  [`^${SAID_WHEN}$`, (day, start, end) => SPLIT_MOVE_WORDS.when(day, start, end)],
  [`^(?:(Room )?(.+): )?${SAID_DAY} ${SAID_TIME}(?:-${SAID_TIME})? vs ${SAID_DAY} ${SAID_TIME}(?:-${SAID_TIME})?$`, (room, who, day, start, end, day2, start2, end2) => {
    const [one, other] = [[day, start, end], [day2, start2, end2]].map(at => (at[2] ? SPLIT_MOVE_WORDS.when(...at) : PAGE_WORDS.at(...at)));
    return `${who ? `${room ? `القاعة ${repairCode(who)}` : saidName(who)}: ` : ''}${one} مع ${other}`;
  }],
  [`^Same-board overlap at (.+)$`, when => `تداخل داخل اللوحة: ${saidTimes(when)}`],
  [`^(?:(.+): )?(\\S+) is at ${SAID_WHEN}$`, (board, section, ...at) => `${board ? `${saidName(board)}: ` : ''}${repairCode(section)}، ${SPLIT_MOVE_WORDS.when(...at)}`],
  [`^(.+) at ${SAID_WHEN}$`, (where, ...at) => `${saidName(where)}، ${SPLIT_MOVE_WORDS.when(...at)}`],
  [`^(.+?):? ${SAID_WHEN}$`, (where, ...at) => `${saidName(where)}: ${SPLIT_MOVE_WORDS.when(...at)}`],
  // The evidence of a time or a room
  [/^Same course section (.+)$/, section => `شعبة أخرى من المقرر نفسه: ${repairCode(section)}`],
  [/^(\d+) students also need (.+)$/, (n, section) => `طلاب يحتاجون إلى ${repairCode(section)} أيضاً: ${n}`],
  [/^Instructor clash: (.+)$/, who => `تعارض مدرس: ${saidName(who)}`],
  [/^Room clash: (.+)$/, room => `تعارض قاعة: ${repairCode(room)}`],
  [/^(\S+) already uses this room$/, section => `${repairCode(section)} في هذه القاعة`],
  [/^Room occupied on (.+): (.+)$/, (board, room) => `القاعة ${repairCode(room)} مشغولة على ${saidName(board)}`],
  [/^Room (.+)$/, room => `القاعة ${repairCode(room)}`],
  [/^(\d+) affected student\(s\)$/, n => PAGE_WORDS.affected(n)],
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
    `المقرر ${repairCode(course)} مضبوط على ${saidLengths(lengths)} أسبوعياً، وليس في هذا السيناريو عمود مدته ١٠٠ دقيقة للمحاضرات الحضورية`)],
  [/^Board '(.*)': (\S+ \S+) meets ([\d +]+ min) a week; this scenario teaches \S+ as (.+)$/, (board, section, placed, expected) => (
    `اللوحة «${saidName(board)}»: تجتمع ${repairCode(section)} بواقع ${saidLengths(placed)}، لكن المقرر مضبوط على ${saidLengths(expected)}`)],
  [new RegExp(`^Board '(.*)': (\\S+ \\S+) meets in (.+) \\(${SAID_WHEN}\\), a window kept for online courses$`), (board, section, window, ...at) => (
    `اللوحة «${saidName(board)}»: تجتمع ${repairCode(section)} في «${saidName(window.replace(/^Online (?=\d)/, 'عن بُعد '))}» (${SPLIT_MOVE_WORDS.when(...at)})، وهي فترة مخصصة للمقررات عن بُعد`)],
  [/^(\d+) sections? at different days or times on different boards: (.+)$/, (n, list) => (
    `شعب في أيام أو أوقات مختلفة بين اللوحات: ${n}. ${saidExamples(list, one => one.replace(/^(\S+ \S+) \((.+)\)$/, (_, section, boards) => (
      `${repairCode(section)} (${boards.split(' / ').map(board => board.replace(/^(.*?): (.+)$/, (__, name, times) => `${saidName(name)}: ${saidTimes(times).replace(/, /g, '، ')}`)).join(' / ')})`)))}`)],
  [/^(\d+) meetings in a room also booked on another board at that time: (.+)$/, (n, list) => (
    `لقاءات في قاعة محجوزة على لوحة أخرى في الوقت نفسه: ${n}. ${saidExamples(list, one => one.replace(new RegExp(`^(.+) ${SAID_WHEN} \\((.+)\\)$`), (_, room, day, start, end, classes) => (
      `${repairCode(room)} ${SPLIT_MOVE_WORDS.when(day, start, end)} (${classes.split(', ').map(held => held.replace(/^(\S+ \S+) on (.+)$/, (__, section, boards) => (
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
    `السيناريو ${has === 'ALL' ? 'للشطرين معاً' : `ل${serverSaid(has)}`}، والبناء مطلوب ل${serverSaid(asked)}. الجدول لشطر واحد؛ أعد التوليد مع تحديد الشعبة ${ltrIsolate(asked)}.`)],
  [/^(\d+) placement\(s\) in this scenario are locked\. This engine rebuilds the whole week/, n => (
    `في هذا السيناريو لقاءات مقفلة: ${n}. يبني المحرك الجديد الأسبوع كله ويحذفها؛ افتح أقفالها أولاً، أو ابنِ في سيناريو جديد.`)],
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
  [/^Scenario '(.*)' already exists for (.+)$/, (name, term) => `يوجد سيناريو باسم «${saidName(name)}» في ${ltrIsolate(term)}`],
  [/^Cannot publish: (\d+) blockers?$/, n => `لا يمكن النشر. حواجز النشر: ${n}`],
  [/^Board '(.*)' already exists in this scenario$/, name => `توجد لوحة باسم «${saidName(name)}» في هذا السيناريو`],
  [/^This change would leave (\d+) meeting\(s\) off the grid and remove (\d+) flagged column\(s\)$/, (n, columns) => `بهذا التعديل تبقى لقاءات خارج الجدول: ${n}، وتُحذف أعمدة خاصة: ${columns}`],
  [/^This timetable is for (.+)\. A board for (.+) belongs in a timetable of its own\.$/, (has, other) => `هذا الجدول لبرامج ${ltrIsolate(has)}. ولوحة ${ltrIsolate(other)} مكانها جدول آخر.`],
  [/^(.+) is not in this scenario's section budget\.$/, course => `${course === 'This course' ? 'المقرر' : `المقرر ${repairCode(course)}`} ليس بين شعب هذا السيناريو.`],
  [/^(.+)'s programme default has changed since the page was drawn; it was not saved\. Read the list again\.$/, course => `تغيّر إعداد ${repairCode(course)} في البرنامج بعد فتح الصفحة، فلم يُحفظ. حدّث القائمة.`],
  [/^(.+)'s programmes differ on its weekly meetings, so there is no programme default to use\.$/, course => `تختلف برامج ${repairCode(course)} في لقاءاته الأسبوعية، فلا إعداد واحداً لها.`],
  [/^No programme of this scenario has set (.+)'s weekly meetings\.$/, course => `لم يحدد أي برنامج في هذا السيناريو لقاءات ${repairCode(course)} الأسبوعية.`],
  [/^(.+) names two courses in this scenario's programmes, so its programme default cannot be told; open the course by its name\.$/, course => `الرمز ${repairCode(course)} لمقررين في برامج هذا السيناريو، فلا يُعرف إعداده؛ افتح المقرر باسمه.`],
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
const serverSaid = text => (IS_AR ? serverArabic(text) || SPLIT_MOVE_WORDS.evidence(String(text ?? '')) : text);

function repairMetricHtml(label, value, cls = '') {
  return safeHtml`<div class="tws-repair-metric ${cls}"><b>${value ?? 0}</b><span>${label}</span></div>`;
}

function repairModeLabel(mode) {
  const labels = {
    conservative: REPAIR_WORDS.conservative,
    balanced: REPAIR_WORDS.balanced,
    simulation: REPAIR_WORDS.simulation,
  };
  return labels[String(mode || '').toLowerCase()] || REPAIR_WORDS.conservative;
}

function repairSolverStrategyLabel(strategy) {
  if (IS_AR) return repairSaid(strategy || 'Not solved');
  const labels = {
    min_cost_flow: 'Min-cost flow',
    profile_pattern_cp_sat: 'Profile CP-SAT',
    large_neighbourhood_cp_sat: 'Bounded LNS',
    student_level_cp_sat: 'Student CP-SAT',
    not_tested: 'Not tested',
  };
  return labels[String(strategy || '')] || (strategy ? String(strategy).replace(/_/g, ' ') : 'Not solved');
}

function repairSolverStrategyChipsHtml(exact) {
  if (!exact?.solver_strategy) return '';
  const flow = exact.min_cost_flow || {};
  const lns = exact.large_neighbourhood || {};
  const profile = exact.profile_solver || {};
  const warm = exact.warm_start || {};
  const budget = exact.solver_budget || {};
  const chips = [repairChip(repairSolverStrategyLabel(exact.solver_strategy), 'good')];
  if (flow.used) chips.push(repairChip(REPAIR_WORDS.flowArcs(Number(flow.arc_count || 0))));
  if (lns.used) chips.push(repairChip(REPAIR_WORDS.relaxed(Number(lns.relaxed_student_count || 0))));
  if (profile.strategy) chips.push(repairChip(REPAIR_WORDS.patterns(Number(profile.pattern_count || 0))));
  if (warm.used) chips.push(repairChip(REPAIR_WORDS.hints(Number(warm.hint_count || 0))));
  if (budget.total_seconds) chips.push(repairChip(REPAIR_WORDS.budget(Number(budget.total_seconds || 0)), 'muted'));
  return safeHtml`<div class="tws-repair-reasons">${chips}</div>`;
}

function repairSolverStrategyCountsHtml(summary) {
  const counts = summary?.student_solver?.solver_strategy_counts || {};
  const entries = Object.entries(counts).filter(([, value]) => Number(value || 0) > 0);
  if (!entries.length) return '';
  const rows = entries.slice(0, 4).map(([strategy, value]) => (
    repairChip(REPAIR_WORDS.counted(repairSolverStrategyLabel(strategy), Number(value)))
  ));
  return safeHtml`<div class="tws-repair-reasons">${rows}</div>`;
}

function repairStatusBadge(candidate, approvalStatus) {
  const exact = candidate?.metrics?.exact_repair || {};
  if (approvalStatus === 'applied') return safeHtml`<span class="badge good">${REPAIR_WORDS.applied}</span>`;
  if (approvalStatus === 'approved') return safeHtml`<span class="badge good">${REPAIR_WORDS.approved}</span>`;
  if (approvalStatus === 'rolled_back') return safeHtml`<span class="badge">${REPAIR_WORDS.rolledBack}</span>`;
  if (candidate?.status === 'feasible' && ['optimal', 'feasible'].includes(candidate?.solver_status)) {
    if (Number(exact.existing_lost || 0) === 0) return safeHtml`<span class="badge good">${repairSaid(candidate.solver_status)}</span>`;
    return safeHtml`<span class="badge bad">${REPAIR_WORDS.lossBlocked}</span>`;
  }
  if (candidate?.solver_status === 'budget_exhausted') return safeHtml`<span class="badge warn">${REPAIR_WORDS.notTested}</span>`;
  if (candidate?.status === 'rejected_before_solver') return safeHtml`<span class="badge bad">${REPAIR_WORDS.rejected}</span>`;
  return safeHtml`<span class="badge warn">${repairHtml(repairSaid(candidate?.solver_status || candidate?.status || 'Not solved'))}</span>`;
}

function repairDecisionLabel(code) {
  if (IS_AR) return repairSaid(code || 'UNKNOWN');
  const labels = {
    REPAIR_SIMULATION_ONLY: 'Simulation only',
    REPAIR_CANDIDATE_NOT_FEASIBLE: 'Not feasible',
    REPAIR_CANDIDATE_NOT_SOLVED: 'Not solved',
    REPAIR_CANDIDATE_NOT_TESTED: 'Not tested (time ran out)',
    REPAIR_MOVES_ANOTHER_SECTION: 'Moves another section too',
    REPAIR_PARTNER_NOT_FULLY_CHECKED: 'Other section not fully checked',
    REPAIR_EXISTING_LOSS_BLOCKED: 'Existing loss',
    REPAIR_NO_STUDENT_CHANGES: 'No audit rows',
    REPAIR_ALREADY_APPLIED: 'Already applied',
    REPAIR_ALREADY_ROLLED_BACK: 'Already rolled back',
    REPAIR_UNRESOLVED_REMAIN: 'Unresolved remain',
    REPAIR_MOVES_EXISTING_STUDENTS: 'Moves students',
    REPAIR_MULTI_COURSE_CASCADE: 'Cascade',
    REPAIR_RUN_STALE: 'Run stale',
    REPAIR_RUN_NOT_COMPLETED: 'Run incomplete',
    REPAIR_RUN_FINGERPRINT_MISSING: 'Fingerprint missing',
    REPAIR_RUN_FINGERPRINT_ERROR: 'Fingerprint error',
  };
  return labels[String(code || '')] || String(code || 'Unknown').replace(/_/g, ' ').toLowerCase();
}

function repairDecisionGateHtml(candidate) {
  const decision = candidate?.decision || {};
  const blocked = Array.isArray(decision.blocked_reasons) ? decision.blocked_reasons : [];
  const cautions = Array.isArray(decision.cautions) ? decision.cautions : [];
  const chips = [];
  if (decision.risk_level) {
    const tone = decision.risk_level === 'safe' ? 'good' : decision.risk_level === 'blocked' ? 'muted' : '';
    chips.push(repairChip(REPAIR_WORDS.decision(repairSaid(decision.risk_level)), tone));
  }
  blocked.slice(0, 3).forEach(row => chips.push(repairChip(repairDecisionLabel(row.code), 'muted')));
  cautions.slice(0, 3).forEach(row => chips.push(repairChip(repairDecisionLabel(row.code))));
  return chips.length ? safeHtml`<div class="tws-repair-reasons">${chips}</div>` : '';
}

function repairPreflightGateHtml(candidate) {
  const preflight = candidate?.preflight || {};
  if (!preflight.status) return '';
  const blocked = Array.isArray(preflight.blocking_reasons) ? preflight.blocking_reasons : [];
  const tone = preflight.status === 'fresh' ? 'good' : preflight.status === 'stale' ? 'muted' : '';
  const chips = [repairChip(REPAIR_WORDS.preflightIs(repairSaid(preflight.status)), tone)];
  if (preflight.approve_ready) chips.push(repairChip(REPAIR_WORDS.approvalReady, 'good'));
  if (preflight.apply_ready) chips.push(repairChip(REPAIR_WORDS.applyReady, 'good'));
  blocked.slice(0, 3).forEach(row => chips.push(repairChip(repairDecisionLabel(row.code), 'muted')));
  return safeHtml`<div class="tws-repair-reasons">${chips}</div>`;
}

/* The checks behind an approve, an apply, a rollback or an analysis that still
   holds, and what stands in the way. */
function repairChecksHtml(checks) {
  return safeHtml`${(checks || []).map(row => safeHtml`<div class="tws-repair-change-row">
    <span>${repairHtml(repairState(row.name))} - ${repairHtml(repairSaid(row.status || ''))}</span>
    <em>${repairHtml(repairSaid(row.message || ''))}</em>
  </div>`)}`;
}
function repairBlockersHtml(reasons) {
  return safeHtml`${(reasons || []).map(row => safeHtml`<div class="tws-repair-explain-row">
    <b>${repairHtml(repairDecisionLabel(row.code))}</b><span>${repairHtml(repairSaid(row.message || ''))}</span>
  </div>`)}`;
}

function repairPreflightDetailHtml(candidate) {
  const preflight = candidate?.preflight || {};
  if (!preflight.status) return '';
  const checks = Array.isArray(preflight.checks) ? preflight.checks : [];
  const skipped = !checks.length && preflight.skipped_reason;
  return safeHtml`<div class="tws-repair-explain">
    <div class="tws-repair-section-title">${REPAIR_WORDS.preflightTitle}</div>
    <div class="tws-repair-reasons">
      ${repairChip(repairSaid(preflight.status), preflight.current_state_valid ? 'good' : 'muted')}
      ${repairChip(preflight.approve_ready ? REPAIR_WORDS.approvalReady : REPAIR_WORDS.approvalBlocked)}
      ${repairChip(preflight.apply_ready ? REPAIR_WORDS.applyReady : REPAIR_WORDS.applyBlocked)}
    </div>
    ${skipped ? safeHtml`<div class="tws-repair-explain-row"><b>${REPAIR_WORDS.skipped}</b><span>${repairHtml(repairState(preflight.skipped_reason))}</span></div>` : repairChecksHtml(checks)}
    ${repairBlockersHtml(preflight.blocking_reasons)}
  </div>`;
}

function repairRollbackReadinessHtml(run) {
  const readiness = run?.rollback_preflight || {};
  if (!readiness.status || readiness.status === 'not_applicable') return '';
  const chips = [repairChip(REPAIR_WORDS.rollbackIs(repairSaid(readiness.status)), readiness.rollback_ready ? 'good' : 'muted')];
  if (readiness.candidate_id) chips.push(repairChip(repairCode(readiness.candidate_id)));
  (readiness.blocking_reasons || []).slice(0, 3).forEach(row => {
    chips.push(repairChip(repairDecisionLabel(row.code), 'muted'));
  });
  return safeHtml`<div class="tws-repair-reasons">${chips}</div>`;
}

function repairRollbackReadinessDetailHtml(run) {
  const readiness = run?.rollback_preflight || {};
  if (!readiness.status || readiness.status === 'not_applicable') return '';
  return safeHtml`<div class="tws-repair-explain">
    <div class="tws-repair-section-title">${REPAIR_WORDS.rollbackTitle}</div>
    <div class="tws-repair-reasons">
      ${repairChip(repairSaid(readiness.status), readiness.rollback_ready ? 'good' : 'muted')}
      ${readiness.candidate_id ? repairChip(repairCode(readiness.candidate_id)) : ''}
    </div>
    ${repairChecksHtml(readiness.checks)}
    ${repairBlockersHtml(readiness.blocking_reasons)}
  </div>`;
}

function repairRunFreshnessHtml(run) {
  const freshness = run?.run_freshness || {};
  if (!freshness.status) return '';
  const status = String(freshness.status || '');
  const tone = freshness.recommendation_current ? 'good' : status === 'stale' || status === 'blocked' ? 'muted' : '';
  const chips = [repairChip(REPAIR_WORDS.runIs(repairState(status)), tone)];
  if (freshness.requires_rerun) chips.push(repairChip(REPAIR_WORDS.rerun, 'muted'));
  if (freshness.fingerprint_matches_analysis) chips.push(repairChip(REPAIR_WORDS.snapshotMatch, 'good'));
  if (freshness.approval_state && freshness.approval_state !== 'none') {
    chips.push(repairChip(IS_AR ? repairSaid(`repair_approval_${freshness.approval_state}`) : repairState(freshness.approval_state)));
  }
  (freshness.blocking_reasons || []).slice(0, 2).forEach(row => {
    chips.push(repairChip(repairDecisionLabel(row.code), 'muted'));
  });
  return safeHtml`<div class="tws-repair-reasons">${chips}</div>`;
}

function repairRunFreshnessDetailHtml(run) {
  const freshness = run?.run_freshness || {};
  if (!freshness.status) return '';
  return safeHtml`<div class="tws-repair-explain">
    <div class="tws-repair-section-title">${REPAIR_WORDS.freshnessTitle}</div>
    <div class="tws-repair-reasons">
      ${repairChip(repairState(freshness.status), freshness.recommendation_current ? 'good' : 'muted')}
      ${freshness.requires_rerun ? repairChip(REPAIR_WORDS.rerun, 'muted') : ''}
      ${freshness.fingerprint_matches_analysis ? repairChip(REPAIR_WORDS.fingerprintMatch, 'good') : repairChip(REPAIR_WORDS.fingerprintChanged, 'muted')}
    </div>
    ${freshness.message ? safeHtml`<div class="tws-repair-explain-row"><b>${REPAIR_WORDS.status}</b><span>${repairHtml(repairSaid(freshness.message))}</span></div>` : ''}
    ${repairChecksHtml(freshness.checks)}
    ${repairBlockersHtml(freshness.blocking_reasons)}
  </div>`;
}

function repairAuditTimelineHtml(run, opts = {}) {
  const timeline = Array.isArray(run?.audit_timeline) ? run.audit_timeline : [];
  if (!timeline.length) return '';
  const limit = opts.limit || 8;
  const rows = timeline.slice(-limit).reverse().map(row => safeHtml`<div class="tws-repair-change-row">
    <span>${repairHtml(repairState(row.event))}${row.candidate_id ? safeHtml` - ${repairHtml(repairCode(row.candidate_id))}` : ''}</span>
    <em>${repairHtml(repairSaid(row.summary || row.actor || row.created_at || ''))}</em>
  </div>`);
  return safeHtml`<div class="tws-repair-explain">
    <div class="tws-repair-section-title">${REPAIR_WORDS.timelineTitle}</div>
    ${rows}
    ${run?.audit_logs_truncated ? safeHtml`<div class="tws-repair-reasons">${repairChip(REPAIR_WORDS.timelineCut, 'muted')}</div>` : ''}
  </div>`;
}

function repairRankingChipsHtml(candidate) {
  const ranking = candidate?.metrics?.ranking || {};
  if (!ranking.strategy && !ranking.primary_reason) return '';
  const chips = [];
  if (ranking.score_rank) chips.push(repairChip(REPAIR_WORDS.rank(Number(ranking.score_rank)), 'good'));
  chips.push(repairChip(repairState(ranking.strategy || 'ranking')));
  if (ranking.primary_reason) chips.push(repairChip(repairSaid(ranking.primary_reason)));
  return safeHtml`<div class="tws-repair-reasons">${chips}</div>`;
}

function repairRankingDetailHtml(candidate) {
  const ranking = candidate?.metrics?.ranking || {};
  if (!ranking.strategy) return '';
  const rows = (ranking.criteria || []).map(row => safeHtml`<div class="tws-repair-change-row">
    <span>${repairHtml(repairState(row.name))}</span>
    <em>${repairHtml(REPAIR_WORDS.criterion(repairSaid(row.sense || ''), row.value ?? ''))}</em>
  </div>`);
  return safeHtml`<div class="tws-repair-explain">
    <div class="tws-repair-section-title">${REPAIR_WORDS.rankingTitle}</div>
    <div class="tws-repair-reasons">
      ${ranking.score_rank ? repairChip(REPAIR_WORDS.rank(Number(ranking.score_rank)), 'good') : ''}
      ${repairChip(repairState(ranking.strategy))}
    </div>
    ${ranking.primary_reason ? safeHtml`<div class="tws-repair-explain-row"><b>${REPAIR_WORDS.reason}</b><span>${repairHtml(repairSaid(ranking.primary_reason))}</span></div>` : ''}
    ${rows}
  </div>`;
}

function repairCandidateEvaluationSummaryHtml(summary) {
  const evaluation = summary?.candidate_evaluation || {};
  if (!evaluation.mode) return '';
  const budget = evaluation.budget || {};
  const budgetSkipped = Number(budget.budget_skipped_solver_count || 0);
  return safeHtml`<div class="tws-repair-reasons">
    ${repairChip(REPAIR_WORDS.candidates(Number(evaluation.selected_candidate_count || 0), Number(evaluation.prepared_candidate_count || 0)))}
    ${repairChip(REPAIR_WORDS.solved(Number(evaluation.solver_invoked_count || 0)))}
    ${repairChip(REPAIR_WORDS.ms(Number(evaluation.total_evaluation_runtime_ms || 0)))}
    ${budget.limit_seconds ? repairChip(REPAIR_WORDS.budget(Number(budget.limit_seconds)), 'muted') : ''}
    ${budgetSkipped ? repairChip(REPAIR_WORDS.untestedInTime(budgetSkipped), 'muted') : ''}
    ${repairChip(repairState(evaluation.mode), 'muted')}
  </div>${evaluation.best_candidate_reason ? safeHtml`<span>${repairHtml(repairSaid(evaluation.best_candidate_reason))}</span>` : ''}`;
}

function repairBlockedDemandHtml(summary, opts = {}) {
  const demand = summary?.blocked_demand || {};
  if (!demand.version) return '';
  const rows = Array.isArray(demand.rows) ? demand.rows : [];
  const limit = opts.limit || 0;
  const active = Number(demand.active_request_count || 0);
  const chips = [
    repairChip(REPAIR_WORDS.activeRequests(active), active ? 'good' : 'muted'),
    repairChip(repairCode(demand.target_course_key || '')),
  ];
  if (demand.explicit_request_count || demand.explicit_student_count) {
    chips.push(repairChip(REPAIR_WORDS.explicitRequests(Number(demand.explicit_request_count || demand.explicit_student_count || 0))));
  }
  if (demand.inferred_request_count) chips.push(repairChip(REPAIR_WORDS.scenarioRequests(Number(demand.inferred_request_count))));
  if (demand.already_registered_count) chips.push(repairChip(REPAIR_WORDS.alreadyRegistered(Number(demand.already_registered_count)), 'muted'));
  if (demand.ignored_request_count) chips.push(repairChip(REPAIR_WORDS.ignored(Number(demand.ignored_request_count)), 'muted'));
  const detailRows = rows.slice(0, limit).map(row => safeHtml`<div class="tws-repair-change-row">
    <span>${row.student_id} - ${repairHtml(repairCode(row.course_key))} - ${repairHtml(repairSaid(row.source || ''))}</span>
    <em>${row.already_registered_target ? REPAIR_WORDS.registered : repairHtml(repairSaid(row.reason || row.priority || ''))}</em>
  </div>`);
  return safeHtml`<div class="tws-repair-explain">
    <div class="tws-repair-section-title">${REPAIR_WORDS.demandTitle}</div>
    <div class="tws-repair-reasons">${chips}</div>
    ${detailRows}
  </div>`;
}

function repairReasonLabel(code) {
  if (IS_AR) return repairSaid(code || 'UNKNOWN');
  const labels = {
    NO_ELIGIBLE_TARGET_SECTION: 'No eligible target section',
    NO_TARGET_SECTION_OPTIONS: 'No target sections',
    NO_CAPACITY_AFTER_REPAIR: 'No capacity after repair',
    TIMETABLE_CLASH_WITH_PROTECTED_COURSES: 'Clashes with protected courses',
    CAPACITY_OR_TIMETABLE_BLOCKED: 'Capacity or clash blocked',
    CONSERVATIVE_SOLVER_NOT_SELECTED: 'Not selected by conservative solver',
    SECTION_GENDER_MISMATCH: 'Gender side mismatch',
    PROGRAM_MISMATCH: 'Programme mismatch',
    MISSING_PREREQUISITES: 'Missing prerequisites',
    PROTECTED_STUDENT: 'Protected student',
    PROTECTED_ASSIGNMENT: 'Protected assignment',
    LOCKED_SECTION: 'Locked section',
    NO_POLICY_CLEAN_ROOM: 'No clean room',
    TARGET_PLACEMENT_LOCKED: 'Target locked',
    TIME_OR_INSTRUCTOR_CONFLICT: 'Time or instructor conflict',
    COURSE_ALREADY_TAKEN_OR_STUDYING: 'Already taken or studying',
  };
  return labels[String(code || '')] || String(code || 'Unknown').replace(/_/g, ' ').toLowerCase();
}

function repairReasonCountsHtml(counts, opts = {}) {
  const entries = Object.entries(counts || {}).filter(([, value]) => Number(value || 0) > 0);
  if (!entries.length) return '';
  const limit = opts.limit || 4;
  const rows = entries.slice(0, limit).map(([code, value]) => (
    repairChip(Number(value || 0) > 1 ? REPAIR_WORDS.counted(repairReasonLabel(code), Number(value)) : repairReasonLabel(code))
  ));
  const extra = entries.length > limit ? repairChip(repairCode(`+${entries.length - limit}`), 'muted') : '';
  return safeHtml`<div class="tws-repair-reasons">${rows}${extra}</div>`;
}

function repairRejectionCounts(candidate) {
  const counts = {};
  (candidate?.rejection_reasons || []).forEach(reason => {
    const code = reason?.code || 'UNKNOWN';
    counts[code] = (counts[code] || 0) + 1;
  });
  return counts;
}

function repairCandidateReasonHtml(candidate) {
  const exact = candidate?.metrics?.exact_repair || {};
  const rejected = repairRejectionCounts(candidate);
  const unresolved = exact.unresolved_diagnostics?.reason_counts || {};
  const eligibility = exact.eligibility_policy?.rejection_counts || {};
  if (Object.keys(rejected).length) return repairReasonCountsHtml(rejected);
  if (Object.keys(unresolved).length) return repairReasonCountsHtml(unresolved);
  if (Object.keys(eligibility).length) return repairReasonCountsHtml(eligibility, { limit: 3 });
  return '';
}

function repairCascadeCardHtml(candidate) {
  const cascade = candidate?.metrics?.exact_repair?.cascade || {};
  if (!cascade.requires_multi_course_cascade) return '';
  const courses = cascade.touched_course_count || (cascade.touched_courses || []).length || 0;
  const students = cascade.multi_course_student_count || 0;
  return safeHtml`<div class="tws-repair-reasons">
    ${repairChip(REPAIR_WORDS.cascade, 'good')}
    ${repairChip(REPAIR_WORDS.courseCount(Number(courses)))}
    ${repairChip(REPAIR_WORDS.cascadeStudents(Number(students)))}
  </div>`;
}

function repairRejectedDetailHtml(candidate) {
  const reasons = candidate?.rejection_reasons || [];
  if (!reasons.length) return '';
  const rows = reasons.slice(0, 12).map(reason => safeHtml`<div class="tws-repair-explain-row">
    <b>${repairHtml(repairReasonLabel(reason.code))}</b>
    <span>${repairHtml(repairSaid(reason.message || reason.code || ''))}</span>
  </div>`);
  return safeHtml`<div class="tws-repair-explain"><div class="tws-repair-section-title">${REPAIR_WORDS.rejectedTitle}</div>${rows}</div>`;
}

function repairUnresolvedDetailHtml(exact) {
  const data = exact?.unresolved_diagnostics || {};
  const students = data.students || [];
  const counts = data.reason_counts || {};
  if (!students.length && !Object.keys(counts).length) return '';
  const studentRows = students.slice(0, 20).map(row => safeHtml`<div class="tws-repair-explain-row">
    <b>${row.student_id} - ${repairHtml(repairReasonLabel(row.code))}</b>
    <span>${repairHtml(repairSaid(row.message || ''))}</span>
  </div>`);
  return safeHtml`<div class="tws-repair-explain">
    <div class="tws-repair-section-title">${REPAIR_WORDS.unresolvedTitle}</div>
    ${repairReasonCountsHtml(counts, { limit: 6 })}
    ${studentRows}
  </div>`;
}

function repairEligibilityDetailHtml(exact) {
  const policy = exact?.eligibility_policy || {};
  const samples = policy.samples || [];
  const counts = policy.rejection_counts || {};
  const priorityCounts = policy.priority_group_counts || {};
  const mobilityCounts = policy.mobility_policy_counts || {};
  if (!samples.length && !Object.keys(counts).length && !Object.keys(priorityCounts).length) return '';
  const groups = [...Object.entries(priorityCounts), ...Object.entries(mobilityCounts)]
    .filter(([, value]) => Number(value || 0) > 0)
    .map(([label, value]) => repairChip(REPAIR_WORDS.counted(repairState(label), Number(value))));
  const rows = samples.slice(0, 8).map(sample => {
    const reasonCounts = {};
    (sample.reasons || []).forEach(reason => {
      const code = reason?.code || 'UNKNOWN';
      reasonCounts[code] = (reasonCounts[code] || 0) + 1;
    });
    return safeHtml`<div class="tws-repair-explain-row">
      <b>${sample.student_id} - ${repairHtml(repairCode(sample.course_key || ''))} - ${repairHtml(repairCode(sample.section || ''))}</b>
      ${repairReasonCountsHtml(reasonCounts, { limit: 3 })}
    </div>`;
  });
  return safeHtml`<div class="tws-repair-explain">
    <div class="tws-repair-section-title">${REPAIR_WORDS.eligibilityTitle}</div>
    ${groups.length ? safeHtml`<div class="tws-repair-reasons">${groups}</div>` : ''}
    ${repairReasonCountsHtml(counts, { limit: 6 })}
    ${rows}
  </div>`;
}

function repairObjectiveTraceHtml(exact) {
  const trace = exact?.objective?.trace || [];
  if (!trace.length) return '';
  const rows = trace.map(stage => safeHtml`<div class="tws-repair-change-row">
    <span>${stage.stage} - ${repairHtml(repairSaid(stage.name || ''))} - ${repairHtml(repairSaid(stage.status || ''))}</span>
    <em>${repairHtml(REPAIR_WORDS.stage(stage.value ?? '-', Number(stage.runtime_ms || 0), Number(stage.branches || 0)))}</em>
  </div>`);
  return safeHtml`<div class="tws-repair-explain"><div class="tws-repair-section-title">${REPAIR_WORDS.stagesTitle}</div>${rows}</div>`;
}

function repairSolverStrategyDetailHtml(exact) {
  if (!exact?.solver_strategy) return '';
  return safeHtml`<div class="tws-repair-explain">
    <div class="tws-repair-section-title">${REPAIR_WORDS.strategyTitle}</div>
    <div class="tws-repair-reasons">
      ${repairChip(repairSolverStrategyLabel(exact.solver_strategy), 'good')}
      ${repairChip(REPAIR_WORDS.activeVars(Number(exact.variables || 0)))}
      ${repairChip(REPAIR_WORDS.studentVars(Number(exact.student_level_variables || 0)))}
      ${repairChip(REPAIR_WORDS.ms(Number(exact.runtime_ms || 0)))}
    </div>
  </div>`;
}

function repairSolverBudgetDetailHtml(exact) {
  const budget = exact?.solver_budget || {};
  if (!budget.enabled) return '';
  return safeHtml`<div class="tws-repair-explain">
    <div class="tws-repair-section-title">${REPAIR_WORDS.budgetTitle}</div>
    <div class="tws-repair-reasons">
      ${repairChip(REPAIR_WORDS.candidateBudget(Number(budget.total_seconds || 0)))}
      ${repairChip(REPAIR_WORDS.stageBudget(Number(budget.stage_seconds || 0)))}
      ${repairChip(REPAIR_WORDS.runtime(Number(budget.runtime_ms || 0)))}
      ${budget.proof_complete ? repairChip(REPAIR_WORDS.proved, 'good') : repairChip(REPAIR_WORDS.bounded, 'muted')}
    </div>
  </div>`;
}

function repairWarmStartDetailHtml(exact) {
  const warm = exact?.warm_start || {};
  if (!warm.enabled) return '';
  return safeHtml`<div class="tws-repair-explain">
    <div class="tws-repair-section-title">${REPAIR_WORDS.warmTitle}</div>
    <div class="tws-repair-reasons">
      ${warm.used ? repairChip(REPAIR_WORDS.used, 'good') : repairChip(REPAIR_WORDS.notUsed, 'muted')}
      ${repairChip(repairState(warm.strategy || warm.reason || 'solver hint'))}
      ${repairChip(REPAIR_WORDS.hints(Number(warm.hint_count || 0)))}
      ${warm.profile_current_pattern_count ? repairChip(REPAIR_WORDS.stableProfiles(Number(warm.profile_current_pattern_count))) : ''}
      ${warm.current_assignment_hint_count ? repairChip(REPAIR_WORDS.currentAssignments(Number(warm.current_assignment_hint_count))) : ''}
    </div>
  </div>`;
}

function repairMinCostFlowDetailHtml(exact) {
  const flow = exact?.min_cost_flow || {};
  if (!flow.enabled && !flow.used) return '';
  return safeHtml`<div class="tws-repair-explain">
    <div class="tws-repair-section-title">${REPAIR_WORDS.flowTitle}</div>
    <div class="tws-repair-reasons">
      ${flow.used ? repairChip(REPAIR_WORDS.used, 'good') : repairChip(REPAIR_WORDS.notUsed, 'muted')}
      ${repairChip(repairSaid(flow.reason || flow.strategy || 'simple one-course cases only'))}
      ${repairChip(REPAIR_WORDS.studentCount(Number(flow.student_count || 0)))}
      ${repairChip(REPAIR_WORDS.sectionCount(Number(flow.section_count || 0)))}
      ${repairChip(REPAIR_WORDS.arcs(Number(flow.arc_count || 0)))}
    </div>
  </div>`;
}

function repairLargeNeighbourhoodDetailHtml(exact) {
  const lns = exact?.large_neighbourhood || {};
  if (!lns.enabled && !lns.used) return '';
  const attempts = Array.isArray(lns.attempts) ? lns.attempts : [];
  const rows = attempts.slice(0, 8).map(row => {
    const name = row.name ? repairSaid(row.name) : REPAIR_WORDS.neighbourhood;
    const detail = repairSaid(row.failure_reason || row.reason || '');
    const recovered = Number(row.blocked_recovered || 0);
    const found = [
      REPAIR_WORDS.relaxed(Number(row.relaxed_student_count || 0)),
      row.variables == null ? '' : REPAIR_WORDS.vars(Number(row.variables)),
      recovered ? REPAIR_WORDS.recoveredCount(recovered) : '',
    ].filter(Boolean).join(' - ');
    return safeHtml`<div class="tws-repair-change-row" title="${detail}">
    <span>${repairHtml([name, repairSaid(row.status || 'not_solved'), detail].filter(Boolean).join(' - '))}</span>
    <em>${found}</em>
  </div>`;
  });
  return safeHtml`<div class="tws-repair-explain">
    <div class="tws-repair-section-title">${repairHtml(REPAIR_WORDS.lnsTitle)}</div>
    <div class="tws-repair-reasons">
      ${lns.used ? repairChip(REPAIR_WORDS.used, 'good') : repairChip(REPAIR_WORDS.notUsed, 'muted')}
      ${repairChip(repairSaid(lns.reason || lns.neighbourhood || 'not needed'))}
      ${repairChip(REPAIR_WORDS.relaxed(Number(lns.relaxed_student_count || 0)))}
      ${repairChip(REPAIR_WORDS.fixed(Number(lns.fixed_student_count || 0)))}
      ${repairChip(REPAIR_WORDS.attempts(Number(lns.neighbourhood_count || attempts.length || 0)))}
    </div>
    ${rows}
  </div>`;
}

function repairCascadeDetailHtml(exact) {
  const cascade = exact?.cascade || {};
  if (!cascade.required_change_count && !cascade.requires_multi_course_cascade) return '';
  const courses = (cascade.touched_courses || []).map(repairCode).join(IS_AR ? '، ' : ', ') || '-';
  const rows = (cascade.required_change_samples || []).slice(0, 20).map(row => safeHtml`<div class="tws-repair-change-row">
    <span>${row.student_id} - ${repairHtml(repairCode(row.course_key))} - ${repairHtml(repairState(row.change_type))}</span>
    <em>${REPAIR_WORDS.fromTo(row.before_section_id, row.after_section_id, '->', '-')}</em>
  </div>`);
  return safeHtml`<div class="tws-repair-explain">
    <div class="tws-repair-section-title">${REPAIR_WORDS.cascadeTitle}</div>
    <div class="tws-repair-reasons">
      ${cascade.requires_multi_course_cascade ? repairChip(REPAIR_WORDS.multiCourse, 'good') : repairChip(REPAIR_WORDS.direct)}
      ${repairChip(REPAIR_WORDS.touchedCourses(Number(cascade.touched_course_count || 0)))}
      ${repairChip(REPAIR_WORDS.requiredChanges(Number(cascade.required_change_count || 0)))}
    </div>
    <div class="tws-repair-explain-row"><b>${REPAIR_WORDS.courses}</b><span>${repairHtml(courses)}</span></div>
    ${rows}
  </div>`;
}

function repairCompressionDetailHtml(exact) {
  const data = exact?.profile_compression || {};
  if (!data.enabled) return '';
  const profiles = data.sample_profiles || [];
  const rows = profiles.slice(0, 8).map(row => safeHtml`<div class="tws-repair-change-row">
    <span>${repairHtml(repairCode(row.profile_id))} - ${REPAIR_WORDS.profileStudents(Number(row.student_count || 0))}</span>
    <em>${REPAIR_WORDS.vars(Number(row.option_variable_count || 0))}</em>
  </div>`);
  return safeHtml`<div class="tws-repair-explain">
    <div class="tws-repair-section-title">${REPAIR_WORDS.compressionTitle}</div>
    <div class="tws-repair-reasons">
      ${repairChip(REPAIR_WORDS.studentCount(Number(data.student_count || 0)))}
      ${repairChip(REPAIR_WORDS.profileCount(Number(data.profile_count || 0)))}
      ${repairChip(REPAIR_WORDS.fewerVars(Number(data.estimated_variable_reduction || 0)))}
      ${data.solver_used ? repairChip(REPAIR_WORDS.profileSolver, 'good') : ''}
    </div>
    ${rows}
  </div>`;
}

function repairConflictPolicyDetailHtml(exact) {
  const policy = exact?.conflict_policy || {};
  if (!policy.strategy) return '';
  return safeHtml`<div class="tws-repair-explain">
    <div class="tws-repair-section-title">${REPAIR_WORDS.conflictTitle}</div>
    <div class="tws-repair-reasons">
      ${repairChip(REPAIR_WORDS.conflictEdges(Number(policy.logical_conflict_edges || 0)))}
      ${repairChip(REPAIR_WORDS.grouped(Number(policy.at_most_one_constraints || 0)))}
      ${repairChip(REPAIR_WORDS.pairwise(Number(policy.pairwise_constraints || 0)))}
      ${policy.too_large ? repairChip(REPAIR_WORDS.limitReached, 'muted') : ''}
    </div>
  </div>`;
}

// A candidate that moves two or more meetings (a day pattern, 2026-12-20) names
// every meeting's new time: the selected meeting's alone no longer says where
// the others go (MON+TUE and MON+WED share it). One that also moves another
// section (2026-12-21) names each section's new times under its label.
function repairCandidateWhen(candidate) {
  const moves = candidate?.metrics?.move_scope?.moves || [];
  if (moves.length < 2) return SPLIT_MOVE_WORDS.when(candidate.day, candidate.start_time, candidate.end_time);
  const times = list => [...new Set([...list]
    .sort((a, b) => DAYS.indexOf(a.day) - DAYS.indexOf(b.day) || String(a.start).localeCompare(String(b.start)))
    .map(move => SPLIT_MOVE_WORDS.when(move.day, move.start, move.end)))].join(' · ');
  const sections = [...new Set(moves.map(move => String(move.term_section_id ?? '')))];
  if (sections.length < 2) return times(moves);
  return sections.map(id => {
    const own = moves.filter(move => String(move.term_section_id ?? '') === id);
    const label = own.find(move => move.section_label)?.section_label;
    return label ? `${repairCode(label)}: ${times(own)}` : times(own);
  }).join(' | ');
}

/* A two-section candidate moves another course's section too: approve and apply
   say so first, naming both sections' new times. '' for one section. */
function repairPairNote(candidate) {
  const moves = candidate?.metrics?.move_scope?.moves || [];
  if (new Set(moves.map(move => String(move.term_section_id ?? ''))).size < 2) return '';
  return `${REPAIR_WORDS.bothMove} ${repairCandidateWhen(candidate)}`;
}

function repairCandidateCardHtml(candidate, run, isBest) {
  const exact = candidate.metrics?.exact_repair || {};
  const approvalStatus = approvalStatusForCandidate(run, candidate.candidate_id);
  const decision = candidate.decision || {};
  const preflight = candidate.preflight || {};
  const simulationOnly = String(run?.run?.mode || '').toLowerCase() === 'simulation';
  const fallbackCanApprove = candidate.status === 'feasible'
    && ['optimal', 'feasible'].includes(candidate.solver_status)
    && Number(exact.existing_lost || 0) === 0
    && !simulationOnly
    && !['approved', 'applied'].includes(approvalStatus);
  const canApprove = (typeof decision.approve_allowed === 'boolean' ? decision.approve_allowed : fallbackCanApprove)
    && preflight.approve_ready !== false;
  const canApply = (typeof decision.apply_allowed === 'boolean' ? decision.apply_allowed : approvalStatus === 'approved' && !simulationOnly)
    && preflight.apply_ready !== false;
  const rejected = candidate.status !== 'feasible';
  const changes = (run.student_changes || [])
    .filter(ch => String(ch.candidate_id) === String(candidate.candidate_id))
    .filter(ch => !['unchanged', 'unresolved'].includes(ch.change_type))
    .slice(0, 4);
  const changeRows = changes.length
    ? safeHtml`<div class="tws-repair-changes">${changes.map(ch => safeHtml`<div class="tws-repair-change-row">
        <span>${ch.student_id} · ${repairHtml(repairCode(ch.course_key))} · ${repairHtml(repairState(ch.change_type))}</span>
        <em>${REPAIR_WORDS.fromTo(ch.before_section_id, ch.after_section_id)}</em>
      </div>`)}</div>`
    : '';
  return safeHtml`<div class="tws-repair-candidate ${isBest ? 'best' : ''} ${rejected ? 'rejected' : ''}">
    <div class="hd">
      <div class="when"><b>${repairHtml(repairCode(candidate.candidate_id))}</b><span>${repairHtml(repairCandidateWhen(candidate))}</span></div>
      ${repairStatusBadge(candidate, approvalStatus)}
    </div>
    <div class="tws-repair-metrics">
      ${repairMetricHtml(REPAIR_WORDS.recovered, exact.blocked_recovered ?? '—')}
      ${repairMetricHtml(REPAIR_WORDS.lost, exact.existing_lost ?? '—')}
      ${repairMetricHtml(REPAIR_WORDS.moved, exact.students_moved ?? '—')}
      ${repairMetricHtml(REPAIR_WORDS.unresolved, exact.unresolved_blocked ?? '—')}
    </div>
    <span>${candidate.room ? repairHtml(REPAIR_WORDS.inRoom(candidate.room)) : ''}${REPAIR_WORDS.changeRows(candidate.student_change_count || 0)}</span>
    ${repairSolverStrategyChipsHtml(exact)}
    ${repairCascadeCardHtml(candidate)}
    ${repairDecisionGateHtml(candidate)}
    ${repairPreflightGateHtml(candidate)}
    ${repairRankingChipsHtml(candidate)}
    ${simulationOnly ? safeHtml`<div class="tws-repair-reasons">${repairChip(REPAIR_WORDS.simulationOnly, 'muted')}</div>` : ''}
    ${repairCandidateReasonHtml(candidate)}
    ${changeRows}
    <div class="acts">
      <button class="tws-mini-action" data-repair-detail="${candidate.candidate_id}" type="button">${REPAIR_WORDS.details}</button>
      <button class="tws-mini-action" data-repair-report="${candidate.candidate_id}" type="button">${REPAIR_WORDS.report}</button>
      <button class="tws-mini-action" data-repair-approve="${candidate.candidate_id}" type="button" ${canApprove ? '' : 'disabled'}>${REPAIR_WORDS.approve}</button>
      <button class="tws-mini-action" data-repair-apply="${candidate.candidate_id}" type="button" ${canApply ? '' : 'disabled'}>${REPAIR_WORDS.apply}</button>
    </div>
  </div>`;
}

function repairRunSummaryHtml(run) {
  if (!run) return '';
  const summary = run.summary || {};
  const solver = summary.student_solver || {};
  const best = bestRepairCandidate(run);
  const exact = best?.metrics?.exact_repair || solver.best_candidate_metrics || {};
  const applied = summary.application?.status === 'applied';
  const rolledBack = summary.rollback?.status === 'rolled_back';
  const rollbackReady = run?.rollback_preflight?.rollback_ready !== false;
  const mode = run?.run?.mode || RP.repair.mode || 'conservative';
  const cacheHit = !!run?.cache?.hit;
  const notTested = Number(summary.candidate_evaluation?.budget?.budget_skipped_solver_count || 0);
  const outcome = applied ? REPAIR_WORDS.appliedOne(summary.application.candidate_id || '')
    : rolledBack ? REPAIR_WORDS.rolledBackOne(summary.rollback.candidate_id || '')
      : REPAIR_WORDS.best(summary.best_candidate_id || '—');
  return safeHtml`<div class="tws-repair-summary">
    <div class="tws-repair-metrics">
      ${repairMetricHtml(REPAIR_WORDS.feasible, summary.feasible_candidate_count ?? 0)}
      ${notTested ? repairMetricHtml(REPAIR_WORDS.untested, notTested) : ''}
      ${repairMetricHtml(REPAIR_WORDS.recovered, exact.blocked_recovered ?? 0)}
      ${repairMetricHtml(REPAIR_WORDS.moved, exact.students_moved ?? 0)}
      ${repairMetricHtml(REPAIR_WORDS.mode, repairModeLabel(mode))}
    </div>
    <span>${repairHtml(outcome)}</span>
    ${repairSolverStrategyCountsHtml(summary)}
    ${repairRunFreshnessHtml(run)}
    ${repairBlockedDemandHtml(summary)}
    ${repairCandidateEvaluationSummaryHtml(summary)}
    ${repairRollbackReadinessHtml(run)}
    ${cacheHit ? safeHtml`<div class="tws-repair-reasons">${repairChip(REPAIR_WORDS.cached, 'good')}</div>` : ''}
    ${repairAuditTimelineHtml(run, { limit: 5 })}
    <div style="margin-top:8px"><button class="tws-mini-action" id="twsRepairReport" type="button">${REPAIR_WORDS.runReport}</button></div>
    ${applied ? safeHtml`<div style="margin-top:8px"><button class="tws-mini-action danger" id="twsRepairRollback" type="button" ${rollbackReady ? '' : 'disabled'}>${REPAIR_WORDS.rollbackApplied}</button></div>` : ''}
  </div>`;
}

function repairCandidateDetailModal(candidate, run) {
  const exact = candidate.metrics?.exact_repair || {};
  const changes = (run.student_changes || []).filter(ch => String(ch.candidate_id) === String(candidate.candidate_id));
  const rows = changes.slice(0, 80).map(ch => safeHtml`<div class="tws-repair-change-row">
    <span>${ch.student_id} · ${repairHtml(repairCode(ch.course_key))} · ${repairHtml(repairState(ch.change_type))}</span>
    <em>${REPAIR_WORDS.fromTo(ch.before_section_id, ch.after_section_id)}</em>
  </div>`);
  openModal({
    title: REPAIR_WORDS.repairOne(candidate.candidate_id),
    sub: `${repairCandidateWhen(candidate)}${candidate.room ? ` · ${repairCode(candidate.room)}` : ''}`,
    width: 'wide',
    body: String(safeHtml`<div class="tws-repair-panel">
      <div class="tws-repair-metrics">
        ${repairMetricHtml(REPAIR_WORDS.recovered, exact.blocked_recovered ?? 0)}
        ${repairMetricHtml(REPAIR_WORDS.lost, exact.existing_lost ?? 0)}
        ${repairMetricHtml(REPAIR_WORDS.moved, exact.students_moved ?? 0)}
        ${repairMetricHtml(REPAIR_WORDS.mode, repairModeLabel(run?.run?.mode || exact.mode || RP.repair.mode))}
      </div>
      ${repairSolverStrategyDetailHtml(exact)}
      ${repairSolverBudgetDetailHtml(exact)}
      ${repairWarmStartDetailHtml(exact)}
      ${repairMinCostFlowDetailHtml(exact)}
      ${repairLargeNeighbourhoodDetailHtml(exact)}
      ${repairRunFreshnessDetailHtml(run)}
      ${repairBlockedDemandHtml(run?.summary || {}, { limit: 12 })}
      ${repairPreflightDetailHtml(candidate)}
      ${repairRankingDetailHtml(candidate)}
      ${repairAuditTimelineHtml(run, { limit: 10 })}
      ${repairRejectedDetailHtml(candidate)}
      ${repairUnresolvedDetailHtml(exact)}
      ${repairCascadeDetailHtml(exact)}
      ${repairCompressionDetailHtml(exact)}
      ${repairConflictPolicyDetailHtml(exact)}
      ${repairEligibilityDetailHtml(exact)}
      ${repairObjectiveTraceHtml(exact)}
      <div class="tws-repair-changes">${rows.length ? rows : safeHtml`<span>${REPAIR_WORDS.noChanges}</span>`}</div>
    </div>`),
    buttons: [{ label: REPAIR_WORDS.close }],
  });
}

function repairCandidateById(candidateId) {
  const candidates = RP.repair.run?.candidates || [];
  return candidates.find(c => String(c.candidate_id) === String(candidateId)) || null;
}

function repairActionMetricsHtml(candidate) {
  const exact = candidate?.metrics?.exact_repair || {};
  return safeHtml`<div class="tws-repair-metrics">
    ${repairMetricHtml(REPAIR_WORDS.recovered, exact.blocked_recovered ?? 0)}
    ${repairMetricHtml(REPAIR_WORDS.lost, exact.existing_lost ?? 0)}
    ${repairMetricHtml(REPAIR_WORDS.moved, exact.students_moved ?? 0)}
    ${repairMetricHtml(REPAIR_WORDS.unresolved, exact.unresolved_blocked ?? 0)}
  </div>`;
}

/* One line of a question: what it is about, and what will happen. */
const repairExplainRow = (title, text) => safeHtml`<div class="tws-repair-explain-row"><b>${title}</b><span>${repairHtml(text)}</span></div>`;

function confirmRepairAction(opts) {
  return new Promise(resolve => {
    let settled = false;
    const done = value => {
      if (settled) return;
      settled = true;
      resolve(value);
    };
    openModal({
      title: opts.title || REPAIR_WORDS.confirmTitle,
      sub: opts.sub || '',
      width: opts.width || '',
      body: opts.body || '',
      onClose: () => done(null),
      buttons: [
        { label: opts.cancelLabel || REPAIR_WORDS.cancel, onClick: () => done(null) },
        {
          label: opts.confirmLabel || REPAIR_WORDS.confirm,
          variant: 'primary',
          onClick: modal => {
            if (opts.collect) done(opts.collect(modal));
            else done(true);
          },
        },
      ],
    });
  });
}

async function runRepairAnalysisFromPanel() {
  if (!S.selectedPlacementId || heldBack()) return;
  const placementId = S.selectedPlacementId;
  const text = $('twsRepairBlockedIds')?.value || '';
  RP.repair.blockedIdsText = text;
  RP.repair.busy = true;
  renderRpanel();
  const data = await api('/ops/tw/repair/analyse/', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      placement_id: placementId,
      blocked_student_ids: parseRepairBlockedIds(text),
      blocked_requests: buildRepairBlockedRequests(text, findPlacement(placementId)?.placement || {}),
      mode: RP.repair.mode || 'conservative',
      move_scope: RP.repair.moveScope || 'single_session',
      active_plan_filter: activePlanFilter(),
      limits: { max_candidates: 80, max_solver_seconds: 5, max_total_solver_seconds: 45 },
    }),
    _preview: 'repair-panel', _quiet: true,
  });
  RP.repair.busy = false;
  if (!data) {
    notify.error(IS_AR ? 'فشل تحليل الإصلاح' : 'Repair analysis failed');
    renderRpanel();
    return;
  }
  RP.repair.placementId = placementId;
  RP.repair.run = data;
  notify.success(IS_AR ? 'تم تحليل الإصلاح' : 'Repair analysis ready');
  renderRpanel();
}

/* The note an approval keeps when nobody typed one: stored in English, and said
   in Arabic by the timeline. */
const REPAIR_APPROVAL_NOTE = 'Approved from split workspace repair panel';

async function approveRepairCandidateFromPanel(candidateId) {
  const runId = RP.repair.run?.run?.id;
  if (!runId || !candidateId) return;
  const candidate = repairCandidateById(candidateId);
  if (!candidate) return;
  const notes = await confirmRepairAction({
    title: REPAIR_WORDS.approveOne(candidateId),
    sub: REPAIR_WORDS.approveSub,
    body: String(safeHtml`<div class="tws-repair-panel">
      ${repairActionMetricsHtml(candidate)}
      ${repairDecisionGateHtml(candidate)}
      ${repairPreflightGateHtml(candidate)}
      <div class="tws-repair-explain">
        <div class="tws-repair-section-title">${REPAIR_WORDS.approveGate}</div>
        ${repairExplainRow(REPAIR_WORDS.preflight, REPAIR_WORDS.approvePreflight)}
        ${repairExplainRow(REPAIR_WORDS.apply, REPAIR_WORDS.approveNoWrite)}
        ${repairPairNote(candidate) ? repairExplainRow(REPAIR_WORDS.twoSections, repairPairNote(candidate)) : ''}
      </div>
      <div class="tws-repair-form">
        <textarea id="twsRepairApprovalNotes" placeholder="${REPAIR_WORDS.approvalNotes}">${IS_AR ? '' : REPAIR_APPROVAL_NOTE}</textarea>
      </div>
    </div>`),
    confirmLabel: REPAIR_WORDS.approve,
    collect: modal => modal.querySelector('#twsRepairApprovalNotes')?.value || REPAIR_APPROVAL_NOTE,
  });
  if (notes == null) return;
  const data = await api(`/ops/tw/repair/runs/${runId}/candidates/${candidateId}/approve/`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ notes }), _quiet: true,
  });
  if (!data) {
    notify.error(IS_AR ? 'فشل اعتماد الإصلاح' : 'Repair approval failed');
    return;
  }
  RP.repair.run = data;
  notify.success(IS_AR ? 'تم الاعتماد' : 'Optimisation approved');
  renderRpanel();
}

async function applyRepairCandidateFromPanel(candidateId) {
  const runId = RP.repair.run?.run?.id;
  if (!runId || !candidateId) return;
  const candidate = repairCandidateById(candidateId);
  if (!candidate) return;
  const ok = await confirmRepairAction({
    title: REPAIR_WORDS.applyOne(candidateId),
    sub: REPAIR_WORDS.applySub,
    body: String(safeHtml`<div class="tws-repair-panel">
      ${repairActionMetricsHtml(candidate)}
      ${repairDecisionGateHtml(candidate)}
      ${repairPreflightGateHtml(candidate)}
      <div class="tws-repair-explain">
        <div class="tws-repair-section-title">${REPAIR_WORDS.applyWrite}</div>
        ${repairExplainRow(REPAIR_WORDS.transaction, REPAIR_WORDS.applyTogether)}
        ${repairExplainRow(REPAIR_WORDS.rollback, REPAIR_WORDS.applyRollback)}
        ${repairPairNote(candidate) ? repairExplainRow(REPAIR_WORDS.twoSections, repairPairNote(candidate)) : ''}
      </div>
    </div>`),
    confirmLabel: REPAIR_WORDS.applyConfirm,
  });
  if (!ok) return;
  const data = await api(`/ops/tw/repair/runs/${runId}/candidates/${candidateId}/apply/`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({}), _quiet: true,
  });
  if (!data) {
    notify.error(IS_AR ? 'فشل تطبيق الإصلاح' : 'Repair apply failed');
    return;
  }
  RP.repair.run = data;
  await refreshAfterRepairMutation();
  notify.success(IS_AR ? 'تم تطبيق الإصلاح' : 'Optimisation applied');
  renderRpanel();
}

async function rollbackRepairFromPanel() {
  const runId = RP.repair.run?.run?.id;
  if (!runId) return;
  const appliedId = RP.repair.run?.summary?.application?.candidate_id || '';
  const candidate = appliedId ? repairCandidateById(appliedId) : null;
  const ok = await confirmRepairAction({
    title: appliedId ? REPAIR_WORDS.rollbackOne(appliedId) : REPAIR_WORDS.rollbackConfirm,
    sub: REPAIR_WORDS.rollbackSub,
    body: String(safeHtml`<div class="tws-repair-panel">
      ${candidate ? repairActionMetricsHtml(candidate) : ''}
      ${repairRollbackReadinessDetailHtml(RP.repair.run)}
      <div class="tws-repair-explain">
        <div class="tws-repair-section-title">${REPAIR_WORDS.rollbackSafety}</div>
        ${repairExplainRow(REPAIR_WORDS.ownership, REPAIR_WORDS.ownershipRule)}
        ${repairExplainRow(REPAIR_WORDS.manualEdits, REPAIR_WORDS.manualEditsRule)}
      </div>
    </div>`),
    confirmLabel: REPAIR_WORDS.rollbackConfirm,
  });
  if (!ok) return;
  const data = await api(`/ops/tw/repair/runs/${runId}/rollback/`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({}), _quiet: true,
  });
  if (!data) {
    notify.error(IS_AR ? 'فشل الاسترجاع' : 'Rollback failed');
    return;
  }
  RP.repair.run = data;
  await refreshAfterRepairMutation();
  notify.success(IS_AR ? 'تم الاسترجاع' : 'Repair rolled back');
  renderRpanel();
}

function openRepairReportFromPanel(candidateId = '') {
  const runId = RP.repair.run?.run?.id;
  if (!runId) return;
  const qs = candidateId ? `?candidate_id=${encodeURIComponent(candidateId)}` : '';
  window.open(`/ops/tw/repair/runs/${encodeURIComponent(runId)}/report/${qs}`, '_blank');
}

function globalRepairMetricHtml(label, value, cls = '') {
  return repairMetricHtml(label, value, cls);
}

function globalRepairPlanStatusLabel(status) {
  if (IS_AR) return repairSaid(String(status || 'draft').toLowerCase());
  const map = {
    draft: 'Draft',
    approved: 'Approved',
    applied: 'Applied',
    rolled_back: 'Rolled back',
    empty: 'No ready repairs',
    failed: 'Failed',
  };
  return map[String(status || '').toLowerCase()] || String(status || 'Draft').replace(/_/g, ' ');
}

function globalRepairPlanCanApprove(plan) {
  const status = String(plan?.plan?.status || '').toLowerCase();
  return status === 'draft' && Number(plan?.summary?.active_item_count || 0) > 0;
}

function globalRepairPlanCanApply(plan) {
  return String(plan?.plan?.status || '').toLowerCase() === 'approved';
}

function globalRepairPlanCanRollback(plan) {
  return String(plan?.plan?.status || '').toLowerCase() === 'applied';
}

function globalRepairPlanSummaryHtml(plan) {
  if (!plan) return '';
  const summary = plan.summary || {};
  const totals = summary.estimated_totals || {};
  const status = plan.plan?.status || summary.status || '';
  const governance = summary.governance || {};
  const skipped = summary.skipped || [];
  const selected = summary.simulation?.selected_count ?? 0;
  const scanned = summary.simulation?.scanned_run_count ?? 0;
  const searches = summary.searches || {};
  const searchTotal = Number(searches.total || 0);
  const untested = Number(searches.untested_candidates || 0);
  const pairs = Number(searches.two_section_items || 0);
  const failed = Number(searches.errors || 0);
  const scenarioUnresolved = summary.scenario_unresolved || {};
  const unresolvedBefore = totals.scenario_unresolved_students_before ?? scenarioUnresolved.student_count;
  const unresolvedAfter = totals.scenario_unresolved_students_after_plan ?? unresolvedBefore;
  return safeHtml`<div class="tws-repair-summary">
    <div class="tws-repair-metrics">
      ${globalRepairMetricHtml(REPAIR_WORDS.before, unresolvedBefore ?? 0, Number(unresolvedBefore || 0) ? 'bad' : 'good')}
      ${globalRepairMetricHtml(REPAIR_WORDS.after, unresolvedAfter ?? 0, Number(unresolvedAfter || 0) ? '' : 'good')}
      ${globalRepairMetricHtml(REPAIR_WORDS.studentsRecovered, totals.distinct_target_students_recovered ?? 0, 'good')}
      ${globalRepairMetricHtml(REPAIR_WORDS.existingLost, totals.existing_lost ?? 0, Number(totals.existing_lost || 0) ? 'bad' : '')}
      ${globalRepairMetricHtml(REPAIR_WORDS.items, summary.active_item_count ?? 0)}
    </div>
    <div class="tws-repair-reasons">
      ${repairChip(REPAIR_WORDS.objective, 'good')}
      ${repairChip(globalRepairPlanStatusLabel(status))}
      ${repairChip(REPAIR_WORDS.selectedOf(Number(selected), Number(scanned)))}
      ${searchTotal ? repairChip(REPAIR_WORDS.searchesOf(Number(searches.finished || 0), searchTotal)) : ''}
      ${failed ? repairChip(REPAIR_WORDS.searchesFailed(failed), 'muted') : ''}
      ${untested ? repairChip(REPAIR_WORDS.optionsUntested(untested), 'muted') : ''}
      ${pairs ? repairChip(REPAIR_WORDS.pairItems(pairs)) : ''}
      ${governance.approval_required ? repairChip(REPAIR_WORDS.approvalRequired) : ''}
      ${governance.cross_board_is_not_primary_objective ? repairChip(REPAIR_WORDS.crossBoard, 'muted') : ''}
    </div>
    ${skipped.length ? safeHtml`<div class="tws-repair-explain">
      <div class="tws-repair-section-title">${REPAIR_WORDS.skippedTitle}</div>
      ${skipped.slice(0, 5).map(row => safeHtml`<div class="tws-repair-explain-row">
        <b>${repairHtml(row.course_key ? repairCode(row.course_key) : repairSaid(row.code || 'Skipped'))}</b><span>${repairHtml(repairSaid(row.message || row.code || ''))}</span>
      </div>`)}
    </div>` : ''}
  </div>`;
}

/* An item's new times: every meeting it moves, by section for a two-section
   move (repairCandidateWhen). '' for an item from before 2026-12-21. */
function globalRepairItemWhen(item) {
  const metrics = item?.metrics || {};
  const destination = metrics.destination || {};
  const moves = metrics.moves || [];
  if (!moves.length && !destination.day) return '';
  return repairCandidateWhen({
    day: destination.day,
    start_time: destination.start_time,
    end_time: destination.end_time,
    metrics: { move_scope: { moves } },
  });
}

function globalRepairPlanItemHtml(item) {
  const metrics = item.metrics || {};
  const impact = item.impact || {};
  const recovered = impact.target_recovered_student_ids || [];
  const when = globalRepairItemWhen(item);
  const where = `${when || REPAIR_WORDS.placement(item.placement_id || '')} · `;
  const partner = metrics.partner;
  const report = item.links?.run_report;
  return safeHtml`<div class="tws-repair-candidate ${item.status === 'applied' ? 'best' : ''}">
    <div class="hd">
      <div class="when"><b>${repairHtml(repairCode(metrics.section_label || item.course_key) || REPAIR_WORDS.course)}</b><span>${repairHtml(where)}${repairSaid(item.status || '')}</span></div>
      ${repairChip(repairCode(item.candidate_id || ''))}
    </div>
    ${partner ? safeHtml`<div class="tws-repair-reasons">${repairChip(REPAIR_WORDS.movesToo(repairCode(partner.label || partner.course_key) || REPAIR_WORDS.anotherSection))}<span>${REPAIR_WORDS.bothMove}</span></div>` : ''}
    <div class="tws-repair-metrics">
      ${globalRepairMetricHtml(REPAIR_WORDS.recovered, metrics.blocked_recovered)}
      ${globalRepairMetricHtml(REPAIR_WORDS.unresolved, metrics.unresolved_blocked)}
      ${globalRepairMetricHtml(REPAIR_WORDS.moved, metrics.students_moved)}
      ${globalRepairMetricHtml(REPAIR_WORDS.changes, metrics.section_changes)}
    </div>
    <span>${REPAIR_WORDS.itemRecovered(Number(recovered.length || 0))}</span>
    <div class="acts">
      ${report ? safeHtml`<button class="tws-mini-action" data-global-repair-report="${report}" type="button">${REPAIR_WORDS.report}</button>` : ''}
    </div>
  </div>`;
}

function globalRepairPlanItemsHtml(plan) {
  const items = plan?.items || [];
  if (!items.length) return safeHtml`<div class="tws-fix-empty">${REPAIR_WORDS.noItems}</div>`;
  return safeHtml`<div class="tws-repair-list">${items.map(item => globalRepairPlanItemHtml(item))}</div>`;
}

function globalRepairPlanFormHtml() {
  return safeHtml`<div class="tws-repair-panel">
    <div class="tws-repair-target">
      <b>${REPAIR_WORDS.planAbout}</b><br>
      <span>${REPAIR_WORDS.planIntro}</span>
    </div>
    <div class="tws-repair-form">
      <select id="twsGlobalRepairMode" class="tws-repair-mode">
        <option value="conservative" ${RP.globalRepair.mode === 'conservative' ? 'selected' : ''}>${REPAIR_WORDS.conservative}</option>
        <option value="balanced" ${RP.globalRepair.mode === 'balanced' ? 'selected' : ''}>${REPAIR_WORDS.balanced}</option>
      </select>
      <input id="twsGlobalRepairMaxPlacements" type="number" min="1" max="25" step="1" value="${Number(RP.globalRepair.maxPlacements || 8)}" placeholder="${REPAIR_WORDS.maxPlacements}">
      <input id="twsGlobalRepairSolverSeconds" type="number" min="1" max="30" step="1" value="${Number(RP.globalRepair.maxSolverSeconds || 5)}" placeholder="${REPAIR_WORDS.solverSeconds}">
      <textarea id="twsGlobalRepairCourseKeys" placeholder="${REPAIR_WORDS.courseKeys}">${RP.globalRepair.courseKeysText || ''}</textarea>
      <span>${REPAIR_WORDS.planHint}</span>
      <div id="twsGlobalRepairStatus" class="tws-fix-empty" style="display:none"></div>
    </div>
  </div>`;
}

function globalRepairPlanResultHtml(plan) {
  return safeHtml`<div class="tws-repair-panel">
    ${globalRepairPlanSummaryHtml(plan)}
    ${globalRepairPlanItemsHtml(plan)}
  </div>`;
}

function wireGlobalRepairPlanModal(modal, plan) {
  modal.querySelectorAll('[data-global-repair-report]').forEach(btn => {
    btn.addEventListener('click', () => window.open(btn.dataset.globalRepairReport, '_blank'));
  });
  modal.querySelector('#twsGlobalRepairApprove')?.addEventListener('click', () => approveGlobalRepairPlanFromModal(modal));
  modal.querySelector('#twsGlobalRepairApply')?.addEventListener('click', () => applyGlobalRepairPlanFromModal(modal));
  modal.querySelector('#twsGlobalRepairRollback')?.addEventListener('click', () => rollbackGlobalRepairPlanFromModal(modal));
  updateGlobalRepairPlanActionBar(modal, plan);
}

function updateGlobalRepairPlanActionBar(modal, plan) {
  const bar = modal.querySelector('#twsGlobalRepairActions');
  if (!bar) return;
  bar.innerHTML = `
    <button class="tws-mini-action" id="twsGlobalRepairApprove" type="button" ${globalRepairPlanCanApprove(plan) ? '' : 'disabled'}>${REPAIR_WORDS.approvePlan}</button>
    <button class="tws-mini-action" id="twsGlobalRepairApply" type="button" ${globalRepairPlanCanApply(plan) ? '' : 'disabled'}>${REPAIR_WORDS.applyPlan}</button>
    <button class="tws-mini-action danger" id="twsGlobalRepairRollback" type="button" ${globalRepairPlanCanRollback(plan) ? '' : 'disabled'}>${REPAIR_WORDS.rollbackPlan}</button>
  `;
  bar.querySelector('#twsGlobalRepairApprove')?.addEventListener('click', () => approveGlobalRepairPlanFromModal(modal));
  bar.querySelector('#twsGlobalRepairApply')?.addEventListener('click', () => applyGlobalRepairPlanFromModal(modal));
  bar.querySelector('#twsGlobalRepairRollback')?.addEventListener('click', () => rollbackGlobalRepairPlanFromModal(modal));
}

function setGlobalRepairPlanModalResult(modal, plan) {
  const body = modal.querySelector('#twsModalBody');
  if (!body) return;
  body.innerHTML = String(safeHtml`
    <div id="twsGlobalRepairActions" style="display:flex;gap:6px;flex-wrap:wrap;margin-bottom:10px"></div>
    ${globalRepairPlanResultHtml(plan)}
  `);
  wireGlobalRepairPlanModal(modal, plan);
}

function readGlobalRepairPlanPayload(modal) {
  const mode = modal.querySelector('#twsGlobalRepairMode')?.value || RP.globalRepair.mode || 'conservative';
  const rawMaxPlacements = Number(modal.querySelector('#twsGlobalRepairMaxPlacements')?.value || 8);
  const rawSolverSeconds = Number(modal.querySelector('#twsGlobalRepairSolverSeconds')?.value || 5);
  const maxPlacements = Math.max(1, Math.min(25, Number.isFinite(rawMaxPlacements) ? rawMaxPlacements : 8));
  const maxSolverSeconds = Math.max(1, Math.min(30, Number.isFinite(rawSolverSeconds) ? rawSolverSeconds : 5));
  const courseKeysText = modal.querySelector('#twsGlobalRepairCourseKeys')?.value || '';
  const courseKeys = courseKeysText.split(/[,،]/).map(part => part.trim()).filter(Boolean);
  RP.globalRepair.mode = mode;
  RP.globalRepair.maxPlacements = maxPlacements;
  RP.globalRepair.maxSolverSeconds = maxSolverSeconds;
  RP.globalRepair.courseKeysText = courseKeysText;
  return {
    scenario_id: S.scenarioId,
    mode,
    max_placements: maxPlacements,
    course_keys: courseKeys,
    // Each section is searched as deeply as the panel's own analysis (2026-12-21):
    // it has its own request and its own 45 s of solving now.
    limits: {
      max_candidates: 80,
      max_solver_seconds: maxSolverSeconds,
      max_total_solver_seconds: 45,
    },
    notes: 'Created from split workspace global unresolved-student repair plan.',
  };
}

/* The plan is built one search per request (2026-12-21): Build plan starts it
   (its searches listed), then each advance runs one search, about a minute
   each, and the last one finishes the plan. The modal names the section being
   checked; a busy solver (503 SERVER_BUSY) is asked again after a pause, and a
   scenario switch stops the loop (the half-built plan can never be approved). */
const GLOBAL_REPAIR_WAIT_MS = 3000;
const GLOBAL_REPAIR_BUSY_MS = 5000;
const GLOBAL_REPAIR_MAX_FAILURES = 3;
const GLOBAL_REPAIR_MAX_ADVANCES = 2000;
const GLOBAL_REPAIR_SCOPE_LABELS = {
  single_session: IS_AR ? 'اللقاء وحده' : 'the meeting alone',
  lectures_only: IS_AR ? 'كل محاضراتها معاً' : 'all lectures together',
};

function globalRepairWait(ms) {
  return sleep(ms);
}

function globalRepairPlanBuilding(plan) {
  return Boolean(plan?.build?.building);
}

function globalRepairPlanProgressText(plan) {
  const build = plan?.build || {};
  const total = Number(build.total || 0);
  const finished = Number(build.finished || 0);
  if (!plan) return REPAIR_WORDS.choosing;
  const current = build.current;
  if (!current) return REPAIR_WORDS.trying;
  const how = GLOBAL_REPAIR_SCOPE_LABELS[current.move_scope] || repairState(current.move_scope);
  return REPAIR_WORDS.checking(`${current.course_key} ${current.section}`, how, Math.min(finished + 1, total), total);
}

function globalRepairPlanProgressHtml(plan) {
  const build = plan?.build || {};
  return safeHtml`<div class="tws-repair-panel" id="twsGlobalRepairProgress">
    <div class="tws-repair-target">
      <b>${REPAIR_WORDS.building}</b><br>
      <span>${REPAIR_WORDS.buildingHow}</span>
    </div>
    <div class="tws-repair-metrics">
      ${repairMetricHtml(REPAIR_WORDS.searchesDone, REPAIR_WORDS.someOf(Number(build.finished || 0), Number(build.total || 0)))}
    </div>
    <div class="tws-fix-empty" data-global-repair-progress>${repairHtml(globalRepairPlanProgressText(plan))}</div>
  </div>`;
}

/* The open modal is still this build's: not closed, not another dialog. */
function globalRepairBuildShown(modal) {
  return Boolean(modal?.classList.contains('open') && modal.querySelector('#twsGlobalRepairProgress'));
}

function showGlobalRepairProgress(modal, plan) {
  if (!globalRepairBuildShown(modal)) return;
  const body = modal.querySelector('#twsModalBody');
  if (body) body.innerHTML = String(globalRepairPlanProgressHtml(plan));
}

async function buildGlobalRepairPlan(modal, payload) {
  const token = RP.globalRepair.token;
  let refusal = null;
  const onError = (message, body, status) => { refusal = { message, body, status }; };
  let plan = await api('/ops/tw/repair/global-plans/', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload), _search: true,
  }, onError);
  if (token !== RP.globalRepair.token) return { plan: null, error: '', stale: true };
  if (!plan) return { plan: null, error: refusal?.message || 'failed' };
  RP.globalRepair.plan = plan;
  showGlobalRepairProgress(modal, plan);
  const url = `/ops/tw/repair/global-plans/${encodeURIComponent(plan.plan?.id || '')}/advance/`;
  let failures = 0;
  for (let advances = 0; globalRepairPlanBuilding(plan); advances += 1) {
    if (advances >= GLOBAL_REPAIR_MAX_ADVANCES) return { plan, error: REPAIR_WORDS.tooLong };
    refusal = null;
    const next = await api(url, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: '{}', _search: true,
    }, onError);
    if (token !== RP.globalRepair.token) return { plan: null, error: '', stale: true };
    if (next) {
      plan = next;
      failures = 0;
      RP.globalRepair.plan = plan;
      showGlobalRepairProgress(modal, plan);
      // Another call holds the last open search: give it time.
      if (next.advance?.did === 'wait') await globalRepairWait(GLOBAL_REPAIR_WAIT_MS);
      continue;
    }
    if (serverBusy({ status: refusal?.status }, refusal?.body)) {
      await globalRepairWait(GLOBAL_REPAIR_BUSY_MS);
      continue;
    }
    if (Number(refusal?.status) >= 400 && Number(refusal?.status) < 500) {
      return { plan, error: refusal.message || 'failed' };
    }
    failures += 1;
    if (failures >= GLOBAL_REPAIR_MAX_FAILURES) return { plan, error: refusal?.message || 'failed' };
    await globalRepairWait(GLOBAL_REPAIR_WAIT_MS);
  }
  return { plan, error: '' };
}

async function createGlobalRepairPlanFromModal(modal) {
  if (!S.scenarioId || RP.globalRepair.busy) return false;
  const payload = readGlobalRepairPlanPayload(modal);
  const token = RP.globalRepair.token;
  RP.globalRepair.busy = true;
  const body = modal.querySelector('#twsModalBody');
  if (body) body.innerHTML = String(globalRepairPlanProgressHtml(null));
  modal.querySelectorAll('#twsModalFooter button').forEach(btn => {
    if (btn.textContent === REPAIR_WORDS.buildPlan) btn.disabled = true;
  });
  const { plan, error, stale } = await buildGlobalRepairPlan(modal, payload);
  if (stale || token !== RP.globalRepair.token) return false;
  RP.globalRepair.busy = false;
  const shown = globalRepairBuildShown(modal);
  if (!plan || error) {
    RP.globalRepair.plan = null;
    notify.error(REPAIR_WORDS.planFailed);
    if (shown) {
      openGlobalRepairPlanModal();
      const status = $('twsModal')?.querySelector('#twsGlobalRepairStatus');
      if (status) {
        status.style.display = '';
        status.textContent = REPAIR_WORDS.notBuilt(error && error !== 'failed' ? repairSaid(error) : '');
      }
    }
    return false;
  }
  RP.globalRepair.plan = plan;
  if (shown) openGlobalRepairPlanModal(plan);
  notify.success(REPAIR_WORDS.planReady);
  return false;
}

async function approveGlobalRepairPlanFromModal(modal) {
  const planId = RP.globalRepair.plan?.plan?.id;
  if (!planId) return;
  const data = await api(`/ops/tw/repair/global-plans/${encodeURIComponent(planId)}/approve/`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ notes: 'Approved from split workspace global repair plan.' }), _quiet: true,
  });
  if (!data) {
    notify.error(REPAIR_WORDS.planApproveFailed);
    return;
  }
  RP.globalRepair.plan = data;
  setGlobalRepairPlanModalResult(modal, data);
  notify.success(REPAIR_WORDS.planApproved);
}

async function applyGlobalRepairPlanFromModal(modal) {
  const planId = RP.globalRepair.plan?.plan?.id;
  if (!planId) return;
  const ok = await confirmRepairAction({
    title: REPAIR_WORDS.planApplyTitle,
    sub: REPAIR_WORDS.planApplySub,
    body: String(safeHtml`<div class="tws-repair-panel">
      ${globalRepairPlanSummaryHtml(RP.globalRepair.plan)}
      <div class="tws-repair-explain">
        <div class="tws-repair-section-title">${REPAIR_WORDS.planWrite}</div>
        ${repairExplainRow(REPAIR_WORDS.planTarget, REPAIR_WORDS.planTargetRule)}
        ${repairExplainRow(REPAIR_WORDS.safety, REPAIR_WORDS.planSafetyRule)}
        ${Number(RP.globalRepair.plan?.summary?.searches?.two_section_items || 0) ? repairExplainRow(REPAIR_WORDS.twoSections, REPAIR_WORDS.planPairRule) : ''}
      </div>
    </div>`),
    confirmLabel: REPAIR_WORDS.applyPlan,
  });
  if (!ok) {
    openGlobalRepairPlanModal(RP.globalRepair.plan);
    return;
  }
  const data = await api(`/ops/tw/repair/global-plans/${encodeURIComponent(planId)}/apply/`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({}), _quiet: true,
  });
  if (!data) {
    notify.error(REPAIR_WORDS.planApplyFailed);
    openGlobalRepairPlanModal(RP.globalRepair.plan);
    return;
  }
  RP.globalRepair.plan = data;
  await refreshAfterRepairMutation();
  notify.success(REPAIR_WORDS.planApplied);
  openGlobalRepairPlanModal(data);
}

async function rollbackGlobalRepairPlanFromModal(modal) {
  const planId = RP.globalRepair.plan?.plan?.id;
  if (!planId) return;
  const ok = await confirmRepairAction({
    title: REPAIR_WORDS.planRollbackTitle,
    sub: REPAIR_WORDS.planRollbackSub,
    body: String(safeHtml`<div class="tws-repair-panel">
      ${globalRepairPlanSummaryHtml(RP.globalRepair.plan)}
      <div class="tws-repair-explain">
        <div class="tws-repair-section-title">${REPAIR_WORDS.rollbackSafety}</div>
        ${repairExplainRow(REPAIR_WORDS.planOwnership, REPAIR_WORDS.planOwnershipRule)}
      </div>
    </div>`),
    confirmLabel: REPAIR_WORDS.rollbackPlan,
  });
  if (!ok) {
    openGlobalRepairPlanModal(RP.globalRepair.plan);
    return;
  }
  const data = await api(`/ops/tw/repair/global-plans/${encodeURIComponent(planId)}/rollback/`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({}), _quiet: true,
  });
  if (!data) {
    notify.error(REPAIR_WORDS.planRollbackFailed);
    openGlobalRepairPlanModal(RP.globalRepair.plan);
    return;
  }
  RP.globalRepair.plan = data;
  await refreshAfterRepairMutation();
  notify.success(REPAIR_WORDS.planRolledBack);
  openGlobalRepairPlanModal(data);
}

function openGlobalRepairPlanModal(plan = null) {
  if (!S.scenarioId) {
    notify.warning(REPAIR_WORDS.scenarioFirst);
    return;
  }
  const existing = plan || RP.globalRepair.plan;
  if (RP.globalRepair.busy) {
    openModal({
      title: REPAIR_WORDS.planTitle,
      sub: REPAIR_WORDS.planSub,
      width: 'wide',
      body: String(globalRepairPlanProgressHtml(existing)),
      buttons: [{ label: REPAIR_WORDS.close }],
    });
    return;
  }
  const replaceable = ['draft', 'empty', 'rolled_back', 'failed'].includes(String(existing?.plan?.status || '').toLowerCase());
  openModal({
    title: REPAIR_WORDS.planTitle,
    sub: REPAIR_WORDS.planSub,
    width: 'wide',
    body: String(existing
      ? safeHtml`<div id="twsGlobalRepairActions" style="display:flex;gap:6px;flex-wrap:wrap;margin-bottom:10px"></div>${globalRepairPlanResultHtml(existing)}`
      : globalRepairPlanFormHtml()),
    buttons: existing
      ? [
          ...(replaceable ? [{
            label: REPAIR_WORDS.newPlan,
            onClick: () => {
              RP.globalRepair.plan = null;
              openGlobalRepairPlanModal();
              return false;
            },
          }] : []),
          { label: REPAIR_WORDS.close },
        ]
      : [
          { label: REPAIR_WORDS.cancel },
          { label: REPAIR_WORDS.buildPlan, variant: 'primary', onClick: createGlobalRepairPlanFromModal },
        ],
  });
  const modal = $('twsModal');
  if (existing && modal) wireGlobalRepairPlanModal(modal, existing);
}

async function refreshAfterRepairMutation() {
  RP.capacity = {};
  RP.builder.roomCache = {};
  RP.builder.studentCache = {};
  RP.studentBlockers = {
    token: RP.studentBlockers.token + 1,
    scenarioId: null,
    data: null,
    activeCourse: RP.studentBlockers.activeCourse,
  };
  for (let i = 0; i < paneCount(); i += 1) {
    if (S.panes[i].boardId) await loadAndRenderPane(i);
  }
  await refreshBoardsSummary();
  if (SB.open) await loadSidebarBudget();
}

function renderRpanelRepair(body) {
  if (!S.selectedPlacementId) {
    body.innerHTML = `<div class="tws-empty-state"><span class="ic">◎</span>${IS_AR ? 'اختر شعبة أولاً' : 'Select a placement first'}</div>`;
    return;
  }
  const located = findPlacement(S.selectedPlacementId);
  if (!located) {
    body.innerHTML = `<div class="tws-empty-state"><span class="ic">◎</span>${IS_AR ? 'الشعبة غير موجودة' : 'Selected placement was not found'}</div>`;
    return;
  }
  const placement = located.placement;
  const run = String(RP.repair.placementId) === String(placement.id) ? RP.repair.run : null;
  // "Lectures only" asked from a section's lab: the run is about its lectures.
  const labStays = String(run?.run?.target_placement_id ?? placement.id) !== String(placement.id);
  const candidates = run?.candidates || [];
  const bestId = run?.summary?.best_candidate_id || bestRepairCandidate(run)?.candidate_id || '';
  const room = roomSaid(globalThis.TimetableMeetingPolicy?.roomLabel(placement, IS_AR, REPAIR_WORDS.noRoom) || placement.room || REPAIR_WORDS.noRoom);
  const place = [SPLIT_MOVE_WORDS.when(placement.day, placement.start_time, placement.end_time),
    ...[room, placement.course_name || ''].map(SPLIT_MOVE_WORDS.evidence)].join(' · ');
  body.innerHTML = String(safeHtml`<div class="tws-repair-panel">
    <div class="tws-repair-target">
      <b>${repairHtml(repairCode(`${placement.course_code} ${placement.section || ''}`))}</b><br>
      <span>${repairHtml(place)}</span>
      ${labStays ? safeHtml`<br><span>${IS_AR ? 'تُنقل محاضرات الشعبة، ويبقى هذا المعمل في وقته.' : 'The section’s lectures move; this lab stays at its time.'}</span>` : ''}
    </div>
    <div class="tws-repair-form">
      <select id="twsRepairMode" class="tws-repair-mode">
        <option value="conservative" ${RP.repair.mode === 'conservative' ? 'selected' : ''}>${REPAIR_WORDS.conservative}</option>
        <option value="balanced" ${RP.repair.mode === 'balanced' ? 'selected' : ''}>${REPAIR_WORDS.balanced}</option>
        <option value="simulation" ${RP.repair.mode === 'simulation' ? 'selected' : ''}>${REPAIR_WORDS.simulationOnly}</option>
      </select>
      <select id="twsRepairMoveScope" class="tws-repair-mode">
        <option value="single_session" ${RP.repair.moveScope === 'single_session' ? 'selected' : ''}>${REPAIR_WORDS.oneSession}</option>
        <option value="all_sessions" ${RP.repair.moveScope === 'all_sessions' ? 'selected' : ''}>${REPAIR_WORDS.allSessions}</option>
        <option value="lectures_only" ${RP.repair.moveScope === 'lectures_only' ? 'selected' : ''}>${REPAIR_WORDS.lecturesOnly}</option>
      </select>
      <textarea id="twsRepairBlockedIds" placeholder="${REPAIR_WORDS.blockedIds}">${RP.repair.blockedIdsText || ''}</textarea>
      <button class="tws-btn primary" id="twsRunRepair" type="button" ${RP.repair.busy ? 'disabled' : ''}>${RP.repair.busy ? REPAIR_WORDS.analysing : REPAIR_WORDS.analyse}</button>
      <span>${IS_AR ? 'اترك القائمة فارغة لاستخدام طلبات المقرر من السيناريو.' : 'Leave blank to use scenario course demand as the recovery target.'}</span>
    </div>
    ${repairRunSummaryHtml(run)}
    <div class="tws-repair-list">
      ${candidates.length
        ? candidates.map(candidate => repairCandidateCardHtml(candidate, run, String(candidate.candidate_id) === String(bestId)))
        : safeHtml`<div class="tws-fix-empty">${IS_AR ? 'لم يتم تشغيل تحليل الإصلاح بعد.' : 'No repair analysis has been run for this selected section yet.'}</div>`}
    </div>
  </div>`);
  body.querySelector('#twsRepairBlockedIds')?.addEventListener('input', e => {
    RP.repair.blockedIdsText = e.target.value || '';
  });
  body.querySelector('#twsRepairMode')?.addEventListener('change', e => {
    RP.repair.mode = e.target.value || 'conservative';
  });
  body.querySelector('#twsRepairMoveScope')?.addEventListener('change', e => {
    RP.repair.moveScope = e.target.value || 'single_session';
  });
  body.querySelector('#twsRunRepair')?.addEventListener('click', runRepairAnalysisFromPanel);
  body.querySelector('#twsRepairReport')?.addEventListener('click', () => openRepairReportFromPanel());
  body.querySelector('#twsRepairRollback')?.addEventListener('click', rollbackRepairFromPanel);
  body.querySelectorAll('[data-repair-detail]').forEach(btn => {
    btn.addEventListener('click', () => {
      const candidate = candidates.find(c => String(c.candidate_id) === String(btn.dataset.repairDetail));
      if (candidate) repairCandidateDetailModal(candidate, run);
    });
  });
  body.querySelectorAll('[data-repair-approve]').forEach(btn => {
    btn.addEventListener('click', () => approveRepairCandidateFromPanel(btn.dataset.repairApprove));
  });
  body.querySelectorAll('[data-repair-report]').forEach(btn => {
    btn.addEventListener('click', () => openRepairReportFromPanel(btn.dataset.repairReport));
  });
  body.querySelectorAll('[data-repair-apply]').forEach(btn => {
    btn.addEventListener('click', () => applyRepairCandidateFromPanel(btn.dataset.repairApply));
  });
}

function selectionRoomSlot(placement, pending) {
  return pending
    ? { day: pending.day, start: pending.start, end: pending.end, label: IS_AR ? 'خانة المعاينة' : 'Preview slot' }
    : { day: placement.day, start: placement.start_time, end: placement.end_time, label: PAGE_WORDS.currentSlot };
}

function roomCacheKey(placementId, slot) {
  return [placementId, slot.day, slot.start, slot.end].join('|');
}

function roomCandidateStatusText(room) {
  const reasons = (Array.isArray(room?.reasons) ? room.reasons.filter(Boolean) : []).slice(0, 3).map(serverSaid).join(' | ');
  if (!roomFitsSection(room)) return reasons || (IS_AR ? 'لا تصلح لهذه الشعبة' : 'Blocked for this section');
  if (roomIsScheduleClean(room)) return IS_AR ? 'القاعة مناسبة وجدولها بلا تعارض' : 'Room fits and the schedule is clean';
  if (reasons) return reasons;
  if (Number(room.validation?.critical_count || 0) > 0) {
    return IS_AR ? 'القاعة مناسبة، ويبقى تعارض في الوقت أو المدرس' : 'Room fits, but time/instructor conflict remains';
  }
  if (Number(room.validation?.warning_count || 0) > 0) {
    return IS_AR ? 'القاعة مناسبة، وفي الجدول تحذير' : 'Room fits, with schedule warning';
  }
  return IS_AR ? 'القاعة مناسبة لهذه الشعبة' : 'Room fits this section';
}

function roomCandidateCardHtml(room, idx, currentRoom) {
  const tone = room.tone || (roomIsScheduleClean(room) ? 'clean' : roomIsAssignable(room) ? 'warn' : 'block');
  const detail = roomCandidateStatusText(room);
  const isCurrent = String(currentRoom || '').trim().toUpperCase() === String(room.room_code || '').trim().toUpperCase();
  // An occupied room that fits stays assignable by hand; its card keeps the
  // clash tone and names the occupier.
  const clashTitle = !roomIsAssignable(room) && roomFitsSection(room)
    ? ` title="${esc(IS_AR ? 'القاعة مشغولة في هذا الوقت: سيُحفظ التعيين مع تعارض قاعة' : 'Room occupied at this time: assigning it keeps a room clash')}"`
    : '';
  const apply = roomFitsSection(room)
    ? `<button class="tws-room-apply" data-room-idx="${idx}" type="button"${clashTitle}>${esc(isCurrent ? (IS_AR ? 'إبقاء' : 'Keep') : (IS_AR ? 'تطبيق' : 'Apply'))}</button>`
    : `<button class="tws-room-apply" type="button" disabled>${IS_AR ? 'لا تصلح' : 'Blocked'}</button>`;
  return `<div class="tws-room-card ${tone}">
    <div class="tws-room-main">
      <b>${esc(room.room_code)}</b>
      <span>${esc(serverSaid(room.room_type))} · ${esc(room.section ? serverSaid(room.section) : (IS_AR ? 'الشطران' : 'Any'))} · ${room.capacity || 0}</span>
      ${apply}
    </div>
    <div class="tws-room-detail">${esc(detail)}</div>
    ${room.occupied_by && room.occupied_by.length
      ? `<div class="tws-room-occupied">${room.occupied_by.slice(0, 2).map(o => `${safeHtml`${saidHtml(`${SPLIT_MOVE_WORDS.evidence(o.board_label)} ${repairCode(o.section)} ${PAGE_WORDS.hours(o.start, o.end)}`)}`}`).join('<br>')}</div>`
      : ''}
  </div>`;
}

function studentEvidenceHtml(data) {
  if (!data) return `<div class="tws-fix-empty">${IS_AR ? 'جارٍ تحميل بيانات الطلاب…' : 'Loading student evidence...'}</div>`;
  const conflicts = data.conflicts || [];
  if (!conflicts.length) {
    return `<div class="tws-fix-empty">${IS_AR ? 'لا طلاب متأثرون في الوقت الحالي لهذا اللقاء.' : `No direct student evidence for this placement's current time.`}</div>`;
  }
  const rows = conflicts.slice(0, 4).map(c => `<div class="tws-student-evidence-row">
    <div class="tws-student-evidence-main">
      <b>${esc(c.course_code)}-${esc(c.section)}</b>
      <span>${safeHtml`${saidHtml(`${SPLIT_MOVE_WORDS.evidence(c.board_label)} · ${serverSaid(c.time)}`)}`}</span>
      <em>${esc(PAGE_WORDS.students(c.affected_count || 0))}</em>
    </div>
    ${(c.students || []).slice(0, 5).map(s => `<div class="tws-student-chip">${esc(s.student_id)} · ${safeHtml`${saidHtml(repairCode(`${s.program || ''}${s.section ? ` ${s.section}` : ''}`))}`}${s.total_earned_credits != null ? ` · ${esc(IS_AR ? PAGE_WORDS.credits(s.total_earned_credits) : `${s.total_earned_credits}cr`)}` : ''}</div>`).join('')}
  </div>`).join('');
  return `<div class="tws-student-evidence-summary">${IS_AR ? 'الطلاب المتأثرون: ' : ''}<b>${data.affected_student_count || 0}</b>${IS_AR ? '' : ' affected unique students'} · ${esc(serverSaid(data.source || ''))}</div>${rows}`;
}

async function applyRoomCandidate(placementId, room, slot, opts = {}) {
  const {
    refresh = true,
    notifyResult = true,
    recordUndo = true,
    requireScheduleClean = false,
  } = opts;
  const located = findPlacement(placementId);
  if (!located || !room?.room_code) return null;
  if (requireScheduleClean && !roomIsScheduleClean(room)) {
    if (notifyResult) notify.warning(IS_AR ? 'في جدول القاعة ملاحظات، فلا تُعيَّن ضمن دفعة.' : 'This room is not clean enough for bulk assignment.');
    return null;
  }
  if (!roomFitsSection(room)) {
    if (notifyResult) notify.warning(IS_AR ? 'لا تستوفي هذه القاعة متطلبات الشعبة.' : 'This room does not meet the section requirements.');
    return null;
  }
  const p = located.placement;
  const oldRoom = p.room || '';
  const oldDay = p.day;
  const oldStart = p.start_time;
  const oldEnd = p.end_time;
  const timeChanged = oldDay !== slot.day || oldStart !== slot.start || oldEnd !== slot.end;
  if (globalThis.TimetableMeetingPolicy?.isEnglish(p) && timeChanged) {
    const pattern = TimetableMeetingPolicy.patterns.find(row => row.start === slot.start && row.end === slot.end);
    return switchEnglishSplitPattern(placementId, pattern?.pattern_id, null, { room: room.room_code, refresh, notifyResult, recordUndo });
  }
  // A lock freezes the section's days and times, not its room: a room change
  // at the current slot needs no unlock, a previewed new slot does.
  if (p.is_locked && timeChanged) {
    if (notifyResult) notify.warning(IS_AR
      ? 'الشعبة مقفلة: يمكن تغيير قاعتها في وقتها الحالي فقط. افتح القفل لتغيير الوقت.'
      : 'Locked section: its room can change only at its current time. Unlock it to change the time.');
    return null;
  }
  if (oldRoom === room.room_code && oldDay === slot.day && oldStart === slot.start) {
    if (notifyResult) notify.success(IS_AR ? 'القاعة معيَّنة من قبل' : 'Room already assigned');
    return { already_assigned: true };
  }
  let failure = '';
  const data = await doMove(placementId, slot.day, slot.start, slot.end, room.room_code, true, message => { failure = message; });
  if (!data) {
    if (notifyResult) notify.error([IS_AR ? 'تعذّر تعيين القاعة' : 'Room assignment failed', SPLIT_MOVE_WORDS.evidence(failure)].filter(Boolean).join(': '));
    return null;
  }
  if (recordUndo) {
    S.undoStack.push({
      type: 'move',
      placement_id: placementId,
      old_day: oldDay,
      old_start: oldStart,
      old_end: oldEnd,
      old_room: oldRoom,
      new_day: slot.day,
      new_start: slot.start,
      new_end: slot.end,
      new_room: room.room_code,
    });
    S.redoStack = [];
    updateUndoRedoButtons();
  }
  clearSlotAssist();
  // A shared section's room changes on every board copy at that slot.
  const boardIds = new Set([S.panes[located.paneIdx]?.boardId, ...(data.placements || []).map(row => row.board_id)]);
  if (refresh) {
    for (let i = 0; i < paneCount(); i++) {
      if (boardIds.has(S.panes[i].boardId)) await loadAndRenderPane(i);
    }
    await refreshBoardsSummary();
    S.selectedPlacementId = placementId;
    S.selectedPaneIdx = located.paneIdx;
  }
  if (notifyResult) {
    const conflicts = manualConflictCount(data.validation);
    if (conflicts > 0) {
      notify.warning(IS_AR
        ? `تم تعيين القاعة ${ltrIsolate(room.room_code)} مع ${conflicts} تعارض`
        : `Assigned room ${room.room_code} with ${conflicts} conflict(s)`);
    } else {
      notify.success(IS_AR ? `عُيِّنت القاعة ${ltrIsolate(room.room_code)}` : `Assigned room ${room.room_code}`);
    }
  }
  return data;
}

async function refreshSelectionBuilderPanels(body, placement, pending) {
  const roomBox = body.querySelector('#twsRoomCandidates');
  const studentBox = body.querySelector('#twsStudentEvidence');
  const placementId = placement.id;
  const slot = selectionRoomSlot(placement, pending);
  const token = ++RP.builder.token;
  const when = SPLIT_MOVE_WORDS.when(slot.day, slot.start, slot.end);
  if (roomBox) roomBox.innerHTML = `<div class="tws-fix-empty">${safeHtml`${saidHtml(IS_AR ? `جارٍ البحث عن قاعات: ${when}…` : `Finding rooms for ${when}...`)}`}</div>`;
  if (studentBox) studentBox.innerHTML = studentEvidenceHtml(RP.builder.studentCache[placementId]);

  const key = roomCacheKey(placementId, slot);
  const roomPromise = RP.builder.roomCache[key]
    ? Promise.resolve(RP.builder.roomCache[key])
    : api(`/ops/tw/placements/${placementId}/room-candidates/?${new URLSearchParams({ day: slot.day, start_time: slot.start, end_time: slot.end }).toString()}`, { _preview: 'selection-rooms' }).then(data => {
      if (data) RP.builder.roomCache[key] = data;
      return data;
    });
  const studentPromise = RP.builder.studentCache[placementId]
    ? Promise.resolve(RP.builder.studentCache[placementId])
    : api(`/ops/tw/placements/${placementId}/student-evidence/?limit=40`, { _preview: 'selection-evidence' }).then(data => {
      if (data) RP.builder.studentCache[placementId] = data;
      return data;
    });

  const [roomData, studentData] = await Promise.all([roomPromise, studentPromise]);
  if (token !== RP.builder.token || !RP.open || RP.tab !== 'selection' || String(S.selectedPlacementId) !== String(placementId)) return;
  if (roomBox) {
    const rooms = roomData?.candidates || [];
    const target = roomData?.target || {};
    const onlineRoom = !!(target.is_online || roomData?.summary?.is_online);
    const noRoomRequired = globalThis.TimetableMeetingPolicy?.isEnglish(placement) || roomData?.summary?.room_required === false;
    roomBox.innerHTML = noRoomRequired
      ? `<div class="tws-room-target"><b>${esc(slot.label)}</b><span>${safeHtml`${saidHtml(when)}`} · ${IS_AR ? 'لا يحتاج إلى قاعة' : 'No room required'}</span></div>
         <div class="tws-fix-empty">${IS_AR ? 'محاضرة الإنجليزية لا تحتاج إلى قاعة. تبقى مواعيد اللقاءات وفحوص المحاضر سارية.' : 'No room required. Meeting times and instructor checks still apply.'}</div>`
      : onlineRoom
      ? `<div class="tws-room-target">
          <b>${esc(slot.label)}</b>
          <span>${safeHtml`${saidHtml(when)}`} · ${IS_AR ? 'عن بُعد' : 'online'}</span>
        </div>
        <div class="tws-fix-empty">${IS_AR ? 'مقرر إلكتروني، لا يحتاج إلى قاعة.' : 'Online course, no physical room needed.'}</div>`
      : `<div class="tws-room-target">
          <b>${esc(slot.label)}</b>
          <span>${safeHtml`${saidHtml(when)}`} · ${esc(serverSaid(target.required_type || ''))} · ${esc(PAGE_WORDS.seats(target.required_capacity || 0))}${target.required_gender ? ` · ${esc(serverSaid(target.required_gender))}` : ''}</span>
        </div>
        ${rooms.length ? rooms.slice(0, 8).map((room, idx) => roomCandidateCardHtml(room, idx, placement.room)).join('') : `<div class="tws-fix-empty">${IS_AR ? 'لا توجد قاعات.' : 'No rooms found.'}</div>`}`;
    roomBox.querySelectorAll('.tws-room-apply[data-room-idx]').forEach(btn => {
      btn.addEventListener('click', () => {
        const room = rooms[parseInt(btn.dataset.roomIdx || '-1')];
        applyRoomCandidate(placementId, room, slot);
      });
    });
  }
  if (studentBox) studentBox.innerHTML = studentEvidenceHtml(studentData);
}

function renderRpanelSelection(body) {
  if (!S.selectedPlacementId) {
    body.innerHTML = `<div class="tws-empty-state"><span class="ic">◉</span>${IS_AR ? 'اختر شعبة للاطلاع' : 'Click a placement to inspect'}</div>`;
    return;
  }
  const located = findPlacement(S.selectedPlacementId);
  if (!located) { body.innerHTML = `<div class="tws-empty-state"><span class="ic">◉</span>${IS_AR ? 'غير موجود' : 'Not found'}</div>`; return; }
  const p = located.placement;
  // With one teacher per section, the section's teacher by the shared rule
  // (as the drawer and classic show it): never a meeting row's name.
  const instructor = placementTeacherName(p);
  const instructorHtml = hasSectionTeacher(p) ? sectionTeacherHtml(p) : safeHtml`${instructor || '—'}`;
  const board = S.boards.find(b => b.id === S.panes[located.paneIdx].boardId) || { label: '—' };
  const pending = S.slotAssist.pendingMove && String(S.slotAssist.pendingMove.placementId) === String(p.id)
    ? S.slotAssist.pendingMove
    : null;
  const pendingCandidate = pending
    ? S.slotAssist.candidates.get(slotAssistKey(S.slotAssist.kind, pending.day, pending.start))
    : null;
  const pendingBest = pending ? moveBestLine(pending.best) : null;
  const instructorKey = protectionValue(instructor);
  const roomKey = protectionValue(p.room);
  const timeKey = timeProtectionKey(p.day, columnStart(p));
  const instructorProtected = instructorKey && S.protections.instructors.has(instructorKey);
  const roomProtected = roomKey && roomKey !== 'UNASSIGNED' && S.protections.rooms.has(roomKey);
  const timeProtected = S.protections.times.has(timeKey);
  const protectionReasons = placementProtectionReasons(p);
  const selectedIssues = placementIssuesFromMap(
    placementIssueMap((S.panes[located.paneIdx].boardData || {}).conflicts || {}, S.panes[located.paneIdx].boardId),
    p.id,
  );
  body.innerHTML = `
    <div class="tws-sel-field"><span class="label">${IS_AR ? 'المقرر' : 'Course'}</span><span class="value">${esc(p.course_code)}</span></div>
    <div class="tws-sel-field"><span class="label">${IS_AR ? 'الاسم' : 'Name'}</span><span class="value">${esc(p.course_name || '—')}</span></div>
    <div class="tws-sel-field"><span class="label">${IS_AR ? 'الشعبة' : 'Section'}</span><span class="value">${esc(p.section || '—')}</span></div>
    ${globalThis.TimetableMeetingPolicy?.isEnglish(p) ? `<div class="tw-pattern-label">${esc(TimetableMeetingPolicy.label(p, IS_AR))} · ${esc(PAGE_WORDS.englishDays())}</div><button type="button" class="tw-pattern-action" id="twsEnglishPattern">${IS_AR ? 'تغيير نمط الشعبة' : 'Change section pattern'}</button>` : ''}
    <div id="twsSelLens" class="tws-sel-group" data-placement-id="${esc(p.id)}">${planLensDetailsFieldsHtml(p)}</div>
    ${programmeMarkHostHtml(p, PM_VIEWS.selection)}
    <div class="tws-sel-field"><span class="label">${IS_AR ? 'اللوحة' : 'Board'}</span><span class="value">${esc(boardName(board.label))}</span></div>
    ${safeHtml`${splitGroupsFieldHtml(p)}`}
    <div class="tws-sel-field"><span class="label">${IS_AR ? 'اليوم' : 'Day'}</span><span class="value">${esc(PAGE_WORDS.day(p.day))}</span></div>
    <div class="tws-sel-field"><span class="label">${IS_AR ? 'الوقت' : 'Time'}</span><span class="value">${safeHtml`${saidHtml(repairCode(`${p.start_time} – ${p.end_time}`))}`}</span></div>
    ${safeHtml`${splitTimeHtml(p, 'twsSelTime')}`}
    <div class="tws-sel-field"><span class="label">${IS_AR ? 'القاعة' : 'Room'}</span><span class="value">${esc(roomSaid(globalThis.TimetableMeetingPolicy?.roomLabel(p, IS_AR) || p.room || '—'))}</span></div>
    <div class="tws-sel-field"><span class="label">${IS_AR ? 'المدرس' : 'Instructor'}</span><span class="value" id="twsSelInstructor">${safeHtml`${instructorHtml}`}</span></div>
    <div class="tws-sel-field"><span class="label">${IS_AR ? 'السعة' : 'Capacity'}</span><span class="value">${esc(String(splitSeatLimit(p) || '—'))}</span></div>
    <div class="tws-sel-field"><span class="label">${IS_AR ? 'مقفل' : 'Locked'}</span><span class="value">${p.is_locked ? (IS_AR ? 'نعم' : 'Yes') : (IS_AR ? 'لا' : 'No')}</span></div>
    ${selectionConflictEvidenceHtml(selectedIssues)}
    <div class="tws-protect-panel">
      <div class="tws-protect-title">${IS_AR ? 'حماية التحريك التلقائي' : 'Move protection'}</div>
      <div class="tws-protect-grid">
        <button class="tws-protect-btn${p.is_locked ? ' on' : ''}" data-protect="section" data-lock-placement-id="${p.id}" title="${esc(LOCK_HELP)}" ${pendingLockPlacements.has(String(p.id)) ? 'disabled aria-busy="true"' : splitViewOnly() ? 'disabled' : ''}>${p.is_locked ? (IS_AR ? 'فتح الشعبة' : 'Unlock section') : (IS_AR ? 'قفل الشعبة' : 'Lock section')}</button>
        <button class="tws-protect-btn${instructorProtected ? ' on' : ''}" data-protect="instructor" ${instructorKey ? '' : 'disabled'}>${IS_AR ? 'حماية المدرس' : 'Protect instructor'}</button>
        <button class="tws-protect-btn${roomProtected ? ' on' : ''}" data-protect="room" ${roomKey && roomKey !== 'UNASSIGNED' ? '' : 'disabled'}>${IS_AR ? 'حماية القاعة' : 'Protect room'}</button>
        <button class="tws-protect-btn${timeProtected ? ' on' : ''}" data-protect="time">${IS_AR ? 'حماية الوقت' : 'Protect time'}</button>
      </div>
      <div class="tws-protect-note">${safeHtml`${saidHtml(protectionReasons.join(' · ') || (IS_AR ? 'غير محمي من الإصلاح التلقائي.' : 'Not protected from auto-fix.'))}`}</div>
    </div>
    ${guidedResolverHtml(p)}
    <div class="tws-sel-action">
      ${pending
        ? `<b>${IS_AR ? 'معاينة النقل' : 'Move preview'}:</b> ${safeHtml`${saidHtml(`${SPLIT_MOVE_WORDS.when(pending.day, pending.start, pending.end)} · ${splitSlotDetail(pendingCandidate)}`)}`}${pendingBest ? `<br><span class="tws-move-best" title="${esc(pendingBest.title)}">${esc(pendingBest.text)}</span>` : ''}<br>${IS_AR ? 'انقر نفس الخلية مرة أخرى للتطبيق.' : 'Click the same highlighted slot again to apply.'}`
        : splitViewOnly() ? esc(splitReadOnlyWords()) : `<b>${IS_AR ? 'إجراء سريع' : 'Quick action'}:</b> ${IS_AR ? 'بعد تحديد الشعبة، انقر خانة مضاءة للمعاينة ثم انقرها مرة ثانية للنقل.' : 'After selecting this section, click a highlighted empty slot to preview, then click it again to move.'}`}
    </div>
    <div class="tws-builder-panel">
      <div class="tws-builder-title">${IS_AR ? 'وضع القاعة' : 'Room assignment mode'}</div>
      <div id="twsRoomCandidates" class="tws-room-list"><div class="tws-fix-empty">${IS_AR ? 'جاري فحص القاعات...' : 'Checking rooms...'}</div></div>
    </div>
    <div class="tws-builder-panel">
      <div class="tws-builder-title">${IS_AR ? 'دليل الطلاب' : 'Student evidence'}</div>
      <div id="twsStudentEvidence" class="tws-student-evidence"><div class="tws-fix-empty">${IS_AR ? 'جاري تحميل الطلاب...' : 'Loading students...'}</div></div>
    </div>
    <div style="display:flex;gap:6px;margin-top:12px">
      <button class="tws-btn" id="twsSelOpen" style="flex:1">${IS_AR ? 'عرض التفاصيل' : 'Open drawer'}</button>
      ${splitViewOnly() ? '' : `<button class="tws-btn primary" id="twsSelRepair" style="flex:1">${IS_AR ? 'إصلاح' : 'Repair'}</button>`}
    </div>
  `;
  renderSelectionProgramme();
  // Wire the button — no inline onclick
  body.querySelector('#twsEnglishPattern')?.addEventListener('click', () => switchEnglishSplitPattern(p.id));
  body.querySelector('#twsSelTime')?.addEventListener('click', () => openSplitTimeDialog(p.id, () => $('twsSelTime')));
  const openBtn = body.querySelector('#twsSelOpen');
  if (openBtn) openBtn.addEventListener('click', () => openDrawer(located.paneIdx, p.id));
  const repairBtn = body.querySelector('#twsSelRepair');
  if (repairBtn) repairBtn.addEventListener('click', () => setRpanelTab('repair'));
  const guidedBtn = body.querySelector('#twsApplyGuidedFix');
  if (guidedBtn) guidedBtn.addEventListener('click', applyGuidedResolver);
  body.querySelectorAll('.tws-protect-btn[data-protect]').forEach(btn => {
    btn.addEventListener('click', async event => {
      const kind = btn.dataset.protect;
      if (kind === 'section') {
        await doToggleLock(p.id, located.paneIdx, event);
        return;
      }
      if (kind === 'instructor') toggleProtection('instructors', instructor);
      if (kind === 'room') toggleProtection('rooms', p.room);
      if (kind === 'time') toggleProtection('times', timeKey);
      RP.fixQueue.cache = {};
      RP.fixQueue.items = [];
      if (RP.open) renderRpanel();
      notify.success(IS_AR ? 'تم تحديث الحماية' : 'Protection updated');
    });
  });
  refreshSelectionBuilderPanels(body, p, pending);
}

function selectionConflictEvidenceHtml(issues) {
  if (!issues.length) {
    return `<div class="tws-conflict-evidence clean">
      <div class="tws-conflict-title">${IS_AR ? 'دليل التعارض' : 'Clash evidence'}<span>${IS_AR ? 'نظيف' : 'Clean'}</span></div>
      <div class="tws-conflict-empty">${IS_AR ? 'لا توجد تعارضات مسجلة لهذه الشعبة.' : 'No recorded clashes for this placement.'}</div>
    </div>`;
  }
  const rows = issues.map(issue => `<div class="tws-conflict-row ${esc(issue.tone || '')}">
    <span class="dot"></span>
    <div>
      <b>${esc(issue.kind)}</b>
      <strong>${safeHtml`${saidHtml(issue.title || '')}`}</strong>
      <em>${safeHtml`${saidHtml(issue.detail || '')}`}</em>
    </div>
  </div>`).join('');
  return `<div class="tws-conflict-evidence">
    <div class="tws-conflict-title">${IS_AR ? 'دليل التعارض' : 'Clash evidence'}<span>${issues.length}</span></div>
    ${rows}
  </div>`;
}

/* ── Left sidebar (required sections, drag-create) ───────────────── */
function toggleSidebar(force) {
  SB.open = (typeof force === 'boolean') ? force : !SB.open;
  const body = $('twsBody');
  body.classList.toggle('sb-open', SB.open);
  const btn = $('twsSidebarToggle');
  if (btn) btn.classList.toggle('primary', SB.open);
  if (SB.open) loadSidebarBudget();
}
/* The Add course / section dialog (timetable-course-editor.js), from
   "+ Course / section" or, on a course (`courseKey`), from the weekly-meetings
   line over the sidebar. */
function openSplitCourseEditor(courseKey = '') {
  const scenarioId = S.scenarioId;
  TimetableCourseEditor.open({
    scenarioId: S.scenarioId, published: splitReadOnly(), viewOnly: splitViewOnly() ? splitReadOnlyWords() : '',
    budget: SB.budget || [], arabic: IS_AR, courseKey,
    // The line is drawn again when a save changes what it says: the keyboard
    // goes back to the same course there, else to the sidebar's filter.
    returnFocus: () => TimetableCourseEditor.focusSummary($('twsMeetingSummary'), { key: courseKey, fallback: $('twsSectionSearch') }),
    // The editor says a refusal inside its modal dialog (a toast sits under
    // it), so only words meant for a person reach it, as classic's adapter
    // does: the server's own refusal, or this page's copy-in-progress words
    // (said before any request, so with no answer). A page that is not JSON
    // (a proxy's error, the login page after a session expired), a failed
    // request or a bare HTTP status give '', and the editor says its own.
    // The server's error goes with its words: its code says why a programme
    // default was not used, in the page's words.
    request: (url, opts, onError) => api(url, opts, onError && ((message, body) =>
      onError(refusalSaid(body?.error?.message) || (body === undefined && COPY_ACTIVITY.pending ? message : ''), body?.error || null))),
    // A programme default gone or changed since the sidebar was read: it is
    // read again, and the dialog shows its course as read now (never another
    // scenario's rows).
    reread: async () => {
      await loadSidebarBudget();
      return S.scenarioId === scenarioId ? SB.budget || [] : null;
    },
    onSaved: async (_budget, change) => {
      await loadSidebarBudget();
      if (change?.action === 'meeting_pattern') {
        // The section being placed is of the course just saved: its targets
        // were read for its old weekly meetings, so it starts again from the
        // course's row as read now.
        if (S.createAssist.active && S.createAssist.payload?.course_key === change.course_key) restartCreateSectionAssist();
        // A weekly-meetings save is said on the dialog's own status line.
        return;
      }
      // An add names the weekly meetings its programmes gave it, when they did.
      notify.success(change?.message || (IS_AR ? 'تمت الإضافة. اختر الشعبة من قائمة الشعب المطلوبة لوضعها.' : 'Added. Choose the section from Required sections to place it.'));
    },
  });
}

/* The weekly-meetings line over the sidebar's courses: those whose programmes
   decided something for them, each opening the dialog on it, and "Use
   programme defaults (N)" (the course editor's renderMeetingSummary, from the
   budget rows). Hidden when no course has anything to say. Its "Use
   programme defaults" is off while it runs, while the page's own optimise or
   rebuild job runs, and on a published scenario; `drawnFor` is the scenario
   the line was last drawn for, which a click must still be on. */
const PROGRAMME_DEFAULTS = { running: false, drawnFor: null };
function renderSplitMeetingSummary() {
  const box = $('twsMeetingSummary');
  const editor = globalThis.TimetableCourseEditor;
  if (!box || typeof editor?.renderMeetingSummary !== 'function') return;
  // Only rows read for the scenario shown are drawn, and the line acts only
  // on the scenario they were read for.
  const drawn = Boolean(S.scenarioId) && SB.budgetFor === S.scenarioId;
  PROGRAMME_DEFAULTS.drawnFor = drawn ? SB.budgetFor : null;
  editor.renderMeetingSummary(box, drawn ? SB.budget || [] : [], {
    arabic: IS_AR, applyClass: 'tws-btn',
    disabled: PROGRAMME_DEFAULTS.running || COPY_ACTIVITY.optimising || splitReadOnly(),
    onOpen: courseKey => openSplitCourseEditor(courseKey),
    onApply: rows => applySplitProgrammeDefaults(rows),
    fallback: $('twsSectionSearch'),
  });
}

/* "Use programme defaults (N)": each course that differs from what its
   programmes agreed on is set, one after another, to what its programmes
   decide NOW: the server reads them for each save (POST
   …/budget/meeting-pattern/ with use_programme_default) and refuses one that
   is gone or no longer the value shown. The first refusal stops it and is
   said, with the course and why (the page's words for a programme default
   gone or changed, else the server's); the courses before it stay saved.
   Never run for a scenario other than the one the line was drawn for. The
   sidebar is read again either way, and a section being placed of a course
   that changed starts again from its row as read now, as after the
   dialog's own save. Placed sections a saved course left meeting the old
   way are named, as one course's own save names them, and make it a
   warning. */
async function applySplitProgrammeDefaults(rows) {
  if (PROGRAMME_DEFAULTS.running || COPY_ACTIVITY.optimising || !S.scenarioId) return;
  if (PROGRAMME_DEFAULTS.drawnFor !== S.scenarioId) return;
  const editor = globalThis.TimetableCourseEditor;
  const scenarioId = S.scenarioId;
  PROGRAMME_DEFAULTS.running = true;
  renderSplitMeetingSummary();
  let saved = 0;
  let stopped = null;
  const changed = new Set();
  const left = [];
  try {
    for (const row of rows) {
      let refusal = '';
      let error = null;
      const result = await api(`/ops/tw/scenarios/${scenarioId}/budget/meeting-pattern/`, {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(editor.programmeDefaultBody(row)),
      }, (message, body) => {
        refusal = refusalSaid(body?.error?.message) || (body === undefined && COPY_ACTIVITY.pending ? message : '');
        error = body?.error || null;
      });
      if (!result?.ok) { stopped = { row, refusal, error }; break; }
      saved++;
      changed.add(row.course_key);
      if (Array.isArray(result.mismatched_sections)) left.push(...result.mismatched_sections);
    }
  } finally {
    PROGRAMME_DEFAULTS.running = false;
    // On again, whatever scenario the sidebar shows now.
    renderSplitMeetingSummary();
  }
  if (S.scenarioId !== scenarioId) return;
  await loadSidebarBudget();
  if (S.createAssist.active && changed.has(S.createAssist.payload?.course_key)) restartCreateSectionAssist();
  const said = editor.programmeDefaultsWords({ saved, total: rows.length, stopped, left, arabic: IS_AR });
  if (stopped || left.length) notify.warning(said); else notify.success(said);
  // The button is gone, or was turned off under the keyboard while it ran.
  if (!document.activeElement || document.activeElement === document.body) {
    editor.focusSummary($('twsMeetingSummary'), { key: '', fallback: $('twsSectionSearch') });
  }
}

/* The sidebar's rows, read for the scenario shown. An answer that comes back
   after the page moved to (or started loading) another scenario is dropped:
   it is never drawn under, nor acted on for, the scenario chosen since. */
async function loadSidebarBudget() {
  if (!S.scenarioId) { renderSidebar(); return; }
  const scenarioId = S.scenarioId;
  const reads = SB.budgetReads;
  const data = await api(`/ops/tw/scenarios/${scenarioId}/budget/`);
  if (S.scenarioId !== scenarioId || SB.budgetReads !== reads) return;
  SB.budget = (data && data.budget) || [];
  SB.budgetFor = scenarioId;
  renderSidebar();
}
function renderSidebar() {
  renderSplitMeetingSummary();
  const body = $('twsSidebarBody');
  if (!body) return;
  if (!S.scenarioId) {
    body.innerHTML = `<div class="tws-empty-state"><span class="ic">ⓘ</span>${IS_AR ? 'اختر سيناريو أولاً' : 'Select a scenario first'}</div>`;
    return;
  }
  const q = (SB.search || S.search || '').trim().toUpperCase();
  const filtered = SB.budget
    .filter(itemMatchesPlanLens)
    .filter(b => budgetMatchesSplitSearch(b, q))
    .sort((a, b) => (b.remaining_sections || 0) - (a.remaining_sections || 0) || courseKeyOf(a).localeCompare(courseKeyOf(b)));
  if (!filtered.length) {
    body.innerHTML = `<div class="tws-empty-state"><span class="ic">—</span>${IS_AR ? 'لا توجد نتائج' : 'No matches'}</div>`;
    return;
  }
  body.innerHTML = filtered.map(b => {
    const used = b.used_sections || 0;
    const planned = b.planned_sections || 0;
    const remaining = b.remaining_sections != null ? b.remaining_sections : Math.max(0, planned - used);
    const exhausted = remaining <= 0;
    const key = courseKeyOf(b);
    // The weekly shape the scenario teaches the course in ("2 × 100 min"),
    // next to its credit hours; nothing for the credit hours' standard pattern.
    const shape = (IS_AR ? b.meeting_pattern_label_ar : b.meeting_pattern_label) || '';
    // And what its programmes decided, when it is news (it differs from
    // their default, or they differ), placed in full or not.
    const chip = globalThis.TimetableCourseEditor?.programmeChip?.(b, IS_AR) || '';
    const courseLens = courseLensForItem(b);
    const planBits = courseLens && courseLens.plans
      ? Object.entries(courseLens.plans).filter(([, count]) => Number(count) > 0).map(([plan, count]) => repairCode(`${planLensName(plan)} ${count}`)).join(' ')
      : '';
    // Store payload as an id; the real object lives in a side map so we
    // don't have to round-trip JSON through a double-quoted attribute,
    // which would mis-escape any single-quote character in the string.
    return `<div class="tws-sec-item${exhausted ? ' exhausted' : ''}" draggable="${exhausted || splitViewOnly() ? 'false' : 'true'}" data-key="${esc(key)}" data-code="${esc(b.course_code)}" data-used="${used}" title="${esc(b.department || b.course_code)} · ${esc(PAGE_WORDS.credits(b.credit_hours || 0))}">
      <div class="code">
        <span>${esc(b.course_code)}</span>
        <span class="count${exhausted ? ' exhausted' : ''}"><span class="used">${used}</span>/${planned}</span>
      </div>
      <div class="meta">
        <span>${esc(b.department || '')} · ${esc(PAGE_WORDS.term(b.programme_term || '?'))}</span>
      </div>
      <div class="meta">
        ${b.total_demand ? `<span class="dem">${b.total_demand} ${IS_AR ? 'طالب' : 'stu'}</span>` : ''}
        ${b.credit_hours ? `<span class="dem">${esc(PAGE_WORDS.credits(b.credit_hours))}</span>` : ''}${shape ? `<span class="dem">${esc(shape)}</span>` : ''}${chip ? `<span class="dem">${esc(chip)}</span>` : ''}
        ${b.max_per_section ? `<span class="dem">${IS_AR ? 'حد' : 'cap'} ${b.max_per_section}</span>` : ''}
      </div>
      ${planBits ? `<div class="meta plan-line">${safeHtml`${saidHtml(planBits)}`}${esc(courseLens.shared_overflow ? (IS_AR ? ' | العدد الزائد مشترك' : ' | shared overflow') : '')}</div>` : ''}
    </div>`;
  }).join('');
  // Wire drag sources — look up the budget row by code + used count at
  // dragstart time so we always send fresh data even after budget updates.
  body.querySelectorAll('.tws-sec-item[draggable="true"]').forEach(el => {
    el.addEventListener('click', () => {
      const key = el.dataset.key || el.dataset.code;
      const b = SB.budget.find(x => courseKeyOf(x) === key);
      if (!b) return;
      beginCreateSectionAssist(createPayloadFromBudgetRow(b));
    });
    el.addEventListener('dragstart', (e) => {
      const key = el.dataset.key || el.dataset.code;
      const b = SB.budget.find(x => courseKeyOf(x) === key) || {};
      const payload = createPayloadFromBudgetRow(b, parseInt(el.dataset.used || '0', 10));
      try {
        e.dataTransfer.setData('text/plain', JSON.stringify(payload));
        e.dataTransfer.effectAllowed = 'copy';
      } catch {}
    });
  });
}

/* ── Shared modal primitive ──────────────────────────────────────── */
// openModal({ title, sub, body, width, buttons: [{label, variant, onClick}], onClose })
// buttons: variant in { 'primary', '' (default) }. onClick can return false to keep modal open.
let _modalOpen = false;
let _modalLastFocus = null;
function openModal(opts) {
  const modal = $('twsModal');
  const backdrop = $('twsModalBackdrop');
  _modalLastFocus = document.activeElement instanceof HTMLElement ? document.activeElement : null;
  modal.hidden = false;
  backdrop.hidden = false;
  modal.setAttribute('aria-hidden', 'false');
  backdrop.setAttribute('aria-hidden', 'false');
  $('twsModalTitle').textContent = opts.title || '';
  $('twsModalSub').textContent = opts.sub || '';
  const bodyEl = $('twsModalBody');
  if (typeof opts.body === 'string') bodyEl.innerHTML = opts.body;
  else { bodyEl.innerHTML = ''; if (opts.body) bodyEl.appendChild(opts.body); }
  // Width class
  modal.classList.remove('wide', 'xwide');
  if (opts.width === 'wide') modal.classList.add('wide');
  else if (opts.width === 'xwide') modal.classList.add('xwide');
  // Buttons
  const footer = $('twsModalFooter');
  footer.innerHTML = '';
  (opts.buttons || []).forEach(b => {
    const btn = document.createElement('button');
    btn.type = 'button';
    btn.textContent = b.label;
    if (b.variant === 'primary') btn.classList.add('primary');
    if (b.id) btn.id = b.id;
    btn.addEventListener('click', async (e) => {
      e.preventDefault();
      e.stopPropagation();
      const res = b.onClick ? await b.onClick(modal) : undefined;
      if (res !== false) closeModal();
    });
    footer.appendChild(btn);
  });
  modal.classList.add('open');
  backdrop.classList.add('open');
  _modalOpen = true;
  _modalOnClose = opts.onClose || null;
  // Focus the first actionable control; confirmation dialogs often only have footer buttons.
  setTimeout(() => {
    const target = bodyEl.querySelector('input, select, textarea, button')
      || footer.querySelector('button')
      || $('twsModalClose');
    target?.focus();
  }, 40);
}
let _modalOnClose = null;
function closeModal() {
  const modal = $('twsModal');
  const backdrop = $('twsModalBackdrop');
  modal.classList.remove('open');
  backdrop.classList.remove('open');
  modal.setAttribute('aria-hidden', 'true');
  backdrop.setAttribute('aria-hidden', 'true');
  modal.hidden = true;
  backdrop.hidden = true;
  _modalOpen = false;
  if (_modalOnClose) { try { _modalOnClose(); } catch {} _modalOnClose = null; }
  const focusTarget = _modalLastFocus;
  _modalLastFocus = null;
  if (focusTarget && document.contains(focusTarget)) {
    setTimeout(() => focusTarget.focus?.(), 0);
  }
  syncCopyScenarioControl();
}

function splitCopyReturnUrl() {
  if (!COPY_ACTIVITY.copiedScenarioId || String(COPY_ACTIVITY.copiedScenarioId) !== String(S.scenarioId)) return null;
  const params = new URLSearchParams({ scenario: String(S.scenarioId) });
  const boardId = S.panes[0]?.boardId;
  if (boardId && S.boards.some(board => String(board.id) === String(boardId))) params.set('board', String(boardId));
  return `/timetable-workspace/?${params}`;
}
function leaveSplitWorkspace() {
  const copyReturnUrl = splitCopyReturnUrl();
  if (copyReturnUrl) { window.location.href = copyReturnUrl; return; }
  if (window.history.length > 1) window.history.back();
  else window.location.href = '/timetable-workspace/';
}

function confirmCloseSplitWorkspace() {
  if (_modalOpen) return;
  closeOpenDetailsMenus();
  openModal({
    title: IS_AR ? 'إغلاق مساحة المقارنة؟' : 'Close split compare?',
    sub: IS_AR ? 'ستغادر هذه الشاشة.' : 'You will leave this split workspace.',
    body: `<div class="hint">${IS_AR ? 'هل أنت متأكد أنك تريد إغلاق هذه النافذة؟' : 'Are you sure you want to close this window?'}</div>`,
    buttons: [
      { label: IS_AR ? 'لا' : 'No' },
      { label: IS_AR ? 'نعم، إغلاق' : 'Yes, close', variant: 'primary', onClick: leaveSplitWorkspace },
    ],
  });
}

/* ── Generate Scenario (inline) ──────────────────────────────────── */
async function openGenerateModal() {
  // With roles, only the person's own programmes and sides are accepted: say them.
  const access = globalThis.TimetableAccess?.asksForArea() ? globalThis.TimetableAccess : null;
  const codes = access ? access.programmes() : [];
  const sides = access ? access.sides() : [];
  const sectionHint = access
    ? (IS_AR ? `برامجك: ${codes.join('، ')}. الشعبة: ${sides.join(' أو ')}.` : `Your programmes: ${codes.join(', ')}. Section: ${sides.join(' or ')}.`)
    : (IS_AR ? 'يمكن تحديد عدة برامج بفصلها بفاصلة (مثال: AI,DS)' : 'Multiple programs may be comma-separated (e.g. AI,DS). Leave section blank for all sections.');
  const body = `
    <div class="tws-form-grid">
      <div><label for="twsGenYear">${IS_AR ? 'السنة' : 'Year'}</label>
        <input id="twsGenYear" type="text" inputmode="numeric" value="${DEFAULT_YEAR || '1448'}"></div>
      <div><label for="twsGenSem">${IS_AR ? 'فصل' : 'Sem'}</label>
        <input id="twsGenSem" type="text" inputmode="numeric" value="${DEFAULT_TERM || '1'}"></div>
      <div style="grid-column:span 2"><label for="twsGenProgram">${IS_AR ? 'البرنامج' : 'Program'} (AI, DS, COE…)</label>
        <input id="twsGenProgram" type="text" placeholder="AI,DS" value="${codes.length === 1 ? esc(codes[0]) : ''}" autocapitalize="characters"></div>
      <div><label for="twsGenSection">${IS_AR ? 'شعبة' : 'Section'}</label>
        <input id="twsGenSection" type="text" placeholder="M" value="${sides.length === 1 ? esc(sides[0]) : ''}" autocapitalize="characters"></div>
      <div class="full"><label for="twsGenEngine">${IS_AR ? 'المحرك' : 'Engine'}</label>
        <select id="twsGenEngine">
          <option value="classic">${IS_AR ? 'المولد الحالي · مقارنة 7 استراتيجيات' : 'Classic · portfolio of 7 strategies'}</option>
          <option value="scheduler">${IS_AR ? 'محرك الجدولة · مقارنة عدة محاولات' : 'Scheduler · multiple-run portfolio'}</option>
        </select></div>
      <div class="full"><label for="twsGenStrategy">${IS_AR ? 'المقارنة' : 'Portfolio'}</label>
        <select id="twsGenStrategy">
          <option value="compact">${IS_AR ? 'المولد الحالي: مقارنة 7 استراتيجيات' : 'Classic: compare 7 strategies'}</option>
        </select></div>
      <div class="hint">${esc(sectionHint)}</div>
      <div id="twsGenStatus" class="full" style="color:var(--t4);font-size:var(--text-xs);min-height:16px"></div>
    </div>
  `;
  openModal({
    title: IS_AR ? 'توليد سيناريو جديد' : 'Generate new scenario',
    sub: IS_AR ? 'سيُنشئ السيناريو مع اللوحات وتصنيف الطلاب' : 'Creates scenario, boards and student classification',
    body,
    width: 'wide',
    buttons: [
      { label: IS_AR ? 'إلغاء' : 'Cancel' },
      { label: IS_AR ? 'توليد' : 'Generate', variant: 'primary', id: 'twsGenSubmit', onClick: async (modal) => {
        const year = parseInt(document.getElementById('twsGenYear').value.trim());
        const semester = parseInt(document.getElementById('twsGenSem').value.trim());
        const program = document.getElementById('twsGenProgram').value.trim().toUpperCase();
        const section = (document.getElementById('twsGenSection').value.trim().toUpperCase() || null);
        const strategy = document.getElementById('twsGenStrategy').value;
        const engine = document.getElementById('twsGenEngine').value;
        if (!year || !semester || !program) {
          notify.error(IS_AR ? 'أدخل السنة، الفصل، والبرنامج' : 'Enter year, semester, and program');
          return false;
        }
        const statusEl = document.getElementById('twsGenStatus');
        const submitBtn = document.getElementById('twsGenSubmit');
        submitBtn.disabled = true;
        statusEl.textContent = IS_AR ? 'جاري التوليد…' : 'Generating…';
        let generateError = null;
        const data = await api('/ops/tw/generate-workspace/', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ year, semester, program, section, strategy, engine, defer_build: true }),
        }, message => { generateError = message; });
        if (!data) {
          submitBtn.disabled = false;
          statusEl.textContent = generateError || (IS_AR ? 'فشل' : 'Failed');
          if (generateError) notify.error(generateError);
          return false;
        }
        let buildResult = null;
        if (data.build_job_id) {
          const building = IS_AR ? 'جاري بناء الجدول ومقارنة المرشحين…' : 'Building timetable and comparing candidates…';
          const job = await pollPlannerJob(data.build_job_id, (progress, ms) => {
            statusEl.textContent = `${building} ${PAGE_WORDS.seconds(Math.round(ms / 1000))}${progress.last_stage_seen ? ` · ${serverSaid(progress.last_stage_seen)}` : ''}`;
          });
          submitBtn.disabled = false;
          if (job.status !== 'succeeded') {
            statusEl.textContent = [serverSaid(job.error_message || job.status), runSeedText({ seed: job.seed ?? data.seed })].filter(Boolean).join(' · ');
            notify.error(statusEl.textContent);
            return false;
          }
          const report = await api(`/planner-jobs/${data.build_job_id}/result/`);
          buildResult = report?.result;
        } else {
          submitBtn.disabled = false;
          buildResult = data.build_summary || null;
        }
        const ss = data.student_summary || {};
        if (data.build_job_id || buildResult) notify.success(IS_AR
          ? `تم التوليد والبناء — ${data.boards.length} لوحة · ${ss.classified || 0} طالب`
          : `Generated + built — ${data.boards.length} boards · ${ss.classified || 0} students`);
        // Refresh scenarios list and jump to the new scenario
        await loadScenarios(String(data.scenario.id));
        const sel = $('twsScenario');
        sel.value = String(data.scenario.id);
        await onScenarioChange();
        if (!data.build_job_id && !buildResult) {
          notify.warning(IS_AR ? 'أُنشئ السيناريو؛ لم يبدأ البناء. استخدم إعادة البناء الكاملة.' : 'Scenario created; build did not start. Use Full rebuild.');
          return;
        }
        if (engine === 'scheduler') {
            openModal({
              title: IS_AR ? 'نتائج التوليد' : 'Generate results',
              body: `<div style="line-height:1.8">${esc(schedulerOutcomeText(buildResult || {}))}</div>`,
              buttons: [{ label: IS_AR ? 'إغلاق' : 'Close' }],
            });
            (buildResult?.warnings || []).forEach(warning => notify.warning(serverSaid(warning)));
            return false; // Keep the newly opened results modal visible.
        } else if (buildResult?.final_score) {
          showOptimiseResults(buildResult, 'full');
          return false;
        }
      } },
    ],
  });
}

/* ── Copy the loaded scenario, without generation ── */
function copyScenarioSuggestedName(name) {
  let suggestion = '';
  for (const character of `${name} ${IS_AR ? '(نسخة)' : '(copy)'}`) {
    // Keep whole code points within the input's UTF-16 maxlength.
    if (suggestion.length + character.length > 200) break;
    suggestion += character;
  }
  return suggestion;
}
function openCopyScenarioModal() {
  if (!splitCanCopyScenario() || _modalOpen) return;
  const sourceId = S.scenarioId;
  const sourceBoardIds = new Set(S.boards.map(board => String(board.id)));
  const defaultName = copyScenarioSuggestedName(S.scenarioMeta.name);
  const modal = $('twsModal');
  const onKey = event => {
    if (event.key === 'Enter' && event.target.id === 'twsCopyName') {
      event.preventDefault(); $('twsCopySubmit')?.click();
    } else if (event.key === 'Tab') {
      const controls = Array.from(modal.querySelectorAll('button:not([disabled]), input:not([disabled])'));
      const first = controls[0], last = controls[controls.length - 1];
      if (event.shiftKey && document.activeElement === first) { event.preventDefault(); last?.focus(); }
      else if (!event.shiftKey && document.activeElement === last) { event.preventDefault(); first?.focus(); }
    }
  };
  openModal({
    title: IS_AR ? 'نسخ السيناريو' : 'Copy scenario',
    body: `<p>${IS_AR ? 'إنشاء مسودة مستقلة تحفظ الجدول والقاعات والأقفال والطلاب والإعدادات. يبقى السيناريو الأصلي كما هو.' : 'Create an independent draft with the timetable, rooms, locks, students and settings. The original scenario stays unchanged.'}</p>
      <label for="twsCopyName">${IS_AR ? 'اسم النسخة (اختياري)' : 'Copy name (optional)'}</label>
      <input id="twsCopyName" type="text" maxlength="200" value="${esc(defaultName)}" autocomplete="off">
      <div id="twsCopyStatus" role="status" aria-live="polite"></div>`,
    buttons: [
      { label: IS_AR ? 'إلغاء' : 'Cancel' },
      { label: IS_AR ? 'إنشاء نسخة' : 'Create copy', variant: 'primary', id: 'twsCopySubmit', onClick: async () => {
        if (!splitCanCopyScenario() || S.scenarioId !== sourceId) return false;
        const token = {};
        COPY_ACTIVITY.pending = token;
        const submit = $('twsCopySubmit');
        const input = $('twsCopyName');
        const status = $('twsCopyStatus');
        const selector = $('twsScenario');
        submit.disabled = true; input.disabled = true; selector.disabled = true;
        syncCopyScenarioControl();
        status.textContent = IS_AR ? 'جاري النسخ…' : 'Copying…';
        let copied = null;
        try {
          const name = input.value.trim();
          const data = await api(`/ops/tw/scenarios/${sourceId}/copy/`, {
            method: 'POST', headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(name && name !== defaultName ? { name } : {}), _copyToken: token,
          }, message => { status.textContent = message; notify.error(message); });
          if (!data?.scenario) return false;
          copied = data.scenario;
          COPY_ACTIVITY.copiedScenarioId = copied.id;
          const option = document.createElement('option');
          option.value = copied.id; option.textContent = `${copied.name} (${serverSaid(copied.status)})`;
          selector.appendChild(option);
          S.scenarios.push(copied);
          selector.value = String(copied.id);
          const loaded = await onScenarioChange(token);
          const expectedIds = Array.isArray(data.boards) ? data.boards.map(board => String(board.id)).sort() : null;
          const actualIds = S.boards.map(board => String(board.id)).sort();
          if (!loaded || String(S.scenarioId) !== String(copied.id) || !expectedIds
              || expectedIds.some(id => sourceBoardIds.has(id)) || JSON.stringify(actualIds) !== JSON.stringify(expectedIds)) throw new Error('Copy load failed');
          notify.success(IS_AR ? 'تم إنشاء النسخة وفتحها' : 'Copy created and opened');
        } catch (error) {
          if (copied) {
            selector.value = '';
            clearLoadedSplitScenario();
            notify.warning(IS_AR ? `حُفظت النسخة «${copied.name}» (رقم ${copied.id}). تعذر فتحها؛ اخترها من قائمة السيناريوهات.` : `Copy “${copied.name}” (ID ${copied.id}) was saved but could not be opened. Select it from the scenario list.`);
          }
          else { status.textContent = serverSaid(error.message); notify.error(serverSaid(error.message)); return false; }
        } finally {
          COPY_ACTIVITY.pending = null;
          submit.disabled = false; input.disabled = false; selector.disabled = false;
          syncCopyScenarioControl();
        }
      } },
    ],
    onClose: () => modal.removeEventListener('keydown', onKey),
  });
  modal.addEventListener('keydown', onKey);
}

/* ── New empty scenario + New board ──────────────────────────────── */
async function openNewScenarioModal() {
  const body = `
    <div class="tws-form-grid">
      <div><label for="twsSNYear">${IS_AR ? 'السنة' : 'Year'}</label>
        <input id="twsSNYear" type="text" inputmode="numeric" value="${DEFAULT_YEAR || '1448'}"></div>
      <div><label for="twsSNSem">${IS_AR ? 'فصل' : 'Sem'}</label>
        <input id="twsSNSem" type="text" inputmode="numeric" value="${DEFAULT_TERM || '1'}"></div>
      <div class="full"><label for="twsSNName">${IS_AR ? 'الاسم' : 'Name'}</label>
        <input id="twsSNName" type="text" placeholder="${IS_AR ? 'مثال: سيناريو أ' : 'e.g. Scenario A'}"></div>
      ${globalThis.TimetableAccess?.asksForArea() ? '<div class="full" id="twsSNArea"></div>' : ''}
      <div class="hint">${IS_AR ? 'يُنشئ سيناريو فارغ بدون أي لوحات. أضف لوحات بعد الإنشاء.' : 'Creates an empty scenario with no boards. Add boards after creation.'}</div>
    </div>
  `;
  openModal({
    title: IS_AR ? 'سيناريو فارغ' : 'Empty scenario',
    body, width: 'wide',
    buttons: [
      { label: IS_AR ? 'إلغاء' : 'Cancel' },
      { label: IS_AR ? 'إنشاء' : 'Create', variant: 'primary', onClick: async () => {
        const year = parseInt(document.getElementById('twsSNYear').value.trim());
        const term = parseInt(document.getElementById('twsSNSem').value.trim());
        const raw = (document.getElementById('twsSNName').value || '').trim();
        const name = raw || `Scenario ${new Date().toISOString().slice(0, 10)}`;
        if (!year || !term) { notify.error(IS_AR ? 'أدخل السنة والفصل' : 'Enter year and semester'); return false; }
        const access = globalThis.TimetableAccess;
        const area = access?.asksForArea() ? access.areaValues('twsSN') : {};
        if (access?.asksForArea() && !area.program) { notify.error(access.chooseProgramme()); return false; }
        const data = await api('/ops/tw/scenarios/create/', {
          method: 'POST', headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ academic_year: year, term, name, ...area }),
        });
        if (!data) return false;
        notify.success(IS_AR ? 'تم الإنشاء' : 'Scenario created');
        await loadScenarios(String(data.scenario.id));
        $('twsScenario').value = String(data.scenario.id);
        await onScenarioChange();
      } },
    ],
  });
  const access = globalThis.TimetableAccess;
  if (access?.asksForArea()) access.drawArea(document.getElementById('twsSNArea'), 'twsSN');
}

globalThis.TimetableAccess?.applyTo({
  make: ['twsGenerate', 'twsNewScenario'], electives: ['twsElectives'],
});
async function openNewBoardModal() {
  if (!S.scenarioId) { notify.error(IS_AR ? 'اختر سيناريو أولاً' : 'Select a scenario first'); return; }
  const body = `
    <div class="tws-form-grid">
      <div class="full"><label for="twsBLabel">${IS_AR ? 'اسم اللوحة' : 'Board label'}</label>
        <input id="twsBLabel" type="text" placeholder="${IS_AR ? 'مثال: المستوى 5، المجموعة ب' : 'Term 5 Group B'}"></div>
      <div><label for="twsBTerm">${IS_AR ? 'المستوى' : 'Nominal term'}</label>
        <input id="twsBTerm" type="text" inputmode="numeric" placeholder="5"></div>
      <div style="grid-column:span 4"><label for="twsBNotes">${IS_AR ? 'ملاحظات' : 'Notes'}</label>
        <input id="twsBNotes" type="text" placeholder=""></div>
      <div class="hint">${IS_AR ? 'تُنشأ اللوحة فارغة. اسحب أو استخدم التوليد لملئها.' : 'Board starts empty — drag placements or re-run Generate to populate.'}</div>
    </div>
  `;
  openModal({
    title: IS_AR ? 'لوحة جديدة' : 'New board',
    sub: S.scenarioMeta ? S.scenarioMeta.name : '',
    body, width: 'wide',
    buttons: [
      { label: IS_AR ? 'إلغاء' : 'Cancel' },
      { label: IS_AR ? 'إنشاء' : 'Create', variant: 'primary', onClick: async () => {
        const label = (document.getElementById('twsBLabel').value || '').trim();
        if (!label) { notify.error(IS_AR ? 'أدخل اسم اللوحة' : 'Enter a board label'); return false; }
        const nominal = parseInt(document.getElementById('twsBTerm').value.trim()) || null;
        const notes = (document.getElementById('twsBNotes').value || '').trim();
        const payload = { scenario_id: S.scenarioId, label };
        if (nominal) payload.nominal_term = nominal;
        if (notes) payload.notes = notes;
        const data = await api('/ops/tw/boards/create/', {
          method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(payload),
        });
        if (!data) return false;
        notify.success(IS_AR ? 'تمت إضافة اللوحة' : 'Board added');
        // Refresh boards + slot bar; don't reload panes unless this is the first board.
        const bdata = await api(`/ops/tw/boards/?scenario_id=${S.scenarioId}`);
        if (bdata && bdata.boards) {
          S.boards = bdata.boards;
          renderSlotBar();
          updateAggregateMetrics();
        }
      } },
    ],
  });
}

/* ── Slot editor ─────────────────────────────────────────────────── */
function openSlotEditorModal() {
  if (!S.scenarioId || !S.scenarioMeta) { notify.error(IS_AR ? 'اختر سيناريو أولاً' : 'Select a scenario first'); return; }
  if (splitReadOnly()) { notify.error(splitReadOnlyWords()); return; }
  const SC = window.TimetableSlotConfig;
  const lectureSlots = boardLectureSlots(S.scenarioMeta);
  const labSlots = boardLabSlots(S.scenarioMeta);
  const flagged = SC.flaggedColumnsText(labSlots) || SC.flaggedColumnsText(lectureSlots);

  const body = `
    <div class="tws-form-grid">
      <div class="full">
        <label for="twsSlotLect">${IS_AR ? '📚 فترات المحاضرات (75 دقيقة)' : '📚 Lecture slots (75 min)'}</label>
        <textarea id="twsSlotLect" rows="6" dir="ltr">${esc(SC.rowsToText(lectureSlots))}</textarea>
      </div>
      <div class="full">
        <label for="twsSlotLab">${IS_AR ? '🔬 فترات المعامل (100 دقيقة)' : '🔬 Lab slots (100 min)'}</label>
        <textarea id="twsSlotLab" rows="6" dir="ltr">${esc(SC.rowsToText(labSlots))}</textarea>
      </div>
      <div class="hint">${IS_AR ? 'كل سطر: الاسم [Tab] البداية [Tab] النهاية — مثال: <bdi dir="ltr">09:00-10:15[Tab]09:00[Tab]10:15</bdi>' : 'One per line: label [Tab] start [Tab] end — e.g. 09:00-10:15[Tab]09:00[Tab]10:15'}</div>
      ${flagged ? `<div class="hint">${esc(flagged)}</div>` : ''}
    </div>
  `;
  openModal({
    title: IS_AR ? 'تعديل الفترات الزمنية' : 'Edit time slots',
    sub: S.scenarioMeta.name,
    body, width: 'wide',
    buttons: [
      { label: IS_AR ? 'إلغاء' : 'Cancel' },
      { label: IS_AR ? 'حفظ' : 'Save', variant: 'primary', onClick: async () => {
        // Returning false keeps the editor open with the user's text.
        const lectures = SC.parseLines(document.getElementById('twsSlotLect').value);
        const labs = SC.parseLines(document.getElementById('twsSlotLab').value);
        if (lectures.rejected.length || labs.rejected.length) { notify.error(SC.rejectedText(lectures.rejected, labs.rejected)); return false; }
        const newLect = lectures.rows;
        const newLab = labs.rows;
        if (!newLect.length) { notify.error(IS_AR ? 'لم يتم تحليل أي فترة' : 'No valid lecture slots parsed'); return false; }
        const scenarioId = S.scenarioId;
        const data = await SC.save({
          send: async extra => {
            let error = null;
            const answer = await api(`/ops/tw/scenarios/${scenarioId}/slots/update/`, {
              method: 'POST', headers: { 'Content-Type': 'application/json' },
              body: JSON.stringify({ slot_config: newLect, lab_slot_config: newLab, ...extra }),
            }, (message, errorBody) => {
              const code = errorBody?.error?.code;
              if (code === 'SLOT_EDIT_NEEDS_CONFIRMATION' || code === 'VALIDATION_SLOTS') error = errorBody.error;
              else notify.error(message);
            });
            return { data: answer, error };
          },
          confirm: details => dlg.confirm({
            title: IS_AR ? 'تأكيد تغيير الأعمدة' : 'Confirm the column change',
            body: SC.confirmationHtml(withBoardNames(details)),
            kind: 'danger',
            confirmText: IS_AR ? 'حفظ على أي حال' : 'Save anyway',
          }),
          report: text => notify.error(text),
        });
        if (!data || S.scenarioId !== scenarioId) return false;
        S.scenarioMeta = data.scenario;
        notify.success(IS_AR
          ? `تم الحفظ — ${newLect.length} محاضرة · ${newLab.length} معمل`
          : `Saved — ${newLect.length} lecture + ${newLab.length} lab slots`);
        // Board data has its own copy of the columns; reload each pane
        for (let i = 0; i < paneCount(); i++) await loadAndRenderPane(i);
      } },
    ],
  });
}

/* ── Elective mapping ───────────────────────────────────────────── */
function openElectivesModal() {
  if (!S.scenarioMeta) { notify.error(IS_AR ? 'اختر سيناريو أولاً' : 'Select a scenario first'); return; }
  const year = S.scenarioMeta.academic_year;
  const term = S.scenarioMeta.term;
  const body = `
    <div class="tws-form-grid">
      <div><label for="twsElecYear">${IS_AR ? 'السنة' : 'Year'}</label>
        <input id="twsElecYear" type="text" inputmode="numeric" value="${year || ''}"></div>
      <div><label for="twsElecTerm">${IS_AR ? 'فصل' : 'Sem'}</label>
        <input id="twsElecTerm" type="text" inputmode="numeric" value="${term || ''}"></div>
      <div style="grid-column:span 3"><label for="twsElecProg">${IS_AR ? 'البرنامج' : 'Programme'}</label>
        <input id="twsElecProg" type="text" placeholder="AI" autocapitalize="characters"></div>
      <div class="hint">${IS_AR ? 'أدخل برنامج واحد (AI / DS / COE…). سيتم تحميل فتحات الاختيارية من خطة البرنامج.' : 'Enter a single programme (AI / DS / COE…). Elective placeholders are pulled from that programme plan.'}</div>
      <div class="full" id="twsElecList" style="margin-top:4px;max-height:50vh;overflow:auto"></div>
    </div>
  `;
  openModal({
    title: IS_AR ? 'ربط المقررات الاختيارية' : 'Map electives',
    sub: S.scenarioMeta.name,
    body, width: 'xwide',
    buttons: [
      { label: IS_AR ? 'تحميل' : 'Load', onClick: async () => {
        await loadElectivesInto(document.getElementById('twsElecList'));
        return false; // keep modal open
      } },
      { label: IS_AR ? 'إغلاق' : 'Close' },
      { label: IS_AR ? 'حفظ الربط' : 'Save mappings', variant: 'primary', onClick: async () => {
        const y = parseInt(document.getElementById('twsElecYear').value.trim());
        const t = parseInt(document.getElementById('twsElecTerm').value.trim());
        const prog = (document.getElementById('twsElecProg').value || '').trim().toUpperCase();
        if (!y || !t || !prog) { notify.error(IS_AR ? 'أدخل السنة والفصل والبرنامج' : 'Enter year, term, programme'); return false; }
        const list = document.getElementById('twsElecList');
        if (list.dataset.loadedScope !== JSON.stringify([y, t, prog])) {
          notify.error(IS_AR ? 'حمّل الربط لهذا البرنامج والفصل قبل الحفظ' : 'Load mappings for this programme and term before saving');
          return false;
        }
        const mappings = [];
        document.querySelectorAll('#twsElecList .elec-chk:checked').forEach(chk => {
          mappings.push({ placeholder_code: chk.dataset.ph, course_code: chk.dataset.code });
        });
        const data = await api('/ops/electives/mapping/set/', {
          method: 'POST', headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ academic_year: y, term: t, programme: prog, mappings }),
        }, message => notify.error(message));
        if (!data) return false;
        if (!data.ok) { notify.error(data.error ? serverSaid(data.error) : (IS_AR ? 'تعذّر حفظ الربط' : 'Mappings were not saved')); return false; }
        notify.success(IS_AR ? `تم حفظ ${data.total} ربط` : `${data.total} mappings saved`);
      } },
    ],
  });
  // Auto-load if programme defaults exist (first board's programme)
  const firstBoard = S.boards[0];
  if (firstBoard && firstBoard.program) {
    document.getElementById('twsElecProg').value = String(firstBoard.program).toUpperCase();
    loadElectivesInto(document.getElementById('twsElecList'));
  }
}
async function loadElectivesInto(listEl) {
  const y = parseInt(document.getElementById('twsElecYear').value.trim());
  const t = parseInt(document.getElementById('twsElecTerm').value.trim());
  const prog = (document.getElementById('twsElecProg').value || '').trim().toUpperCase();
  if (!y || !t || !prog) { notify.error(IS_AR ? 'أدخل السنة والفصل والبرنامج' : 'Enter year, term, programme'); return; }
  const requestId = String((Number(listEl.dataset.requestId) || 0) + 1);
  listEl.dataset.requestId = requestId;
  delete listEl.dataset.loadedScope;
  listEl.innerHTML = `<div class="tws-empty-state"><span class="ic">◌</span>${IS_AR ? 'جاري التحميل…' : 'Loading…'}</div>`;
  const [catData, mapData, phData] = await Promise.all([
    api(`/ops/electives/catalogue/?programme=${encodeURIComponent(prog)}`, { _quiet: true }),
    api(`/ops/electives/mapping/?academic_year=${encodeURIComponent(y)}&term=${encodeURIComponent(t)}&programme=${encodeURIComponent(prog)}`, { _quiet: true }),
    api(`/ops/electives/placeholders/?programme=${encodeURIComponent(prog)}`, { _quiet: true }),
  ]);
  if (!listEl.isConnected || listEl.dataset.requestId !== requestId) return;
  if (!catData || !mapData || !phData) {
    listEl.innerHTML = `<div class="tws-empty-state">${IS_AR ? 'تعذّر تحميل الربط. أعد المحاولة.' : 'Mappings could not be loaded. Try again.'}</div>`;
    return;
  }
  const catalogue = (catData && catData.items) || [];
  const currentMappings = (mapData && mapData.items) || [];
  const placeholders = (phData && phData.items) || [];
  const represented = new Set();
  const complete = currentMappings.every(mapping => {
    const pair = JSON.stringify([mapping.placeholder_code, mapping.course_code]);
    const visible = placeholders.some(slot => slot.course_code === mapping.placeholder_code)
      && catalogue.some(course => course.course_code === mapping.course_code && course.id === mapping.elective_id);
    if (!visible || represented.has(pair)) return false;
    represented.add(pair);
    return true;
  });
  if (!complete) {
    const message = IS_AR
      ? 'بعض الروابط المحفوظة لا يمكن عرضها. أصلح ملكية المقررات أو متطلبات الخطة أو الروابط المكررة قبل تعديل هذا النطاق.'
      : 'Some saved mappings cannot be displayed. Repair catalogue ownership, plan placeholders, or duplicate mappings before editing this scope.';
    listEl.innerHTML = `<div class="tws-empty-state">${esc(message)}</div>`;
    notify.error(message);
    return;
  }
  if (!catalogue.length) {
    listEl.innerHTML = `<div class="tws-empty-state"><span class="ic">—</span>${IS_AR ? 'لا يوجد كتالوج اختيارية' : 'No elective catalogue'}</div>`;
    return;
  }
  if (!placeholders.length) {
    listEl.innerHTML = `<div class="tws-empty-state"><span class="ic">—</span>${IS_AR ? 'لا يوجد فتحات اختيارية في الخطة' : 'No elective placeholders'}</div>`;
    return;
  }
  const mapLookup = {};
  currentMappings.forEach(m => {
    if (!mapLookup[m.placeholder_code]) mapLookup[m.placeholder_code] = new Set();
    mapLookup[m.placeholder_code].add(m.course_code);
  });
  // Catalogue and plan text are data: safeHtml escapes every value.
  listEl.innerHTML = placeholders.map(ph => {
    const selected = mapLookup[ph.course_code] || new Set();
    return safeHtml`<div style="padding:10px;margin-bottom:10px;border:1px solid var(--line);border-radius:8px;background:rgba(255,255,255,0.02)">
      <div style="font-weight:700;color:var(--text-brand);font-family:${PAGE_WORDS.mono};font-size:12px;margin-bottom:6px">
        ${ph.course_code}
        <span style="font-weight:400;color:var(--t4);font-size:var(--text-micro)">· ${PAGE_WORDS.term(ph.programme_term || '?')} · ${serverSaid(ph.type || 'Elective')} · ${IS_AR ? PAGE_WORDS.credits(ph.credit_hours || 3) : `${ph.credit_hours || 3}cr`}</span>
      </div>
      <div style="display:grid;grid-template-columns:repeat(auto-fill,minmax(260px,1fr));gap:4px 12px">
        ${catalogue.map(c => safeHtml`
          <label style="display:flex;gap:6px;align-items:center;font-size:var(--text-xs);cursor:pointer;padding:2px 0">
            <input type="checkbox" class="elec-chk" data-ph="${ph.course_code}" data-code="${c.course_code}"${selected.has(c.course_code) ? ' checked' : ''}>
            <span style="font-family:'JetBrains Mono',monospace;font-weight:700">${c.course_code}</span>
            <span style="color:var(--t3)">${c.course_name || ''}</span>
          </label>
        `)}
      </div>
    </div>`;
  }).join('');
  listEl.dataset.loadedScope = JSON.stringify([y, t, prog]);
}

/* ── Bottom panel (Demand · Resources) ── */
function toggleBpanel(force) {
  BP.open = (typeof force === 'boolean') ? force : !BP.open;
  const bp = $('twsBpanel');
  if (!bp) return;
  bp.classList.toggle('collapsed', !BP.open);
  if (BP.open) renderBpanel();
}
function setBpanelTab(tab) {
  BP.tab = tab;
  document.querySelectorAll('.tws-bpanel-tab').forEach(t => {
    t.classList.toggle('active', t.dataset.tab === tab);
  });
  // Opening a tab also opens the panel if closed
  if (!BP.open) toggleBpanel(true);
  else renderBpanel();
}
function renderBpanel() {
  const body = $('twsBpanelBody');
  const meta = $('twsBpanelMeta');
  if (!body) return;
  startTab(BP, body, meta);
  if (BP.tab === 'demand') renderBpanelDemand(body, meta);
  else if (BP.tab === 'resources') renderBpanelResources(body, meta);
}
function renderBpanelDemand(body, meta) {
  const boards = aggregateVisibleBoardsData();
  if (!boards.length) {
    body.innerHTML = `<div class="tws-empty-state"><span class="ic">ⓘ</span>${IS_AR ? 'لم يتم تحميل أي لوحة' : 'No boards loaded yet'}</div>`;
    if (meta) meta.textContent = '';
    return;
  }
  // Same scenario-token guard as the capacity tab to prevent stale writes.
  const token = S.scenarioId;
  const fetches = boards
    .filter(b => !RP.capacity[b.boardId])
    .map(b => api(`/ops/tw/boards/${b.boardId}/capacity/`).then(d => {
      if (d && S.scenarioId === token) RP.capacity[b.boardId] = d;
    }));
  if (!fetches.length) { _renderDemandNow(body, meta, boards); return; }
  Promise.all(fetches).then(() => {
    if (S.scenarioId === token && BP.open && BP.tab === 'demand') _renderDemandNow(body, meta, boards);
  });
}
function _renderDemandNow(body, meta, boards) {
  const { courses, totals } = aggregateCapacityCourses(boards);
  const totDemand = totals.demand;
  const totCap = totals.raw_capacity;
  const totDeficit = totals.deficit;
  if (!courses.length) {
    body.innerHTML = `<div class="tws-empty-state"><span class="ic">ⓘ</span>${IS_AR ? 'لا توجد بيانات' : 'No demand data'}</div>`;
    if (meta) meta.textContent = '';
    return;
  }
  let html = `<table>
    <thead><tr>
      <th>${IS_AR ? 'المقرر' : 'Course'}</th>
      <th>${IS_AR ? 'الطلب' : 'Demand'}</th>
      <th>${IS_AR ? 'السعة' : 'Raw cap'}</th>
      <th>${IS_AR ? 'الشعب' : 'Sections'}</th>
      <th>${IS_AR ? 'العجز' : 'Deficit'}</th>
    </tr></thead><tbody>`;
  courses.forEach(c => {
    const name = c.course_name && c.course_name !== c.course_code ? `<small>${esc(c.course_name)}</small>` : '';
    html += `<tr>
      <td class="code" title="${esc(c.course_key || c.course_code)}">${esc(c.course_code)}${name}</td>
      <td>${c.demand}</td>
      <td>${c.raw_capacity}</td>
      <td>${c.placed_sections}</td>
      <td${c.deficit > 0 ? ' class="deficit"' : ''}>${c.deficit > 0 ? esc(repairCode(`-${c.deficit}`)) : '0'}</td>
    </tr>`;
  });
  html += `</tbody><tfoot><tr>
    <td>${IS_AR ? 'الإجمالي' : 'Total'}</td>
    <td>${totDemand}</td>
    <td>${totCap}</td>
    <td>${courses.length}</td>
    <td${totDeficit > 0 ? ' class="deficit"' : ''}>${totDeficit > 0 ? esc(repairCode(`-${totDeficit}`)) : '0'}</td>
  </tr></tfoot></table>`;
  body.innerHTML = html;
  if (meta) meta.textContent = `${courses.length} ${IS_AR ? 'مقرر' : 'courses'} · ${boards.length} ${IS_AR ? 'لوحات' : 'boards'}`;
}
function renderBpanelResources(body, meta) {
  const boards = aggregateVisibleBoardsData();
  if (!boards.length) {
    body.innerHTML = `<div class="tws-empty-state"><span class="ic">ⓘ</span>${IS_AR ? 'لم يتم تحميل أي لوحة' : 'No boards loaded yet'}</div>`;
    if (meta) meta.textContent = '';
    return;
  }
  const iClashes = [];
  const rClashes = [];
  boards.forEach(b => {
    (b.conflicts.instructor_clashes || []).forEach(o => iClashes.push({ ...o, _boardLabel: b.boardLabel, _paneIdx: b.paneIdx }));
    (b.conflicts.room_clashes || []).forEach(o => rClashes.push({ ...o, _boardLabel: b.boardLabel, _paneIdx: b.paneIdx }));
  });
  if (!iClashes.length && !rClashes.length) {
    body.innerHTML = `<div class="tws-empty-state"><span class="ic">✓</span>${IS_AR ? 'لا توجد تعارضات موارد' : 'No resource conflicts'}</div>`;
    if (meta) meta.textContent = '';
    return;
  }
  let html = '';
  if (iClashes.length) {
    html += `<div class="section-head danger" style="margin-top:4px">${IS_AR ? 'تعارض مدرس' : 'Instructor clashes'}<span class="n">${iClashes.length}</span></div>`;
    html += `<table><thead><tr>
      <th>${IS_AR ? 'المدرس' : 'Instructor'}</th>
      <th>${IS_AR ? 'الشعب' : 'Sections'}</th>
      <th>${IS_AR ? 'اللوحة' : 'Board'}</th>
      <th>${IS_AR ? 'التفاصيل' : 'Detail'}</th>
    </tr></thead><tbody>`;
    iClashes.forEach(c => {
      html += `<tr data-ids='${JSON.stringify(c.ids || [])}'>
        <td class="code">${esc(c.instructor || '—')}</td>
        <td>${safeHtml`${saidHtml((c.sections || []).map(repairCode).join(PAGE_WORDS.comma))}`}</td>
        <td>${esc(c._boardLabel)} <span class="pane-badge">P${c._paneIdx + 1}</span></td>
        <td>${safeHtml`${saidHtml(serverSaid(c.detail || ''))}`}</td>
      </tr>`;
    });
    html += '</tbody></table>';
  }
  if (rClashes.length) {
    html += `<div class="section-head warn" style="margin-top:10px">${IS_AR ? 'تعارض قاعة' : 'Room clashes'}<span class="n">${rClashes.length}</span></div>`;
    html += `<table><thead><tr>
      <th>${IS_AR ? 'القاعة' : 'Room'}</th>
      <th>${IS_AR ? 'الشعب' : 'Sections'}</th>
      <th>${IS_AR ? 'اللوحة' : 'Board'}</th>
      <th>${IS_AR ? 'التفاصيل' : 'Detail'}</th>
    </tr></thead><tbody>`;
    rClashes.forEach(c => {
      html += `<tr data-ids='${JSON.stringify(c.ids || [])}'>
        <td class="code">${esc(c.room || '—')}</td>
        <td>${safeHtml`${saidHtml((c.sections || []).map(repairCode).join(PAGE_WORDS.comma))}`}</td>
        <td>${esc(c._boardLabel)} <span class="pane-badge">P${c._paneIdx + 1}</span></td>
        <td>${safeHtml`${saidHtml(serverSaid(c.detail || ''))}`}</td>
      </tr>`;
    });
    html += '</tbody></table>';
  }
  body.innerHTML = html;
  if (meta) meta.textContent = `${iClashes.length + rClashes.length} ${IS_AR ? 'تعارض' : 'clashes'}`;
  // Wire row clicks to highlight placements
  body.querySelectorAll('tr[data-ids]').forEach(row => {
    row.addEventListener('click', () => {
      try { highlightPlacements(JSON.parse(row.dataset.ids)); } catch {}
    });
    row.style.cursor = 'pointer';
  });
}

/* ── Section drawer ── */
const DRAWER = {
  placementId: null,
  paneIdx: null,
};

function openDrawer(paneIdx, placementId) {
  const located = findPlacement(placementId);
  if (!located) return;
  const p = located.placement;
  DRAWER.placementId = placementId;
  DRAWER.paneIdx = paneIdx;

  // Accent strip takes the pane's term colour (t0..t3) so the drawer
  // visually belongs to the same pane the placement sits in.
  const accent = $('twsDrawerAccent');
  const termVar = `--tws-c-t${paneIdx}`;
  accent.style.background = getComputedStyle(document.documentElement).getPropertyValue(termVar).trim() || 'var(--teal)';

  $('twsDrawerTitle').textContent = `${p.course_code} ${p.section || ''}`.trim();
  const board = S.boards.find(b => b.id === S.panes[paneIdx].boardId);
  $('twsDrawerSub').textContent = [SPLIT_MOVE_WORDS.evidence(board ? board.label : '—'), PAGE_WORDS.day(p.day), repairCode(`${p.start_time}–${p.end_time}`)].join(' · ');

  const conflicts = S.panes[paneIdx].boardData?.conflicts || {};
  const clashIds = new Set();
  (conflicts.overlaps || []).forEach(o => (o.ids || []).forEach(id => clashIds.add(id)));
  (conflicts.instructor_clashes || []).forEach(o => (o.ids || []).forEach(id => clashIds.add(id)));
  (conflicts.room_clashes || []).forEach(o => (o.ids || []).forEach(id => clashIds.add(id)));

  const statusPill = p.is_locked
    ? `<span class="pill locked">🔒 ${IS_AR ? 'مقفلة' : 'Locked'}</span>`
    : clashIds.has(p.id)
      ? `<span class="pill clash">⚠ ${IS_AR ? 'تعارض' : 'Conflict'}</span>`
      : `<span class="pill ok">● ${IS_AR ? 'سليمة' : 'Clean'}</span>`;

  // With one teacher per section the Instructors field above names the
  // section's teacher; a meeting row can carry a stale name (or, for an
  // unknown section, one never shown), so the rows name no one then.
  const meetingTeacher = m => (hasSectionTeacher(p) ? '' : safeHtml` · ${m.instructor || '—'}`);
  // As the board has them while it has them all: the section's own list learns
  // of a move or a new time only at the next optimiser run.
  const listed = p.meetings || [];
  const placed = (S.panes[paneIdx].boardData?.placements || []).filter(row => row.term_section_id === p.term_section_id)
    .sort((a, b) => DAYS.indexOf(a.day) - DAYS.indexOf(b.day) || toMinutes(a.start_time) - toMinutes(b.start_time))
    .map(row => ({ ...row, instructor: listed.find(m => m.day === row.day)?.instructor ?? placementInstructor(row) }));
  const meetings = (placed.length >= listed.length ? placed : listed).map(m =>
    `<div class="meeting-row"><span class="d">${esc(PAGE_WORDS.day(m.day))}</span><span class="t">${esc(m.start_time)}–${esc(m.end_time)}</span><span class="r">${esc(globalThis.TimetableMeetingPolicy?.isEnglish(p) ? TimetableMeetingPolicy.roomLabel(p, IS_AR) : roomSaid(m.room) || '—')}${safeHtml`${meetingTeacher(m)}`}</span></div>`
  ).join('') || '<div class="meeting-row"><span class="r">—</span></div>';

  $('twsDrawerBody').innerHTML = `
    <div class="field"><span class="label">${IS_AR ? 'المقرر' : 'Course'}</span><span class="value mono">${esc(p.course_code)}</span></div>
    <div class="field"><span class="label">${IS_AR ? 'الاسم' : 'Name'}</span><span class="value">${esc(p.course_name || '—')}</span></div>
    <div class="field"><span class="label">${IS_AR ? 'الشعبة' : 'Section'}</span><span class="value mono">${esc(p.section || '—')}</span></div>
    ${planLensDetailsFieldsHtml(p, 'field')}
    ${programmeMarkHostHtml(p, PM_VIEWS.drawer)}
    <div class="field"><span class="label">${IS_AR ? 'اليوم' : 'Day'}</span><span class="value mono">${esc(PAGE_WORDS.day(p.day))}</span></div>
    <div class="field"><span class="label">${IS_AR ? 'الوقت' : 'Time'}</span><span class="value mono">${esc(p.start_time)}–${esc(p.end_time)}</span></div>
    ${safeHtml`${splitTimeHtml(p, 'twsDrawerTime')}`}
    <div class="field"><span class="label">${IS_AR ? 'القاعة' : 'Room'}</span><span class="value mono">${esc(roomSaid(globalThis.TimetableMeetingPolicy?.roomLabel(p, IS_AR) || p.room || '—'))}</span></div>
    <div class="field"><span class="label">${IS_AR ? 'المدرسون' : 'Instructors'}</span><span class="value" id="twsDrawerInstrChips"></span></div>
    ${splitReadOnly() || hasSectionTeacher(p) ? '' : `
    <div class="tws-drawer-instr-edit">
      <input id="twsDrawerInstrInput" list="twsDrawerInstrList" autocomplete="off" placeholder="${IS_AR ? 'أضف مدرساً بالاسم…' : 'Add instructor by name…'}">
      <datalist id="twsDrawerInstrList"></datalist>
      <button class="tws-btn" id="twsDrawerInstrAdd" type="button">${IS_AR ? 'إضافة' : 'Add'}</button>
    </div>`}
    <div class="field"><span class="label">${IS_AR ? 'السعة' : 'Capacity'}</span><span class="value mono">${esc(String(splitSeatLimit(p) || '—'))}</span></div>
    <div class="field"><span class="label">${IS_AR ? 'المسجلون' : 'Registered'}</span><span class="value mono">${p.registered_count || '—'}</span></div>
    <div class="field"><span class="label">${IS_AR ? 'الحالة' : 'Status'}</span><span class="value">${statusPill}</span></div>
    <div class="section-title">${IS_AR ? 'جميع اللقاءات' : 'All meetings'}</div>
    ${globalThis.TimetableMeetingPolicy?.isEnglish(p) ? `<div class="tw-pattern-label">${esc(TimetableMeetingPolicy.label(p, IS_AR))} · ${esc(PAGE_WORDS.englishDays())}</div>${splitViewOnly() ? '' : `<button type="button" class="tw-pattern-action" id="twsDrawerEnglishPattern">${IS_AR ? 'تغيير نمط الشعبة' : 'Change section pattern'}</button>`}` : ''}
    ${meetings}
  `;

  renderDrawerProgramme();
  // Instructor editor — links are the source of truth; the backend writes the
  $('twsDrawerEnglishPattern')?.addEventListener('click', () => switchEnglishSplitPattern(p.id));
  $('twsDrawerTime')?.addEventListener('click', () => openSplitTimeDialog(p.id, () => $('twsDrawerTime')));
  // primary name through to the meeting rows so clash badges recompute on reload.
  drawerRenderInstructorChips(p);
  if (!splitReadOnly() && !hasSectionTeacher(p)) {
    drawerLoadInstructorOptions();
    const instrAdd = $('twsDrawerInstrAdd');
    const instrInput = $('twsDrawerInstrInput');
    if (instrAdd) instrAdd.addEventListener('click', () => drawerAddInstructor(p));
    if (instrInput) instrInput.addEventListener('keydown', (e) => {
      if (e.key === 'Enter') { e.preventDefault(); drawerAddInstructor(p); }
    });
  }

  // Lock-button label mirrors current state (only update the label span)
  const lockBtn = $('twsDrawerLock');
  lockBtn.dataset.lockPlacementId = String(p.id);
  syncPlacementLockControls(p.id);
  $('twsDrawerRemove').disabled = splitViewOnly();
  const lockLbl = lockBtn.querySelector('.lbl');
  if (lockLbl) {
    lockLbl.textContent = p.is_locked
      ? (IS_AR ? 'فتح القفل' : 'Unlock')
      : (IS_AR ? 'قفل' : 'Lock');
  }

  $('twsDrawer').classList.add('open');
  $('twsDrawer').setAttribute('aria-hidden', 'false');
  $('twsDrawer').removeAttribute('inert');
  $('twsDrawerBackdrop').classList.add('open');
}

function closeDrawer() {
  DRAWER.placementId = null;
  DRAWER.paneIdx = null;
  $('twsDrawer').classList.remove('open');
  $('twsDrawer').setAttribute('aria-hidden', 'true');
  $('twsDrawer').setAttribute('inert', '');
  $('twsDrawerBackdrop').classList.remove('open');
}

/* ── "Mainly for programme" (section programme marks) ──
 * The server adds `preferred_programme` (and `preferred_programme_editable`)
 * to a placement only with the feature on; without the key nothing here
 * renders. The seated mix comes from the plan lens already loaded (a heavy
 * preview on the server's lane), so opening the drawer or selecting a section
 * sends no request; a save posts once and the lens reloads once.
 * The control sits in two places: the inspector's Selection tab, where a
 * click on a section lands, and the drawer. Each host carries the placement it
 * was drawn for and repaints on its own, so a save never re-runs the Selection
 * tab's room and student look-ups. */
const PROGRAMME_MARK = { pending: new Set() };
const PM_VIEWS = {
  selection: { host: 'twsSelProgramme', hostClass: 'tws-sel-group', fieldClass: 'tws-sel-field', shown: () => RP.open && RP.tab === 'selection' },
  drawer: { host: 'twsDrawerProgramme', hostClass: '', fieldClass: 'field', shown: () => DRAWER.placementId != null },
};
// The words and parts are the shared module's (timetable-programme-mark.js);
// this page wraps them in its own markup and saves through its own helper.
const PM = window.TimetableProgrammeMark;
const PM_T = PM.words;

function hasProgrammeMark(p) {
  return PM.hasMark(p);
}

function programmeMixHtml(p) {
  if (S.planLens.loading || !S.planLens.loaded) {
    return `—<span class="tws-programme-note">${esc(PM_T.loading)}</span>`;
  }
  return PM.mixHtml(sectionLensForPlacement(p)) || '—';
}

function programmeTradeHtml(grouping) {
  return PM.tradeHtml(grouping);
}

function programmeMarkInnerHtml(p, view) {
  const published = splitReadOnly();
  const pending = PROGRAMME_MARK.pending.has(String(p.term_section_id));
  const disabled = published || p.preferred_programme_editable === false || pending;
  const options = PM.optionsHtml(p, S.planLens.plans);
  const nobody = S.planLens.loaded ? PM.nobodyHtml(p, courseLensForItem(p)) : '';
  const warning = nobody ? `<span class="tws-programme-note warn">${nobody}</span>` : '';
  const trade = programmeTradeHtml(S.planLens.programme_grouping);
  const field = view.fieldClass;
  return `
    <div class="${field}"><label class="label" for="${view.host}Select">${esc(PM_T.label)}</label><span class="value"><select class="tws-select tws-programme-select" id="${view.host}Select"${disabled ? ' disabled' : ''}${pending ? ' aria-busy="true"' : ''}>${options}</select></span></div>
    ${warning}
    <div class="${field}"><span class="label">${esc(PM_T.seated)}</span><span class="value mono" id="${view.host}Mix">${programmeMixHtml(p)}</span></div>
    ${trade ? `<span class="tws-programme-note">${trade}</span>` : ''}
  `;
}

/* The empty host a view fills; no host at all without the feature. */
function programmeMarkHostHtml(p, view) {
  if (!hasProgrammeMark(p)) return '';
  const cls = view.hostClass ? ` class="${view.hostClass}"` : '';
  return `<div id="${view.host}"${cls} data-placement-id="${esc(p.id)}"></div>`;
}

function renderProgrammeMark(view) {
  const host = $(view.host);
  if (!host || !view.shown()) return;
  const p = findPlacement(host.dataset.placementId)?.placement;
  if (!hasProgrammeMark(p)) return;
  // A repaint (the lens arriving) must not take focus off the select.
  const focused = host.contains(document.activeElement);
  host.innerHTML = programmeMarkInnerHtml(p, view);
  if (focused) $(`${view.host}Select`)?.focus();
}

// One listener for every view's select, however often it is drawn; a
// keyboard choice saves once the arrow keys rest.
PM.saveOnSettle(document, '.tws-programme-select',
  (placementId, value) => saveProgrammeMark(placementId, value),
  // Read when the choice is made: a repaint may take the select off the page
  // before a keyboard choice settles.
  select => select.closest('[data-placement-id]')?.dataset.placementId);

function renderDrawerProgramme() {
  renderProgrammeMark(PM_VIEWS.drawer);
}

/* The Selection tab's lens rows sit just above the mark and repaint with it,
   so after a save its plan counts and seated mix agree. */
function renderSelectionProgramme() {
  const lensHost = $('twsSelLens');
  if (lensHost && PM_VIEWS.selection.shown()) {
    const p = findPlacement(lensHost.dataset.placementId)?.placement;
    if (p) lensHost.innerHTML = planLensDetailsFieldsHtml(p);
  }
  renderProgrammeMark(PM_VIEWS.selection);
}

function renderProgrammeMarks() {
  renderSelectionProgramme();
  renderDrawerProgramme();
}

/* Parts of the page that read the lens repaint when it starts loading and when
   it arrives (or fails). */
function planLensChanged() {
  renderProgrammeMarks();
}

async function saveProgrammeMark(placementId, value) {
  const p = findPlacement(placementId)?.placement;
  if (!hasProgrammeMark(p)) return;
  const key = String(p.term_section_id);
  if (PROGRAMME_MARK.pending.has(key)) return;
  // The select is disabled while it saves, which drops focus to the page
  // (where Backspace removes the selected section): it is handed back after,
  // unless the user has moved on to another section or control meanwhile.
  const active = document.activeElement;
  const refocus = active?.classList?.contains('tws-programme-select') ? active.id : '';
  PROGRAMME_MARK.pending.add(key);
  renderProgrammeMarks();
  try {
    const data = await api(`/ops/tw/placements/${placementId}/programme-preference/`, {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ preferred_programme: value }),
    }, message => notify.error(message));
    if (!data || typeof data.preferred_programme !== 'string') return;
    // Every visible copy of the section takes the server's answer.
    S.panes.forEach(pane => (pane.boardData?.placements || []).forEach(row => {
      if (String(row.term_section_id) === key) row.preferred_programme = data.preferred_programme;
    }));
    if (data.changed) {
      notify.success(PM_T.saved);
      // The seating changed: the lens (seated mix, plan counts) reloads once.
      await refreshBoardsSummary();
    }
  } finally {
    PROGRAMME_MARK.pending.delete(key);
    renderProgrammeMarks();
    const focused = document.activeElement;
    const select = refocus ? $(refocus) : null;
    const sameSection = select && String(select.closest('[data-placement-id]')?.dataset.placementId) === String(placementId);
    if (sameSection && (!focused || focused === document.body)) select.focus();
  }
}

/* ── Drawer instructor assignment ── */
let drawerInstrOptions = [];

function drawerInstrName(i) {
  return (IS_AR && i.full_name_ar) ? i.full_name_ar : i.full_name;
}

/* One teacher per section: the server adds `teacher` to a placement only with
 * the rule on — the section's own teacher from the map the engine charges.
 * The link editor below never had data to edit and stays hidden then. */
function hasSectionTeacher(p) {
  return Boolean(p) && Object.prototype.hasOwnProperty.call(p, 'teacher');
}

/* The section's teacher: the shared rule (timetable-section-teacher.js). */
// Markup by safeHtml (shared-utils.js): every value is escaped once.
function sectionTeacherHtml(p) {
  const teacher = window.TimetableSectionTeacher.teacherOf(p);
  const words = window.TimetableSectionTeacher.words;
  const hint = teacher.hint ? safeHtml`<span class="tws-instr-hint">${teacher.hint}</span>` : '';
  if (teacher.state === 'tbd') return safeHtml`<span class="tws-instr-tbd">${words.tbd}</span>${hint}`;
  if (teacher.state === 'unknown') {
    // Not shown, and why (an English section with no one complete pattern).
    return safeHtml`<span class="tws-instr-none">${words.unknown}</span>${hint}`;
  }
  if (teacher.state === 'named') return safeHtml`<span class="tws-instr-chip primary">${teacher.name}</span>`;
  return safeHtml`<span class="tws-instr-none">${words.none}</span>`;
}

function drawerRenderInstructorChips(p) {
  const host = $('twsDrawerInstrChips');
  if (!host) return;
  if (hasSectionTeacher(p)) {
    host.innerHTML = sectionTeacherHtml(p);
    return;
  }
  const list = p.instructors || [];
  const published = splitReadOnly();
  if (!list.length) {
    host.innerHTML = `<span class="tws-instr-none">${IS_AR ? 'لا يوجد' : 'None'}</span>`;
    return;
  }
  host.innerHTML = list.map(i =>
    `<span class="tws-instr-chip${i.role === 'primary' ? ' primary' : ''}">${esc(drawerInstrName(i))}` +
    (published ? '' : `<button type="button" class="tws-instr-x" data-instr-id="${i.id}" aria-label="${IS_AR ? 'إزالة' : 'remove'}">×</button>`) +
    `</span>`
  ).join('');
  if (!published) {
    host.querySelectorAll('.tws-instr-x').forEach(btn =>
      btn.addEventListener('click', () => drawerRemoveInstructor(p, parseInt(btn.dataset.instrId)))
    );
  }
}

async function drawerLoadInstructorOptions() {
  const dl = $('twsDrawerInstrList');
  if (!dl) return;
  const data = await api('/ops/tw/instructors/');
  if (!data || !data.instructors) return;
  drawerInstrOptions = data.instructors;
  dl.innerHTML = drawerInstrOptions.map(i => `<option value="${esc(i.full_name)}"></option>`).join('');
}

async function drawerSetInstructors(p, ids, names) {
  const data = await api(`/ops/tw/sections/${p.term_section_id}/instructors/`, {
    method: 'POST', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ instructor_ids: ids || [], instructor_names: names || [] }),
  });
  if (!data) return;
  notify.success(IS_AR ? 'تم تحديث المدرسين' : 'Instructors updated');
  // Reload panes so p.instructors + instructor-clash badges recompute, then
  // reopen the drawer on the same placement (mirrors the lock-toggle pattern).
  for (let i = 0; i < paneCount(); i++) await loadAndRenderPane(i);
  if (DRAWER.placementId === p.id) openDrawer(DRAWER.paneIdx, p.id);
}

async function drawerAddInstructor(p) {
  const input = $('twsDrawerInstrInput');
  const val = ((input && input.value) || '').trim();
  if (!val) return;
  const ids = (p.instructors || []).map(i => i.id);
  const match = drawerInstrOptions.find(i => i.full_name === val);
  if (match) {
    if (!ids.includes(match.id)) ids.push(match.id);
    await drawerSetInstructors(p, ids, []);
  } else {
    await drawerSetInstructors(p, ids, [val]);  // new instructor by name
  }
}

async function drawerRemoveInstructor(p, instructorId) {
  const ids = (p.instructors || []).map(i => i.id).filter(id => id !== instructorId);
  await drawerSetInstructors(p, ids, []);
}

/* ── Lock / unlock ── */
const pendingLockPlacements = new Set();
// A lock keeps the section's days, times and contact pattern; its room may change.
const LOCK_HELP = IS_AR ? 'يثبّت أيام وأوقات هذه الشعبة؛ ويمكن تغيير القاعة.' : "Keeps this section's days and times; its room can still change.";

function syncPlacementLockControls(placementId) {
  syncCopyScenarioControl();
  const key = String(placementId);
  const pending = pendingLockPlacements.has(key);
  const placement = findPlacement(placementId)?.placement;
  document.querySelectorAll('[data-lock-placement-id]').forEach(button => {
    if (button.dataset.lockPlacementId !== key) return;
    button.disabled = pending || splitViewOnly();
    button.setAttribute('aria-busy', String(pending));
    if (!placement) return;
    if (button.dataset.protect === 'section') {
      button.classList.toggle('on', !!placement.is_locked);
      button.textContent = placement.is_locked
        ? (IS_AR ? 'فتح الشعبة' : 'Unlock section') : (IS_AR ? 'قفل الشعبة' : 'Lock section');
    } else {
      const label = button.querySelector('.lbl');
      if (label) label.textContent = placement.is_locked
        ? (IS_AR ? 'فتح القفل' : 'Unlock') : (IS_AR ? 'قفل' : 'Lock');
    }
  });
}

async function doToggleLock(placementId, paneIdx, activation) {
  // One mouse double-click/held key expresses one toggle, even when the first
  // response is fast enough to finish before the repeated activation arrives.
  if (activation?.detail > 1 || activation?.repeat) return;
  const key = String(placementId);
  if (pendingLockPlacements.has(key) || heldBack()) return;
  const located = findPlacement(placementId);
  if (!located) { notify.error(IS_AR ? 'غير موجود' : 'Placement not found'); return; }
  pendingLockPlacements.add(key);
  syncPlacementLockControls(placementId);
  let saved = false;
  try {
    const data = await api(`/ops/tw/placements/${placementId}/lock/`, {
      method: 'POST', headers: { 'Content-Type': 'application/json' }, body: '{}',
    }, message => notify.error(message));
    if (!data) return;
    if (typeof data.is_locked !== 'boolean') {
      notify.error(IS_AR ? 'تعذّر تأكيد حالة القفل. أعد تحميل اللوحة.' : 'Lock status was not confirmed. Reload the board.');
      return;
    }
    saved = true;
    // The server owns the toggle. Update every visible copy before reloading,
    // so a failed refresh still retains its acknowledged state and action label.
    S.panes.forEach(pane => (pane.boardData?.placements || []).forEach(row => {
      if (String(row.id) === key) row.is_locked = data.is_locked;
    }));
    syncPlacementLockControls(placementId);
    notify.success(data.is_locked ? (IS_AR ? 'تم القفل' : 'Locked') : (IS_AR ? 'تم فتح القفل' : 'Unlocked'));
    let refreshFailed = false;
    for (let i = 0; i < paneCount(); i++) {
      if (await loadAndRenderPane(i) === false) refreshFailed = true;
    }
    if (await refreshBoardsSummary() === false) refreshFailed = true;
    if (String(DRAWER.placementId) === key) openDrawer(DRAWER.paneIdx ?? paneIdx, placementId);
    if (refreshFailed) notify.warning(IS_AR ? 'حُفظ القفل، لكن تعذّر تحديث بعض البيانات. أعد تحميل اللوحة.' : 'Lock saved, but some views could not refresh. Reload the board.');
  } catch (error) {
    if (saved) notify.warning(IS_AR ? 'حُفظ القفل، لكن تعذّر تحديث بعض البيانات. أعد تحميل اللوحة.' : 'Lock saved, but some views could not refresh. Reload the board.');
    else notify.error(serverSaid(error.message || String(error)));
  } finally {
    pendingLockPlacements.delete(key);
    syncPlacementLockControls(placementId);
  }
}

/* ── Change time ── a class starts a few minutes off its regular slot, in the
   dialog this page shares with the main workspace (timetable-own-time.js); this
   is the page's side of it. A saved change is one undo entry: the states the
   server answered before and after it. */
const TIME_WORDS = {
  busy: IS_AR ? 'انتظر انتهاء العملية الحالية.' : 'Wait for the current operation to finish.',
  locked: IS_AR ? 'هذه الشعبة مقفلة. افتح قفلها لتغيير وقتها.' : 'This section is locked. Unlock it to change its time.',
  english: IS_AR ? 'تُنقل شعبة اللغة الإنجليزية بأنماطها الأسبوعية فقط.' : 'An English section moves only by its weekly patterns.',
};
const boardDataOf = p => S.panes.find(pane => String(pane.boardId) === String(p.board_id))?.boardData || null;
/* Why this class's time cannot change here, or ''. */
function splitTimeRefusal(p) {
  if (splitReadOnly()) return splitReadOnlyWords();
  if (p.shared_with_other_scenario) return serverRefusalWords({ code: 'PLACEMENT_EXTERNALLY_OWNED' });
  if (globalThis.TimetableMeetingPolicy?.isEnglish(p)) return TIME_WORDS.english;
  return p.is_locked ? TIME_WORDS.locked : '';
}
// What had the keyboard when the window opened: a redraw makes it anew.
let timeOrigin = null;
const OWN_TIME = window.TimetableOwnTime?.start({
  rows: p => boardDataOf(p)?.placements || [],
  regular: p => {
    if (p.regular_slot) return p.regular_slot;
    const columns = (isLabPlacement(p) ? boardLabSlots : boardLectureSlots)(boardDataOf(p));
    return columns.some(slot => slot.start === p.start_time) ? { start: p.start_time, end: p.end_time } : null;
  },
  refusal: splitTimeRefusal,
  hold: () => (COPY_ACTIVITY.pending || COPY_ACTIVITY.optimising ? TIME_WORDS.busy : ''),
  read: (url, body) => api(url, {
    method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body),
    _preview: `change-time:${url.split('/').at(-2)}`, _quiet: true,
  }).then(withBoardNames),
  async write(url, body) {
    let code = '';
    const data = await api(url, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) },
      (_message, answer) => { code = answer?.error?.code || ''; });
    return data ? { data } : { code };
  },
  refusalText: code => (code === 'SCENARIO_PUBLISHED' ? splitReadOnlyWords()
    : TIME_WORDS[{ PLACEMENT_LOCKED: 'locked', SCENARIO_BUSY: 'busy', COURSE_SECTION_PATTERN_REQUIRED: 'english' }[code]] || serverRefusalWords({ code })),
  async saved({ p, data, lock, words }) {
    S.undoStack.push({ type: 'own_time', placement_id: p.id, before: data.before, after: data.after, lock });
    S.redoStack = [];
    updateUndoRedoButtons();
    notify.success(words);
    notifyInstructorClashBackstop(data);
    clearSlotAssist();
    const boards = new Set(data.placements.map(row => String(row.board_id)));
    for (let i = 0; i < paneCount(); i++) {
      if (boards.has(String(S.panes[i].boardId))) await loadAndRenderPane(i);
    }
    await refreshBoardsSummary();
    if (String(DRAWER.placementId) === String(p.id)) openDrawer(DRAWER.paneIdx, p.id);
    if (document.activeElement === document.body) timeOrigin?.()?.focus({ preventScroll: true });
  },
}) || null;
/* Opened from the Selection panel, the drawer or a class (T). */
function openSplitTimeDialog(placementId, origin) {
  const located = OWN_TIME && findPlacement(placementId);
  if (!located) return;
  const refusal = splitTimeRefusal(located.placement);
  if (refusal) { notify.warning(refusal); return; }
  timeOrigin = origin;
  OWN_TIME.open(located.placement, origin);
}
/* Under a class's time: its regular slot when it has another, and the button
   that changes it. */
function splitTimeHtml(p, id) {
  const note = window.TimetableOwnTime?.slotNote(p);
  const changes = OWN_TIME && !splitReadOnly() && !globalThis.TimetableMeetingPolicy?.isEnglish(p);
  return safeHtml`${note && safeHtml`<div class="tws-protect-note">${note}</div>`}${changes
    && safeHtml`<button type="button" class="tw-pattern-action" id="${id}" aria-haspopup="dialog">${window.TimetableOwnTime.WORDS.action}</button>`}`;
}

/* ── Block-slots mode ── */
function setBlockMode(on) {
  S.blockMode = !!on;
  const btn = $('twsBlockMode');
  if (btn) {
    btn.classList.toggle('active', S.blockMode);
    btn.setAttribute('aria-pressed', S.blockMode ? 'true' : 'false');
  }
  document.body.classList.toggle('tws-block-mode', S.blockMode);
  // A week's rows are the lecture times: the lab times open beside them.
  document.querySelectorAll('.tws-pane .week-labs').forEach(block => {
    block.classList.toggle('collapsed', !S.blockMode && !S.panes[Number(block.closest('.tws-pane').dataset.idx)]?.labsOpen);
  });
  syncBlockHeads(document);
}

function toggleBlockMode() {
  if (!S.scenarioMeta) { notify.error(IS_AR ? 'اختر سيناريو أولاً' : 'Select a scenario first'); return; }
  if (splitReadOnly()) { notify.error(splitReadOnlyWords()); return; }
  setBlockMode(!S.blockMode);
  const hint = $('twsStatusHover');
  if (hint) {
    hint.textContent = S.blockMode
      ? BLOCK_WORDS.modeOn
      : (IS_AR ? 'تم إيقاف وضع الحجب' : 'Block mode off');
  }
}

const BLOCK_WORDS = IS_AR ? {
  modeOn: 'وضع الحجب مُفعّل — انقر خانة فارغة أو اسم يوم أو رقم فترة لحجبها',
  cellBlocked: 'خانة محجوبة',
  cellDone: blocked => (blocked ? 'تم حجب الخانة.' : 'تم رفع الحجب عن الخانة.'),
  toggleCell: (day, range) => `احجب ${day} ⁦${range}⁩`,
  toggleDay: day => `احجب يوم ${day} كاملاً`,
  blockCell: 'احجب هذه الخانة — لن يستخدمها المخطِّط',
  unblockCell: 'ارفع الحجب عن هذه الخانة',
  dayName: day => `اليوم كاملاً: ${day}`,
  periodName: range => `الفترة كاملة: ⁦${range}⁩`,
  blockDay: day => `احجب يوم ${day} كاملاً — لن يستخدمه المخطِّط`,
  unblockDay: day => `ارفع الحجب عن يوم ${day} كاملاً`,
  blockPeriod: range => `احجب الفترة ⁦${range}⁩ في كل الأيام`,
  unblockPeriod: range => `ارفع الحجب عن الفترة ⁦${range}⁩ في كل الأيام`,
  dayBlocked: day => `يوم ${day} محجوب`,
  periodBlocked: range => `الفترة ⁦${range}⁩ محجوبة في كل الأيام`,
  dayDone: (day, blocked) => (blocked ? `تم حجب يوم ${day} — لن يستخدمه المخطِّط.` : `تم رفع الحجب عن يوم ${day}.`),
  periodDone: (range, blocked) => (blocked ? `تم حجب الفترة ⁦${range}⁩ في كل الأيام.` : `تم رفع الحجب عن الفترة ⁦${range}⁩ في كل الأيام.`),
  occupied: n => ` اللقاءات الموجودة في الخانات المحجوبة: ${n}، وتظهر «في وقت محجوب» حتى تُنقل.`,
} : {
  modeOn: 'Block mode on — click an empty cell, a day name or a period number to block it',
  cellBlocked: 'Blocked slot',
  cellDone: blocked => (blocked ? 'Slot blocked.' : 'Slot unblocked.'),
  toggleCell: (day, range) => `Block ${day} ${range}`,
  toggleDay: day => `Block all of ${day}`,
  blockCell: 'Block this slot — the planner will not use it',
  unblockCell: 'Unblock this slot',
  dayName: day => `Whole day: ${day}`,
  periodName: range => `Whole period: ${range}`,
  blockDay: day => `Block all of ${day} — the planner will not use it`,
  unblockDay: day => `Unblock all of ${day}`,
  blockPeriod: range => `Block ${range} on every day`,
  unblockPeriod: range => `Unblock ${range} on every day`,
  dayBlocked: day => `${day} is blocked`,
  periodBlocked: range => `${range} is blocked on every day`,
  dayDone: (day, blocked) => (blocked ? `${day} blocked — the planner will not use it.` : `${day} unblocked.`),
  periodDone: (range, blocked) => (blocked ? `${range} blocked on every day.` : `${range} unblocked on every day.`),
  occupied: n => (n === 1
    ? ' 1 meeting already there shows “On a blocked time” until it is moved.'
    : ` ${n} meetings already there show “On a blocked time” until they are moved.`),
};

/* What a day name or period number blocks, in words: the day's own label, or
   the period's start–end. */
function blockHeadName(head) {
  const day = head.dataset.blockDay;
  if (day) return DAY_LABELS[DAYS.indexOf(day)] || day;
  return `${head.dataset.blockStart}–${head.dataset.blockEnd}`;
}

/* The day names and period numbers of the grids block a whole day or a whole
   period, but only in block mode: there they are toggle buttons, pressed when
   their day or period is blocked in full. Elsewhere they are plain labels,
   with a tooltip when blocked in full. */
function syncBlockHeads(root = document) {
  root.querySelectorAll('.block-grid [data-block-day], .block-grid [data-block-start]').forEach(head => {
    const isDay = Boolean(head.dataset.blockDay);
    const name = blockHeadName(head);
    const full = head.classList.contains('blocked-all');
    // In block mode the label is the toggle: its hover toggle is hidden then.
    head.querySelector('.tws-block-toggle')?.toggleAttribute('hidden', S.blockMode);
    if (S.blockMode) {
      head.setAttribute('role', 'button');
      head.tabIndex = 0;
      head.setAttribute('aria-pressed', full ? 'true' : 'false');
      head.setAttribute('aria-label', isDay ? BLOCK_WORDS.dayName(name) : BLOCK_WORDS.periodName(name));
      head.title = isDay
        ? (full ? BLOCK_WORDS.unblockDay(name) : BLOCK_WORDS.blockDay(name))
        : (full ? BLOCK_WORDS.unblockPeriod(name) : BLOCK_WORDS.blockPeriod(name));
    } else {
      for (const attribute of ['role', 'tabindex', 'aria-pressed', 'aria-label']) head.removeAttribute(attribute);
      if (full) head.title = isDay ? BLOCK_WORDS.dayBlocked(name) : BLOCK_WORDS.periodBlocked(name);
      else head.removeAttribute('title');
    }
  });
}

/* Blocked-slot writes run one at a time, in click order, so the list the page
   keeps (S.scenarioMeta.blocked_slots) is always the server's latest. With
   none in flight a write starts at once; one queued behind another is dropped
   when the scenario changed meanwhile. */
let blockWriteTail = null;
function postBlockedSlots(body) {
  const scenarioId = S.scenarioId;
  const send = () => (S.scenarioId === scenarioId
    ? api(`/ops/tw/scenarios/${scenarioId}/blocked-slots/`, {
      method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body),
    })
    : null);
  const run = blockWriteTail ? blockWriteTail.then(send) : Promise.resolve(send());
  const tail = run.then(() => undefined, () => undefined);
  blockWriteTail = tail;
  tail.then(() => { if (blockWriteTail === tail) blockWriteTail = null; });
  return run;
}

/* Whole-day and whole-period writes in flight, by scope: a second click on
   the same day name or period number while its write runs does nothing. */
const BLOCK_SCOPES_PENDING = new Set();

/* Block or unblock the whole day or whole period of a day name or period
   number clicked in block mode, or of its hover toggle. The server writes the
   cells (every column start of the day, or the period's start on every
   teaching day). A day or period drawn as blocked in full is unblocked, any
   other is blocked in full; unblocking also clears its cells blocked one by
   one. */
async function doBlockScope(head) {
  if (!head) return;
  if (!S.scenarioId || !S.scenarioMeta) { notify.error(IS_AR ? 'اختر سيناريو أولاً' : 'Select a scenario first'); return; }
  if (splitReadOnly()) { notify.error(splitReadOnlyWords()); return; }
  const day = head.dataset.blockDay;
  const start = head.dataset.blockStart;
  if (!day && !start) return;
  const key = day ? `day|${day}` : `period|${start}`;
  if (BLOCK_SCOPES_PENDING.has(key)) return;
  const blocked = !head.classList.contains('blocked-all');
  const name = blockHeadName(head);
  const scenarioId = S.scenarioId;
  // The panes are drawn again: a keyboard user goes back to this day name or
  // period number, in the same pane and the same table.
  const refocus = document.activeElement === head;
  const paneIdx = head.closest('.tws-pane')?.dataset.idx;
  const table = head.closest('.english-grid') ? '.english-grid'
    : head.closest('.lab-grid') ? '.lab-grid' : '.lect-grid:not(.english-grid)';
  BLOCK_SCOPES_PENDING.add(key);
  let data;
  try {
    data = await postBlockedSlots(day ? { scope: 'day', day, blocked } : { scope: 'period', start, blocked });
  } finally {
    BLOCK_SCOPES_PENDING.delete(key);
  }
  if (!data || S.scenarioId !== scenarioId || !S.scenarioMeta) return;
  S.scenarioMeta.blocked_slots = data.blocked_slots || [];
  const occupied = Number(data.occupied || 0);
  notify.success((day ? BLOCK_WORDS.dayDone(name, data.blocked) : BLOCK_WORDS.periodDone(name, data.blocked))
    + (data.blocked && occupied ? BLOCK_WORDS.occupied(occupied) : ''));
  for (let i = 0; i < paneCount(); i++) await loadAndRenderPane(i);
  // Meetings in the scope's cells gained or lost the publish check's blocked-time item.
  if (occupied && data.changed) await refreshBoardsSummary();
  else rejudgeFixQueue();
  if (refocus) {
    const pane = document.querySelector(`.tws-pane[data-idx="${paneIdx}"]`);
    [...(pane?.querySelectorAll(`${table} [data-block-day], ${table} [data-block-start]`) || [])]
      .find(other => (day ? other.dataset.blockDay === day : other.dataset.blockStart === start))?.focus();
  }
}

/* Toggle a (day,start) cell in scenario.blocked_slots (an empty cell clicked
   in block mode, or any cell's hover toggle), then repaint panes. `occupied`
   counts the scenario's meetings at that time, on every board: a block never
   moves one, and the publish check flags each while its cell is blocked. */
async function doToggleBlockedSlot(day, start) {
  if (!S.scenarioId || !S.scenarioMeta) { notify.error(IS_AR ? 'اختر سيناريو أولاً' : 'Select a scenario first'); return; }
  if (splitReadOnly()) { notify.error(splitReadOnlyWords()); return; }
  if (!day || !start) return;
  const scenarioId = S.scenarioId;
  const data = await postBlockedSlots({ day, start });
  if (!data || S.scenarioId !== scenarioId || !S.scenarioMeta) return;
  S.scenarioMeta.blocked_slots = data.blocked_slots || [];
  const occupied = Number(data.occupied || 0);
  notify.success(BLOCK_WORDS.cellDone(data.blocked) + (data.blocked && occupied ? BLOCK_WORDS.occupied(occupied) : ''));
  // Placements are unchanged — repaint each visible pane to reflect the marker.
  for (let i = 0; i < paneCount(); i++) await loadAndRenderPane(i);
  // Meetings at that time gained or lost the publish check's blocked-time item.
  if (occupied) await refreshBoardsSummary();
  else rejudgeFixQueue();
}

async function refreshEnglishSplit() {
  clearSlotAssist(); clearCreateSectionAssist();
  for (let i = 0; i < paneCount(); i++) await loadAndRenderPane(i);
  await refreshBoardsSummary(); await loadSidebarBudget(); updateUndoRedoButtons();
  if (RP.open) renderRpanel();
}
function englishPatternTarget(idx) {
  const pane = S.panes[idx];
  const boardId = pane?.boardId;
  const paneRevision = pane?.loadRevision;
  const scenarioRevision = splitScenarioRevision;
  return {
    boardId, label: pane?.boardData?.board?.label,
    isCurrent: () => Boolean(boardId) && idx < paneCount() && S.panes[idx] === pane
      && pane.boardId === boardId && pane.loadRevision === paneRevision && splitScenarioRevision === scenarioRevision,
  };
}

/* The dialog of the English patterns shows a pattern's reason as it gets it. */
const saidPatterns = rows => (IS_AR ? rows.map(row => ({ ...row, reason: serverSaid(row.reason), detail: serverSaid(row.detail) })) : rows);

async function switchEnglishSplitPattern(placementId, patternId = null, replay = null, opts = {}) {
  const { room, refresh = true, clearAssist = true, notifyResult = true, recordUndo = true, reportBackstop = true, allowProtected = false } = opts;
  const located = findPlacement(placementId);
  if (!located || !globalThis.TimetableMeetingPolicy?.isEnglish(located.placement) || S.englishPicker) return null;
  if (splitReadOnly()) { notify.warning(splitReadOnlyWords()); return null; }
  S.englishPicker = true;
  const target = englishPatternTarget(located.paneIdx);
  try {
    const choices = await api(`/ops/tw/placements/${placementId}/slot-candidates/`, { _preview: true });
    if (!choices || !target.isCurrent()) return null;
    const bundle = (S.panes[located.paneIdx].boardData?.placements || []).filter(row => row.term_section_id === located.placement.term_section_id);
    if (!replay && !allowProtected && bundle.some(row => placementProtectionReasons(row).length)) { notify.warning(IS_AR ? 'الشعبة محمية من النقل.' : 'The section is protected from moving.'); return null; }
    const current = choices.section_policy?.current_pattern_id || TimetableMeetingPolicy.identify(bundle);
    if (!current) { notify.warning(IS_AR ? 'هذا الجدول المحفوظ لا يستخدم نمط الإنجليزية الجديد.' : 'This saved section does not use the new English pattern.'); return null; }
    const selected = patternId ? TimetableMeetingPolicy.patterns.find(row => row.pattern_id === patternId)
      : await TimetableMeetingPolicy.choose(located.placement.course_code, { arabic: IS_AR, candidates: saidPatterns(choices.candidates || []), currentPatternId: current });
    if (!selected || (!replay && selected.pattern_id === current) || !target.isCurrent()) return null;
    const snapshots = replay || (room === undefined ? null : TimetableMeetingPolicy.snapshot(bundle).map(row => ({ ...row, room: row.id === placementId ? room : row.room })));
    const data = await api(`/ops/tw/placements/${placementId}/switch-pattern/`, {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ pattern_id: selected.pattern_id, ...(snapshots ? { placements: snapshots } : {}) }),
    });
    if (!data) return null;
    if (!replay && recordUndo) {
      S.undoStack.push({ type: 'pattern', placement_id: placementId,
        old_pattern_id: data.before_section_policy?.current_pattern_id || current, new_pattern_id: selected.pattern_id,
        before_placements: TimetableMeetingPolicy.snapshot(data.before_placements || bundle), placements: TimetableMeetingPolicy.snapshot(data.placements || []) });
      S.redoStack = []; updateUndoRedoButtons();
    }
    if (!replay && notifyResult) notify.success(IS_AR ? 'تم حفظ نمط الشعبة.' : 'Full section pattern saved.');
    if (reportBackstop) notifyInstructorClashBackstop(data);
    if (clearAssist) clearSlotAssist();
    if (refresh) await refreshEnglishSplit();
    return data;
  } finally { S.englishPicker = false; }
}
async function chooseEnglishSplitCreate(payload, paneIdx = null) {
  if (S.englishPicker) return null;
  if (splitReadOnly()) { notify.warning(splitReadOnlyWords()); return null; }
  const indices = Number.isFinite(paneIdx) ? [paneIdx] : createAssistTargetPanes(payload).map(({ idx }) => idx);
  const targets = indices.map(englishPatternTarget).filter(target => target.isCurrent());
  if (!targets.length) { notify.warning(IS_AR ? 'اختر لوحة أولاً.' : 'Select a board first.'); return null; }
  S.englishPicker = true;
  try {
    const boards = [];
    for (const target of targets) {
      const data = await api(`/ops/tw/boards/${target.boardId}/planned-slot-candidates/?${createAssistPreviewParams(payload)}`, { _preview: true });
      if (!targets.every(row => row.isCurrent())) return null;
      if (data) boards.push({ id: target.boardId, label: boardName(data.board?.label || target.label) || PAGE_WORDS.board(target.boardId), candidates: saidPatterns(data.candidates || []) });
    }
    if (!boards.length) return null;
    const selected = await TimetableMeetingPolicy.choose(payload.course_code, { arabic: IS_AR, boards });
    const target = targets.find(row => row.boardId === selected?.boardId);
    if (!target?.isCurrent()) return null;
    const result = await createPlannedPlacementFromMeetings(target.boardId, payload, selected.meetings);
    if (!result) return null;
    const rows = result.placements || [result.placement].filter(Boolean);
    S.undoStack.push({ type: 'bundle_create', english_pattern: true, placement_ids: rows.map(row => row.id),
      board_id: target.boardId, payload: { ...payload }, meetings: TimetableMeetingPolicy.snapshot(rows), label: createAssistLabel(payload) });
    S.redoStack = []; await refreshEnglishSplit(); return result;
  } finally { S.englishPicker = false; }
}

/* ── Remove + undo ── */
async function doRemove(placementId, paneIdx) {
  if (heldBack()) return;
  const located = findPlacement(placementId);
  if (!located) { notify.error(IS_AR ? 'غير موجود' : 'Placement not found'); return; }
  const p = located.placement;
  const confirmed = window.confirm(IS_AR
    ? `إزالة ${p.course_code} ${p.section || ''}؟`
    : `Remove ${p.course_code} ${p.section || ''}?`);
  if (!confirmed) return;

  // Snapshot before delete for undo (need term_section_id + original position).
  const snapshot = {
    placement_id: placementId,
    board_id: S.panes[paneIdx].boardId,
    term_section_id: p.term_section_id,
    day: p.day, start_time: p.start_time, end_time: p.end_time,
    room: p.room || '',
    ...(p.own_start ? { own_time: { own_start: p.own_start, regular_start: p.regular_start } } : {}),
  };

  const data = await api(`/ops/tw/placements/${placementId}/remove/`, {
    method: 'POST', headers: { 'Content-Type': 'application/json' }, body: p.is_locked ? JSON.stringify({ override: true }) : '{}',
  });
  if (!data) return;
  notify.success(IS_AR ? 'تم الحذف' : 'Removed');
  S.undoStack.push({ type: 'remove', ...snapshot });
  if (data.removed_placements?.length > 1) S.undoStack.at(-1).meetings = TimetableMeetingPolicy.snapshot(data.removed_placements);
  S.redoStack = [];
  updateUndoRedoButtons();
  closeDrawer();
  for (let i = 0; i < paneCount(); i++) await loadAndRenderPane(i);
  await refreshBoardsSummary();
}

/* ── Undo / Redo (global, matching main-page semantics) ── */
function updateUndoRedoButtons() {
  const u = $('twsUndo'), r = $('twsRedo');
  if (u) u.disabled = S.undoStack.length === 0;
  if (r) r.disabled = S.redoStack.length === 0;
}

// The move endpoint returns instructor_clash_backstop, but this cluster is a
// parallel path to movePlacementToSlot and predates that flag — so undo/redo,
// bundle replay and applyRoomCandidate all reported nothing. applyRoomCandidate
// matters most: it passes slot.day/start/end, so it changes TIME as well as room,
// and it is a first-time registrar action with no prior warning. Surfacing here
// covers every caller at once. reportBackstop=false is for restore legs, which
// put a section back where it was and already report their own failure.
async function doMove(placementId, day, start, end, room, reportBackstop = true, onError = null) {
  const payload = { day, start_time: start, end_time: end };
  if (room !== undefined) payload.room = room;
  const data = await api(`/ops/tw/placements/${placementId}/move/`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
  }, onError);
  if (reportBackstop) notifyInstructorClashBackstop(data);
  return data;
}

async function applyMoveList(moves, direction) {
  const ordered = direction === 'undo' ? [...moves].reverse() : [...moves];
  const applied = [];
  for (const move of ordered) {
    const data = direction === 'undo'
      ? await doMove(move.placement_id, move.old_day, move.old_start, move.old_end, move.old_room)
      : await doMove(move.placement_id, move.new_day, move.new_start, move.new_end, move.new_room);
    if (!data) {
      const rollbackDirection = direction === 'undo' ? 'redo' : 'undo';
      for (const done of applied.reverse()) {
        if (rollbackDirection === 'undo') {
          await doMove(done.placement_id, done.old_day, done.old_start, done.old_end, done.old_room, false);
        } else {
          await doMove(done.placement_id, done.new_day, done.new_start, done.new_end, done.new_room, false);
        }
      }
      return false;
    }
    applied.push(move);
  }
  return true;
}

async function apiCreateWithBackstop(url, opts) {
  const data = await api(url, opts);
  notifyInstructorClashBackstop(data);
  return data;
}

// Wired at the DEFINITION, not at each call site — doCreate has two callers
// (doUndo of a 'remove', doRedo of a 'create') and doCreatePlanned has one
// (doRedo of a 'bundle_create'), all in the undo/redo cluster that predates the
// notification. These are genuine writes that re-insert a placement into a board
// that may have changed since, not rollback legs of a failed operation, so the
// reportBackstop=false rationale does not apply. Note redo-of-a-bundle-create
// would otherwise silently lose a warning that the identical first-time action
// (createPlannedPlacementFromMeetings) does surface.
async function doCreate(action) {
  return apiCreateWithBackstop('/ops/tw/placements/create/', {
    method: 'POST', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      board_id: action.board_id,
      term_section_id: action.term_section_id,
      day: action.day,
      start_time: action.start_time,
      end_time: action.end_time,
      room: action.room || '',
      ...action.own_time,
      ...(action.meetings ? { meetings: action.meetings } : {}),
    }),
  });
}
/* A change of time: the states the classes had before it, or after it, as the
   server answered them. The lock the change itself put is undone with it. */
async function restoreOwnTime(action, undo) {
  return apiCreateWithBackstop(`/ops/tw/placements/${action.placement_id}/own-time/`, {
    method: 'POST', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ restore: undo ? action.before : action.after, override: undo && action.lock }),
  });
}
async function doCreatePlanned(action) {
  const payload = action.payload || {};
  return apiCreateWithBackstop('/ops/tw/placements/create-planned/', {
    method: 'POST', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      board_id: action.board_id,
      course_code: payload.course_code,
      course_key: payload.course_key || payload.course_code,
      course_name: payload.course_name || payload.course_code,
      section_label: payload.section_label,
      capacity: payload.max_per_section || 40,
      meetings: action.meetings || [],
    }),
  });
}
async function doRemoveApi(placementId) {
  return api(`/ops/tw/placements/${placementId}/remove/`, {
    method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ override: true }),
  });
}

async function removePlacementList(placementIds = []) {
  const removed = [];
  for (const placementId of [...placementIds].reverse()) {
    if (removed.includes(placementId)) continue;
    const data = await doRemoveApi(placementId);
    if (!data) return { ok: false, removed };
    removed.push(...(data.removed_ids || [placementId]));
  }
  return { ok: true, removed };
}

async function doUndo() {
  const action = S.undoStack.pop();
  if (!action) return;
  if (action.type === 'pattern') {
    const history = S.undoStack;
    const data = await switchEnglishSplitPattern(action.placement_id, action.old_pattern_id, action.before_placements);
    if (S.undoStack !== history) return;
    if (!data) S.undoStack.push(action); else S.redoStack.push(action);
    updateUndoRedoButtons(); return;
  }
  if (action.type === 'move') {
    const data = await doMove(action.placement_id, action.old_day, action.old_start, action.old_end, action.old_room);
    if (!data) { S.undoStack.push(action); return; }
    S.redoStack.push(action);
    notify.success(IS_AR ? 'تم التراجع' : 'Undone');
  } else if (action.type === 'bundle_move') {
    const ok = await applyMoveList(action.moves || [], 'undo');
    if (!ok) { S.undoStack.push(action); return; }
    S.redoStack.push(action);
    notify.success(IS_AR ? 'تم التراجع عن الحزمة' : 'Bundle undone');
  } else if (action.type === 'remove') {
    // Undo remove = re-create the placement at its original position.
    const data = await doCreate(action);
    if (!data) { S.undoStack.push(action); return; }
    if (action.meetings && data.placements) globalThis.TimetableMeetingPolicy?.remapHistory([action, ...S.undoStack, ...S.redoStack], action.meetings, data.placements);
    const newId = data.placement && data.placement.id;
    S.redoStack.push({ ...action, restored_placement_id: newId });
    notify.success(IS_AR ? 'تم استرجاع الشعبة' : 'Placement restored');
  } else if (action.type === 'create') {
    // Undo create = delete the placement we just created.
    const data = await doRemoveApi(action.placement_id);
    if (!data) { S.undoStack.push(action); return; }
    S.redoStack.push(action);
    notify.success(IS_AR ? 'تم التراجع' : 'Undone');
  } else if (action.type === 'bundle_create') {
    const result = await removePlacementList(action.placement_ids || []);
    if (!result.ok) { S.undoStack.push(action); return; }
    S.redoStack.push(action);
    notify.success(IS_AR ? 'تم التراجع عن وضع الشعبة كاملة' : 'Full pattern undone');
  } else if (action.type === 'own_time') {
    if (!await restoreOwnTime(action, true)) { S.undoStack.push(action); return; }
    S.redoStack.push(action);
    notify.success(IS_AR ? 'تم التراجع' : 'Undone');
  }
  updateUndoRedoButtons();
  for (let i = 0; i < paneCount(); i++) await loadAndRenderPane(i);
  await refreshBoardsSummary();
  await loadSidebarBudget();
}

async function doRedo() {
  const action = S.redoStack.pop();
  if (!action) return;
  if (action.type === 'pattern') {
    const history = S.redoStack;
    const data = await switchEnglishSplitPattern(action.placement_id, action.new_pattern_id, action.placements);
    if (S.redoStack !== history) return;
    if (!data) S.redoStack.push(action); else S.undoStack.push(action);
    updateUndoRedoButtons(); return;
  }
  if (action.type === 'move') {
    const data = await doMove(action.placement_id, action.new_day, action.new_start, action.new_end, action.new_room);
    if (!data) { S.redoStack.push(action); return; }
    S.undoStack.push(action);
    notify.success(IS_AR ? 'تم الإعادة' : 'Redone');
  } else if (action.type === 'bundle_move') {
    const ok = await applyMoveList(action.moves || [], 'redo');
    if (!ok) { S.redoStack.push(action); return; }
    S.undoStack.push(action);
    notify.success(IS_AR ? 'تمت إعادة الحزمة' : 'Bundle redone');
  } else if (action.type === 'remove') {
    // Redo remove = delete again (using the newly-restored placement id).
    const targetId = action.restored_placement_id || action.placement_id;
    const data = await doRemoveApi(targetId);
    if (!data) { S.redoStack.push(action); return; }
    S.undoStack.push({ ...action, placement_id: targetId });
    notify.success(IS_AR ? 'تمت الإزالة مرة أخرى' : 'Removed again');
  } else if (action.type === 'create') {
    // Redo create = re-create at the original position.
    const data = await doCreate(action);
    if (!data) { S.redoStack.push(action); return; }
    if (action.meetings && data.placements) globalThis.TimetableMeetingPolicy?.remapHistory([action, ...S.undoStack, ...S.redoStack], action.meetings, data.placements);
    const newId = data.placement && data.placement.id;
    S.undoStack.push({ ...action, placement_id: newId });
    notify.success(IS_AR ? 'تم الإعادة' : 'Redone');
  } else if (action.type === 'bundle_create') {
    const data = await doCreatePlanned(action);
    if (!data) { S.redoStack.push(action); return; }
    const placements = Array.isArray(data.placements) ? data.placements : [];
    if (action.meetings) globalThis.TimetableMeetingPolicy?.remapHistory([action, ...S.undoStack, ...S.redoStack], action.meetings, placements);
    S.undoStack.push({ ...action, placement_ids: placements.map(item => item.id) });
    notify.success(IS_AR ? 'أُعيد وضع الشعبة كاملة' : 'Full pattern redone');
  } else if (action.type === 'own_time') {
    if (!await restoreOwnTime(action, false)) { S.redoStack.push(action); return; }
    S.undoStack.push(action);
    notify.success(IS_AR ? 'تم الإعادة' : 'Redone');
  }
  updateUndoRedoButtons();
  for (let i = 0; i < paneCount(); i++) await loadAndRenderPane(i);
  await refreshBoardsSummary();
  await loadSidebarBudget();
}

/* ── Top-bar actions ── */
/* An optimiser run puts the classes that start off their regular slot back in
   it, unless they are locked. The server says how many it would be, and the
   question before the run says it too. */
let optimiseAsked = false;
async function doOptimise(mode = 'current') {
  if (COPY_ACTIVITY.pending || optimiseAsked) return;
  if (!S.scenarioId) return;
  const isFull = mode === 'full';
  const confirmMsg = isFull
    ? (IS_AR ? 'إعادة بناء كاملة بـ 7 استراتيجيات؟ قد يستغرق دقيقتين.' : 'Full rebuild with 7 strategies? This can take ~2 minutes.')
    : T.optimiseConfirm;
  optimiseAsked = true;
  const asked = S.scenarioId;
  const now = await api(`/ops/tw/scenarios/${asked}/`, { _quiet: true });
  optimiseAsked = false;
  if (S.scenarioId !== asked || COPY_ACTIVITY.pending) return;
  const back = Number(now?.own_times_unlocked) || 0;
  const goesBack = back ? window.TimetableOwnTime?.WORDS.beforeRun(back) : '';
  if (!confirm([goesBack, confirmMsg].filter(Boolean).join('\n\n'))) return;
  const btn = $('twsOptimise');
  const menuBtn = $('twsOptimiseMenu');
  const origText = btn.textContent;
  const scenarioAtStart = S.scenarioId;
  btn.disabled = true; menuBtn && (menuBtn.disabled = true);
  COPY_ACTIVITY.optimising = true; syncCopyScenarioControl();
  // "Use programme defaults" waits for the job too (the server refuses a
  // write while it holds the scenario).
  renderSplitMeetingSummary();
  const busyText = isFull
    ? (IS_AR ? 'جاري إعادة البناء…' : 'Rebuilding…')
    : (IS_AR ? 'جاري التحسين…' : 'Optimising…');
  btn.textContent = busyText;

  const payload = { mode };
  if (isFull) {
    payload.strategies = ['compact', 'morning', 'balanced', 'load_balanced', 'optimal', 'hybrid', 'adaptive'];
  }
  payload.run_local_search = true;
  payload.max_iterations = 50;
  payload.run_chain_search = true;
  payload.run_cpsat_polish = true;
  payload.cpsat_time_limit = 60;

  const url = `/ops/tw/scenarios/${S.scenarioId}/optimise-v2/`;
  const postOpts = body => ({ method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) });

  let optimisation = null;
  let failMsg = null;
  try {
    {
      // BOTH modes run off the request thread. "Current" was assumed fast and
      // kept synchronous; it is not — measured ~7 min on a 400-student scenario
      // against gunicorn's `--timeout 120`. The worker is SIGKILLed first, and
      // the user sees only a dead request. The saved timetable is safe either
      // way: every run works on a private copy and publishes at the end.
      const sub = await api(url, postOpts({ ...payload, async_run: true }), message => { failMsg = message; });
      if (sub && sub.job_id) {
        const job = await pollPlannerJob(sub.job_id, (j, elapsedMs) => {
          // last_stage_seen is only set once the job finishes, so during the
          // run surface elapsed seconds (with the stage if/when available) to
          // signal the long rebuild is still alive.
          const secs = Math.round((elapsedMs || 0) / 1000);
          const detail = j.last_stage_seen ? ` (${serverSaid(j.last_stage_seen)})` : (secs ? ` (${PAGE_WORDS.seconds(secs)})` : '');
          btn.textContent = busyText + detail;
        });
        if (job.status === 'succeeded') {
          const res = await api(`/planner-jobs/${sub.job_id}/result/`);
          optimisation = res && res.result;
        } else if (job.status === 'cancelled') {
          failMsg = [IS_AR ? 'أُلغي التحسين' : 'Optimisation cancelled', runSeedText({ seed: job.seed ?? sub.seed })].filter(Boolean).join(' · ');
        } else {
          failMsg = (IS_AR ? 'فشل التحسين: ' : 'Optimisation failed: ') + [serverSaid(job.error_message || ''), runSeedText({ seed: job.seed ?? sub.seed })].filter(Boolean).join(' · ');
        }
      } else if (sub && sub.optimisation) {
        // No job_id: the PR7 flag is off, so the view IGNORED async_run and ran
        // the pipeline synchronously in THIS request — `sub` already carries the
        // result. Re-POSTing (as an earlier cut did) would run the whole
        // optimisation a SECOND time and discard the first. That old else-branch
        // also swallowed the HTTP-error case, where `sub` is null, and re-issued
        // the request after one had already been killed; falling through to
        // failMsg below is the correct handling for that.
        optimisation = sub.optimisation;
      }
    }
  } finally {
    btn.textContent = origText;

    // Refresh unconditionally, not only on success. A run publishes its result
    // in one step at the end, and this page can miss that: the answer gets lost,
    // or the wait times out. A stale grid means the next drag targets a
    // placement id that no longer exists. The undo/redo stacks hold those same
    // dead ids, so they are cleared too.
    if (S.scenarioId === scenarioAtStart) {
      S.undoStack = [];
      S.redoStack = [];
      updateUndoRedoButtons();
      try { await onScenarioChange(); } catch (_) { /* best-effort */ }
    }

    // Re-enable LAST, after the panes have settled. This ordering predates the
    // async change here, but "current" now runs for minutes, which makes a
    // second click on a half-loaded grid far more likely than it was.
    COPY_ACTIVITY.optimising = false; syncCopyScenarioControl();
    syncSplitScenarioActions();
    renderSplitMeetingSummary();
  }

  if (!optimisation) {
    notify.error(failMsg || (IS_AR ? 'فشل التحسين' : 'Optimisation failed'));
    return;
  }
  // The registrar may have switched scenarios while a long run polled.
  if (S.scenarioId !== scenarioAtStart) return;
  showOptimiseResults(optimisation, mode);
}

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
    const more = labels.length > 3 ? (IS_AR ? `${PAGE_WORDS.comma}وغيرها: ${labels.length - 3}` : ` +${labels.length - 3}`) : '';
    const courses = labels.length ? ` (${labels.slice(0, 3).map(repairCode).join(PAGE_WORDS.comma)}${more})` : '';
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
  // A way to build ("compact_0"), and a part of the timetable's quality ("weak_slot")
  way: id => serverSaid(String(id || '').replace(/_\d+$/, '')),
  // A section's key ("CS112::PROGRAMMING_I_S2") is said by its code on the Arabic page.
  section: key => (IS_AR ? repairCode(String(key || '').replace(/^([^:_]+)(?:::.*)?_([^_]+)$/, '$1 $2')) : key),
  part: name => (IS_AR ? serverSaid(name) : String(name).replace(/_/g, ' ')),
};

function showOptimiseResults(o, mode) {
  const isFull = mode === 'full';
  const score = o.final_score || [];
  // Layout-aware score decode — mirrors timetable_student_assignment.decode_score.
  // Legacy 6/7-tuple keeps today's meaning; tiered 9-tuple ranks by course tier.
  // Tiered position 4 is the BLENDED student-cost (real_gap + budget*soft);
  // recover the pure gap using the server-sent budget.
  const softBudget = Number(o.tiered_soft_gap_budget) || 0;
  const decodeScore = (sc) => {
    const s = Array.isArray(sc) ? sc : [];
    if (s.length === 9) {
      return {
        tiered: true,
        highrisk: s[0], clashes: s[1], t1: s[2], t2Over: s[3],
        cost: s[4], gap: (s[4] || 0) - softBudget * (s[5] || 0),
        soft: s[5], reserve: s[6], spread: s[7], instrIdle: s[8],
        unresolved: (s[2] || 0) + (s[3] || 0) + (s[5] || 0),
      };
    }
    return {
      tiered: false,
      highrisk: s[0] || 0, unresolved: s[1] || 0, unassigned: s[2] || 0,
      clashes: s[3] || 0, gap: s[4] || 0, reserve: s[5] || 0,
    };
  };
  const assigned = (o.total_students || 0) - (o.unresolved_students || 0);
  const crossBefore = Number(o.cross_board_before ?? NaN);
  const crossAfter = Number(o.cross_board_after ?? NaN);
  const hasCrossMetric = Number.isFinite(crossBefore) && Number.isFinite(crossAfter);
  const crossDelta = hasCrossMetric ? crossBefore - crossAfter : 0;
  const crossAffectedBefore = Number(o.cross_board_affected_students_before ?? NaN);
  const crossAffectedAfter = Number(o.cross_board_affected_students_after ?? NaN);
  const hasCrossAffectedMetric = Number.isFinite(crossAffectedBefore) && Number.isFinite(crossAffectedAfter);
  const crossAffectedDelta = hasCrossAffectedMetric ? crossAffectedBefore - crossAffectedAfter : 0;
  const crossPrimaryBefore = hasCrossAffectedMetric ? crossAffectedBefore : crossBefore;
  const crossPrimaryAfter = hasCrossAffectedMetric ? crossAffectedAfter : crossAfter;
  const crossPrimaryDelta = hasCrossAffectedMetric ? crossAffectedDelta : crossDelta;
  const persistAction = o.persist_result && o.persist_result.action;
  const safetyBlocked = Boolean(
    o.safety_blocked
    || persistAction === 'rolled_back_safety_regression'
    || persistAction === 'blocked_safety_regression'
  );
  const safetyRegressions = (o.safety_regression && Array.isArray(o.safety_regression.regressions))
    ? o.safety_regression.regressions
    : [];
  const candList = (o.all_scores && o.all_scores.length > 1) ? `
    <div class="section-title">${IS_AR ? 'مقارنة المرشحين' : 'Candidate comparison'} (${o.candidates_evaluated || o.all_scores.length})</div>
    <table style="width:100%;border-collapse:collapse;font-family:${PAGE_WORDS.mono};font-size:var(--text-xs)">
      <thead><tr style="color:var(--t4);border-bottom:1px solid var(--line)">
        <th style="text-align:${RESULT_WORDS.near};padding:4px 6px;font-size:var(--text-micro);text-transform:uppercase">${RESULT_WORDS.strategy}</th>
        <th style="text-align:${RESULT_WORDS.far};padding:4px 6px;font-size:var(--text-micro);text-transform:uppercase">${RESULT_WORDS.tierA}</th>
        <th style="text-align:${RESULT_WORDS.far};padding:4px 6px;font-size:var(--text-micro);text-transform:uppercase">${RESULT_WORDS.unresolvedShort}</th>
        <th style="text-align:${RESULT_WORDS.far};padding:4px 6px;font-size:var(--text-micro);text-transform:uppercase">${RESULT_WORDS.clash}</th>
        <th style="text-align:${RESULT_WORDS.far};padding:4px 6px;font-size:var(--text-micro);text-transform:uppercase">${RESULT_WORDS.gapsShort}</th>
        <th style="text-align:${RESULT_WORDS.far};padding:4px 6px;font-size:var(--text-micro);text-transform:uppercase">${RESULT_WORDS.quality}</th>
      </tr></thead>
      <tbody>
        ${o.all_scores.map(s => {
          const d = decodeScore(s.score);
          const isBest = s.id === o.best_candidate_id;
          const row = isBest ? 'background:rgba(10,142,110,0.08);font-weight:700' : '';
          const clashClr = d.clashes > 0 ? '#F06060' : 'var(--teal)';
          return `<tr style="border-bottom:1px solid var(--line);${row}">
            <td style="padding:4px 6px">${esc(RESULT_WORDS.way(s.id))}${isBest ? ' ★' : ''}</td>
            <td style="text-align:${RESULT_WORDS.far};padding:4px 6px">${d.highrisk}</td>
            <td style="text-align:${RESULT_WORDS.far};padding:4px 6px">${d.unresolved}</td>
            <td style="text-align:${RESULT_WORDS.far};padding:4px 6px;color:${clashClr}">${d.clashes}</td>
            <td style="text-align:${RESULT_WORDS.far};padding:4px 6px">${esc((d.gap || 0).toLocaleString('en-US'))}</td>
            <td style="text-align:${RESULT_WORDS.far};padding:4px 6px">${esc(Number(s.quality_penalty || 0).toLocaleString('en-US'))}</td>
          </tr>`;
        }).join('')}
      </tbody>
    </table>
  ` : '';
  const finalLabel = mode === 'current'
    ? (IS_AR ? 'النتيجة بعد التحسين' : 'Score after optimisation')
    : `${IS_AR ? 'النتيجة النهائية' : 'Final score'} (${RESULT_WORDS.way(o.best_candidate_id)}${o.local_search_applied ? RESULT_WORDS.localSearch : ''})`;
  const scoreLabels = [
    IS_AR ? 'طلاب الخطر A' : 'Tier-A unresolved',
    IS_AR ? 'طلاب غير محلولين' : 'Unresolved students',
    IS_AR ? 'مقررات غير معينة' : 'Unassigned courses',
    IS_AR ? 'تعارضات زمنية' : 'Time clashes',
    IS_AR ? 'دقائق فراغ' : 'Gap minutes',
    IS_AR ? 'احتياط مستخدم' : 'Reserve used',
  ];
  let scoreRows;
  if (score.length === 9) {
    // Tiered objective breakdown (course-tier-aware).
    const tieredRows = [
      [IS_AR ? 'طلاب الخطر (الفئتان 1 و2)' : 'High-risk unresolved (T1/T2)', score[0], true],
      [IS_AR ? 'تعارضات زمنية' : 'Time clashes', score[1], true],
      [IS_AR ? 'مقررات أساسية غير معينة (الفئة 1)' : 'Tier-1 unassigned (core)', score[2], true],
      [IS_AR ? 'الفئة 2 فوق الحد المسموح' : 'Tier-2 over tolerance', score[3], true],
      [IS_AR ? 'تكلفة الطالب (فراغ + عام)' : 'Student cost (gap + gen-ed)', score[4], false],
      [IS_AR ? 'غير محلول (اختياري/ضمن الحد)' : 'Soft unresolved (T3 / within-tol)', score[5], false],
      [IS_AR ? 'احتياط مستخدم' : 'Reserve used', score[6], false],
      [IS_AR ? 'تشتّت أقسام المقرر' : 'Same-course spread', score[7], false],
    ];
    scoreRows = tieredRows.map(([label, v, danger]) => {
      const clr = danger && v > 0 ? 'var(--tws-bad)' : (danger ? 'var(--text-brand)' : 'var(--ink)');
      return `<tr style="border-bottom:1px solid var(--line)"><td style="padding:4px 0;color:var(--t3)">${label}</td><td style="text-align:end;font-family:'JetBrains Mono',monospace;color:${clr};font-weight:700">${esc(Number(v).toLocaleString('en-US'))}</td></tr>`;
    }).join('');
  } else {
    scoreRows = score.slice(0, 6).map((v, i) => {
      const display = i === 4 ? Number(v).toLocaleString('en-US') : v;
      const clr = (i === 3 && v > 0) ? 'var(--tws-bad)' : (i === 3 ? 'var(--text-brand)' : 'var(--ink)');
      return `<tr style="border-bottom:1px solid var(--line)"><td style="padding:4px 0;color:var(--t3)">${scoreLabels[i]}</td><td style="text-align:end;font-family:'JetBrains Mono',monospace;color:${clr};font-weight:700">${display}</td></tr>`;
    }).join('');
  }
  const quality = o.quality_score || {};
  const qualityComponents = quality.components || {};
  const qualityRows = Object.entries(qualityComponents)
    .filter(([, value]) => Number(value || 0) > 0)
    .sort((a, b) => Number(b[1] || 0) - Number(a[1] || 0))
    .map(([name, value]) => `<span class="tws-repair-chip">${esc(RESULT_WORDS.part(name))}: ${esc(Number(value || 0).toLocaleString('en-US'))}</span>`)
    .join('');
  const qualityBlock = quality.penalty != null ? `
    <div style="margin-bottom:10px">
      <span class="section-title">${IS_AR ? 'جودة الجدول' : 'Timetable quality'}</span>
      <div style="display:flex;gap:6px;flex-wrap:wrap;margin-top:6px">
        <span class="tws-repair-chip good">${IS_AR ? 'العقوبة' : 'Penalty'}: ${esc(Number(quality.penalty || 0).toLocaleString('en-US'))}</span>
        ${qualityRows || `<span class="tws-repair-chip">${IS_AR ? 'لا ضغط ناعم' : 'No soft pressure'}</span>`}
      </div>
    </div>` : '';
  const safetyBlock = safetyBlocked ? `
    <div style="padding:10px 12px;border-radius:6px;background:rgba(240,96,96,0.1);border:1px solid rgba(240,96,96,0.3);margin:10px 0">
      <div style="font-weight:800;color:var(--tws-bad);margin-bottom:5px">${RESULT_WORDS.notApplied}</div>
      <div style="font-size:var(--text-xs);color:var(--t3)">${RESULT_WORDS.notAppliedWhy}</div>
      ${safetyRegressions.length ? `<div style="display:flex;flex-wrap:wrap;gap:5px;margin-top:7px">${safetyRegressions.map(row => safeHtml`<span class="tws-repair-chip" style="border-color:rgba(240,96,96,0.35);color:var(--tws-bad)">${saidHtml(RESULT_WORDS.regression(row))}</span>`).join('')}</div>` : ''}
    </div>` : '';
  const crossTradeoffBlock = (!safetyBlocked && hasCrossMetric && crossPrimaryDelta < 0) ? `
    <div style="padding:8px 12px;border-radius:6px;background:rgba(245,183,49,0.08);border:1px solid rgba(245,183,49,.25);margin-top:10px;color:var(--tws-warn);font-weight:600">
      ${esc(RESULT_WORDS.tradeoff(hasCrossAffectedMetric, crossPrimaryBefore, crossPrimaryAfter))}
      <div style="margin-top:4px;font-size:var(--text-xs);color:var(--t3);font-weight:500">${o.optimisation_policy === 'instructor_first' ? RESULT_WORDS.instructorsFirst : RESULT_WORDS.studentsFirst}</div>
    </div>` : '';
  let diffBlock = '';
  if (mode === 'current' && Array.isArray(o.baseline_score) && Array.isArray(o.final_score)
      && o.baseline_score.length >= 5 && o.final_score.length >= 5) {
    const bs = decodeScore(o.baseline_score), fs = decodeScore(o.final_score);
    const improved = !safetyBlocked && (
      instructorScheduleImproved(o) || secondaryRecoveryImproved(o) || fs.unresolved < bs.unresolved || fs.clashes < bs.clashes || fs.gap < bs.gap || crossPrimaryDelta > 0
    );
    const safeToLocale = v => (typeof v === 'number' ? v.toLocaleString('en-US') : String(v ?? '—'));
    diffBlock = safetyBlocked
      ? `<div style="padding:8px 12px;border-radius:6px;background:rgba(240,96,96,0.08);border:1px solid rgba(240,96,96,.24);margin-top:10px;color:var(--tws-bad);font-weight:700">
          ${RESULT_WORDS.unchanged}
        </div>`
      : improved
      ? `<div style="padding:8px 12px;border-radius:6px;background:rgba(10,142,110,0.1);border:1px solid rgba(10,142,110,0.25);margin-top:10px">
          <div style="font-weight:700;color:var(--text-brand);margin-bottom:4px">✓ ${IS_AR ? 'تم التحسين' : 'Board improved'}</div>
          <div style="font-size:var(--text-xs)">${RESULT_WORDS.unresolved}: <b>${bs.unresolved}</b> ${RESULT_WORDS.arrow} <b style="color:var(--text-brand)">${fs.unresolved}</b></div>
          ${bs.clashes !== fs.clashes ? `<div style="font-size:var(--text-xs)">${RESULT_WORDS.clashes}: <b>${bs.clashes}</b> ${RESULT_WORDS.arrow} <b style="color:var(--text-brand)">${fs.clashes}</b></div>` : ''}
          ${hasCrossMetric && crossPrimaryBefore !== crossPrimaryAfter ? `<div style="font-size:var(--text-xs)">${hasCrossAffectedMetric ? RESULT_WORDS.crossStudents : RESULT_WORDS.crossBoards}: <b>${crossPrimaryBefore}</b> ${RESULT_WORDS.arrow} <b style="color:${crossPrimaryDelta > 0 ? 'var(--text-brand)' : 'var(--tws-bad)'}">${crossPrimaryAfter}</b>${hasCrossAffectedMetric ? ` <span style="color:var(--t4)">(${esc(RESULT_WORDS.overlaps(crossAfter))})</span>` : ''}</div>` : ''}
          <div style="font-size:var(--text-xs)">${RESULT_WORDS.gaps}: <b>${safeToLocale(bs.gap)}</b> ${RESULT_WORDS.arrow} <b>${safeToLocale(fs.gap)}</b></div>
        </div>`
      : `<div style="padding:8px 12px;border-radius:6px;background:rgba(80,104,240,0.08);border:1px solid rgba(80,104,240,.22);margin-top:10px;color:var(--tws-info-ink);font-weight:600">
          ━ ${IS_AR ? 'لم يتم العثور على تحسين تلقائي' : 'No automatic improvement was found'}
          ${hasCrossMetric && crossPrimaryAfter > 0 ? `<div style="margin-top:5px;font-size:var(--text-xs);color:var(--t3);font-weight:500">${hasCrossAffectedMetric ? RESULT_WORDS.stillStudents : RESULT_WORDS.stillBoards} <b style="color:var(--tws-bad)">${crossPrimaryAfter}</b>. ${RESULT_WORDS.stillHelp}</div>` : ''}
        </div>`;
  }
  const crossCard = hasCrossMetric ? `
      <div style="padding:12px;border-radius:8px;background:rgba(240,96,96,0.08);text-align:center">
        <div style="font-size:var(--text-micro);color:var(--t4);text-transform:uppercase;letter-spacing:0.08em">${IS_AR ? 'عبر اللوحات' : 'Cross'}</div>
        <div style="font-weight:700;color:${crossPrimaryAfter > 0 ? 'var(--tws-bad)' : 'var(--text-brand)'};font-size:20px">${crossPrimaryAfter}<span style="color:var(--t4);font-size:12px;font-weight:400">${crossPrimaryBefore !== crossPrimaryAfter ? `/${crossPrimaryBefore}` : ''}</span></div>
        ${hasCrossAffectedMetric ? `<div style="font-size:var(--text-micro);color:var(--t4);margin-top:2px">${esc(RESULT_WORDS.overlaps(crossAfter))}</div>` : ''}
      </div>` : '';
  // Courses that left students without a section (shared with the classic page).
  const hotspots = window.TimetableHotspots?.html(o, IS_AR) || '';
  const reservePressure = (o.reserve_heavy_sections || []).length ? `
    <div class="section-title" style="color:var(--tws-warn);margin-top:12px">${IS_AR ? 'ضغط احتياطي' : 'Reserve pressure'}</div>
    <div style="display:flex;flex-wrap:wrap;gap:4px">${o.reserve_heavy_sections.slice(0, 8).map(s =>
      `<span style="padding:3px 9px;border-radius:999px;background:rgba(245,183,49,0.12);color:var(--tws-warn);font-weight:700;font-family:'JetBrains Mono',monospace;font-size:var(--text-xs)">${esc(RESULT_WORDS.section(s.section))} ${Math.round(s.ratio * 100)}%</span>`
    ).join('')}</div>
  ` : '';
  const putBack = Number(o.own_times_put_back) || 0;
  const body = `
    ${safeHtml`${putBack > 0 && safeHtml`<p>${window.TimetableOwnTime?.WORDS.afterRun(putBack)}</p>`}`}
    ${renderRunSeed(o)}${renderInstructorOutcome(o)}${renderSecondaryRecoveryOutcome(o)}
    <div style="display:grid;grid-template-columns:repeat(${hasCrossMetric ? 4 : 3},1fr);gap:8px;margin-bottom:14px">
      <div style="padding:12px;border-radius:8px;background:rgba(10,142,110,0.08);text-align:center">
        <div style="font-size:var(--text-micro);color:var(--t4);text-transform:uppercase;letter-spacing:0.08em">${IS_AR ? 'تم تعيينهم' : 'Assigned'}</div>
        <div style="font-weight:700;color:var(--text-brand);font-size:20px">${assigned}<span style="color:var(--t4);font-size:12px;font-weight:400">/${o.total_students || 0}</span></div>
      </div>
      <div style="padding:12px;border-radius:8px;background:rgba(245,183,49,0.08);text-align:center">
        <div style="font-size:var(--text-micro);color:var(--t4);text-transform:uppercase;letter-spacing:0.08em">${IS_AR ? 'غير محلول' : 'Unresolved'}</div>
        <div style="font-weight:700;color:var(--tws-warn);font-size:20px">${o.unresolved_students || 0}</div>
      </div>
      <div style="padding:12px;border-radius:8px;background:rgba(80,104,240,0.08);text-align:center">
        <div style="font-size:var(--text-micro);color:var(--t4);text-transform:uppercase;letter-spacing:0.08em">${IS_AR ? 'الوقت' : 'Time'}</div>
        <div style="font-weight:700;color:var(--sev-info);font-size:20px">${esc(PAGE_WORDS.seconds(o.elapsed_seconds || '?'))}</div>
      </div>
      ${crossCard}
    </div>
    ${candList}
    <div class="section-title" style="color:var(--text-brand);margin-top:12px">${esc(finalLabel)}</div>
    <table style="width:100%;border-collapse:collapse;font-size:12px">${scoreRows}</table>
    ${qualityBlock}
    ${safetyBlock}
    ${diffBlock}
    ${crossTradeoffBlock}
    ${hotspots}
    ${reservePressure}
  `;
  openModal({
    title: isFull ? (IS_AR ? 'نتائج إعادة البناء' : 'Full rebuild results') : (IS_AR ? 'نتائج التحسين' : 'Optimise current · results'),
    sub: S.scenarioMeta ? S.scenarioMeta.name : '',
    body, width: 'xwide',
    buttons: [
      { label: IS_AR ? 'إغلاق' : 'Close', variant: 'primary' },
    ],
  });
  if (safetyBlocked) {
    const footerBtn = $('twsModalFooter')?.querySelector('button');
    if (footerBtn) {
      footerBtn.textContent = IS_AR ? 'إغلاق' : 'Close';
      footerBtn.classList.remove('primary');
    }
  }
}
async function doPublish() {
  if (!S.scenarioId) return;
  if (!confirm(T.publishConfirm)) return;
  const data = await api(`/ops/tw/scenarios/${S.scenarioId}/publish/`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: '{}',
  });
  if (!data) return;
  await onScenarioChange();
}
function doExport() {
  if (!S.scenarioId) return;
  const params = new URLSearchParams();
  const parts = [];
  const plan = activePlanFilter();
  const search = activeSplitSearch();
  if (plan && plan !== 'ALL') parts.push(plan);
  if (search) parts.push(search);
  const query = parts.join(' ').trim();
  if (query) params.set('search', query);
  const suffix = params.toString() ? `?${params.toString()}` : '';
  // Downloaded on the page (safe-fetch.js), as the classic page does.
  return safeDownload(`/ops/tw/scenarios/${S.scenarioId}/export-per-plan${suffix}`, { busyEl: $('twsExport'), kind: 'export' });
}

const DISMISSIBLE_DETAILS = ['twsViewMenu', 'twsMoreMenu'];

function closeOpenDetailsMenus(except = null) {
  document.querySelectorAll('.tws-presets[open], .tws-shortcuts[open]')
    .forEach(menu => {
      if (menu !== except) menu.removeAttribute('open');
    });
  DISMISSIBLE_DETAILS
    .map(id => $(id))
    .filter(Boolean)
    .forEach(menu => {
      if (menu !== except) menu.removeAttribute('open');
    });
}

function hasOpenDetailsMenu() {
  return DISMISSIBLE_DETAILS.some(id => $(id)?.hasAttribute('open'))
    || !!document.querySelector('.tws-presets[open], .tws-shortcuts[open]');
}

function initDismissibleDetailsMenus() {
  const menus = [
    ...DISMISSIBLE_DETAILS.map(id => $(id)).filter(Boolean),
    ...document.querySelectorAll('.tws-presets, .tws-shortcuts'),
  ];
  menus.forEach(menu => {
    const summary = menu.querySelector(':scope > summary');
    summary?.addEventListener('click', (e) => {
      e.preventDefault();
      const shouldOpen = !menu.open;
      closeOpenDetailsMenus(shouldOpen ? menu : null);
      menu.open = shouldOpen;
    });
    summary?.addEventListener('keydown', (e) => {
      if (e.key !== 'Enter' && e.key !== ' ') return;
      e.preventDefault();
      summary.click();
    });
    menu.addEventListener('toggle', () => {
      if (menu.open) closeOpenDetailsMenus(menu);
    });
  });
  document.addEventListener('click', (e) => {
    const openMenus = menus.filter(menu => menu.open);
    if (!openMenus.length) return;
    if (openMenus.some(menu => menu.contains(e.target))) return;
    closeOpenDetailsMenus();
  });
}

/* The timetables from the keyboard (timetable-split-keys.js). `row`: a class
   drawn in a pane, its board's own or one taught on another board. `fixed`: why
   no class here can be picked up by this person, or ''. */
const SPLIT_KEYS = window.TimetableSplitKeys?.start({
  state: S, days: DAYS, isolate: ltrIsolate, pane: paneEl, focusPane, describe: showSlotAssistCellStatus, drop: onCellDrop,
  fixed: () => (splitViewOnly() ? splitReadOnlyWords() : ''),
  row: (idx, id) => (S.panes[idx].boardData?.placements || []).find(p => p.id === id)
    || splitStudentGroups(S.panes[idx].boardId)?.elsewhere.find(p => p.id === id),
  weekRow: (idx, id) => weekRowsOf(boardLectureSlots(S.panes[idx].boardData), findPlacement(id).placement)[0],
  // The time onCellDrop would use for the class on that cell, at that row's
  // height; null where it stands, or when an English class asks for its pattern.
  dropTime: (idx, cell, { blockStart: start, blockEnd: end }, id) => {
    const placement = findPlacement(id)?.placement;
    if (globalThis.TimetableMeetingPolicy?.isEnglish(placement) && !cell.closest('.english-grid')) return null;
    if (!cell.closest('.week-grid')) return standsIn(cell, id) ? null : cell.dataset;
    const assist = S.slotAssist;
    const suggested = assist.active && String(assist.placementId) === String(id) && assist.candidates.get(cell.dataset.slotAssistKey);
    const time = weekDropTime(idx, cell.dataset.day, { start, end }, placement, suggested, true);
    // A row beside a lab's own can give it the time it has: nothing to move.
    return time && cell.dataset.day === placement?.day && time.start === columnStart(placement) ? null : time;
  },
});

/* ── Init ── */
(function init() {
  $('twsScenario').addEventListener('change', onScenarioChange);
  initDismissibleDetailsMenus();
  initPaneHeaderActionDelegation();
  initCardDoubleClick();
  $('twsOptimise').addEventListener('click', () => doOptimise('current'));
  $('twsGlobalRepairPlan')?.addEventListener('click', () => openGlobalRepairPlanModal());
  $('twsOptimiseMenu')?.addEventListener('click', (e) => {
    e.stopPropagation();
    const dd = document.getElementById('twsOptimiseDropdown');
    if (dd) dd.style.display = dd.style.display === 'none' ? 'block' : 'none';
  });
  document.querySelectorAll('.tws-opt-item').forEach(item => {
    item.addEventListener('mouseenter', () => { item.style.background = 'rgba(10,142,110,0.08)'; });
    item.addEventListener('mouseleave', () => { item.style.background = ''; });
    item.addEventListener('click', () => {
      document.getElementById('twsOptimiseDropdown').style.display = 'none';
      doOptimise(item.dataset.mode);
    });
  });
  document.addEventListener('click', (e) => {
    const group = document.getElementById('twsOptimiseDropdown');
    if (group && !e.target.closest('#twsOptimiseMenu, #twsOptimiseDropdown')) {
      group.style.display = 'none';
    }
  });
  $('twsPublish').addEventListener('click', doPublish);
  $('twsExport').addEventListener('click', doExport);
  document.querySelectorAll('.tws-more-menu button').forEach(btn => {
    btn.addEventListener('click', () => {
      if (btn.id !== 'twsOptimiseMenu') $('twsMoreMenu')?.removeAttribute('open');
    });
  });
  $('twsUndo')?.addEventListener('click', doUndo);
  $('twsRedo')?.addEventListener('click', doRedo);
  updateUndoRedoButtons();

  // Drawer events
  $('twsDrawerClose').addEventListener('click', closeDrawer);
  $('twsDrawerBackdrop').addEventListener('click', closeDrawer);
  $('twsDrawerLock').addEventListener('click', event => {
    if (DRAWER.placementId != null) doToggleLock(DRAWER.placementId, DRAWER.paneIdx, event);
  });
  $('twsDrawerRemove').addEventListener('click', () => {
    if (DRAWER.placementId != null) doRemove(DRAWER.placementId, DRAWER.paneIdx);
  });

  // Generate / New scenario / New board
  $('twsGenerate')?.addEventListener('click', openGenerateModal);
  $('twsNewScenario')?.addEventListener('click', openNewScenarioModal);
  $('twsCopyScenario')?.addEventListener('click', openCopyScenarioModal);
  $('twsNewBoard')?.addEventListener('click', openNewBoardModal);
  $('twsSlots')?.addEventListener('click', openSlotEditorModal);
  $('twsElectives')?.addEventListener('click', openElectivesModal);
  $('twsBlockMode')?.addEventListener('click', toggleBlockMode);

  // Sidebar toggle + search
  $('twsSidebarToggle')?.addEventListener('click', () => toggleSidebar());
  $('twsAddCourse')?.addEventListener('click', () => openSplitCourseEditor());
  $('twsSearch')?.addEventListener('input', (e) => {
    S.search = e.target.value || '';
    for (let i = 0; i < paneCount(); i++) renderPane(i);
    if (SB.open) renderSidebar();
    refreshSplitSearch();
  });
  $('twsSectionSearch')?.addEventListener('input', (e) => {
    SB.search = e.target.value;
    renderSidebar();
  });

  // Generic modal close
  $('twsModalClose')?.addEventListener('click', (e) => {
    e.preventDefault();
    closeModal();
  });
  $('twsModalBackdrop')?.addEventListener('click', (e) => {
    e.preventDefault();
    closeModal();
  });

  // Right panel toggle + tabs
  $('twsRpanelToggle')?.addEventListener('click', () => toggleRpanel());
  $('twsRpanelClose')?.addEventListener('click', () => closeRpanel({ focusTrigger: true }));
  document.querySelectorAll('.tws-rpanel-tab').forEach(t => {
    t.addEventListener('click', () => setRpanelTab(t.dataset.tab));
    t.addEventListener('keydown', (e) => {
      if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); setRpanelTab(t.dataset.tab); }
    });
  });

  // Bottom panel — handle toggles open/collapsed, tabs switch
  $('twsBpanelHandle')?.addEventListener('click', (e) => {
    // Clicking a tab shouldn't toggle the collapsed state, only switch tab
    if (e.target.closest('.tws-bpanel-tab')) return;
    toggleBpanel();
  });
  document.querySelectorAll('.tws-bpanel-tab').forEach(t => {
    t.addEventListener('click', (e) => {
      e.stopPropagation();
      setBpanelTab(t.dataset.tab);
    });
  });
  $('twsClose').addEventListener('click', confirmCloseSplitWorkspace);
  // Matrix layout picker — trigger toggles dropdown, matrix shows
  // hover-preview, click commits.
  initLayoutMatrix();
  // Sync-scroll / hover / slot — pure UI toggles; functional wiring
  // for sync-scroll / sync-slot is a follow-up. Click just flips .on.
  document.querySelectorAll('#twsSyncToggle .tg').forEach(tg => {
    tg.addEventListener('click', () => tg.classList.toggle('on'));
  });
  // Group by student groups, programme lanes or section number (display only).
  document.querySelectorAll('#twsGroupByToggle [data-group-by]').forEach(button => {
    button.addEventListener('click', () => setSplitGroupBy(button.dataset.groupBy));
  });
  syncSplitGroupBy();
  // Show labs / Lecture-only — hides lab-block in each pane when
  // "Lecture only" is selected.
  document.querySelectorAll('#twsLabToggle .tg').forEach(tg => {
    tg.addEventListener('click', () => {
      document.querySelectorAll('#twsLabToggle .tg').forEach(t => t.classList.toggle('on', t === tg));
      const hideLabs = tg.dataset.lab === 'hide';
      document.querySelectorAll('.tws-pane .lab-block').forEach(lb => {
        lb.style.display = hideLabs ? 'none' : '';
      });
    });
  });
  document.querySelectorAll('.tws-preset').forEach(b => {
    b.addEventListener('click', () => applyPreset(b.dataset.preset));
  });
  document.addEventListener('keydown', (e) => {
    // The keys of an open dialog (Change time, Add course) are its own.
    if (document.querySelector('dialog[open]')) return;
    // Skip when typing in an input/select/textarea
    const tag = (e.target && e.target.tagName) || '';
    const typing = tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'SELECT' || e.target?.isContentEditable;

    if (e.key === 'Escape') {
      if (hasOpenDetailsMenu()) { closeOpenDetailsMenus(); return; }
      if (_modalOpen) { closeModal(); return; }
      if ($('twsDrawer').classList.contains('open')) { closeDrawer(); return; }
      if (SPLIT_KEYS?.putDown()) return;
      if (clearPlacementSelection()) return;
      if (RP.open) { closeRpanel(); return; }
      confirmCloseSplitWorkspace();
      return;
    }
    // Undo / redo — Ctrl+Z, Ctrl+Shift+Z / Ctrl+Y
    if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'z') {
      e.preventDefault();
      if (e.shiftKey) doRedo(); else doUndo();
      return;
    }
    if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'y') {
      e.preventDefault();
      doRedo();
      return;
    }

    if (typing) return;

    // Placement-level shortcuts — target is the time the keyboard is on and
    // nothing else, whatever is selected; away from the grids the drawer's
    // placement if open, else the currently selected cell's placement.
    const held = SPLIT_KEYS?.target(e);
    const pid = held ? held.id : DRAWER.placementId != null ? DRAWER.placementId : S.selectedPlacementId;
    const pidx = held ? held.idx : DRAWER.placementId != null ? DRAWER.paneIdx : S.selectedPaneIdx;
    const removes = e.key === 'Delete' || e.key === 'Backspace';
    const locks = held ? held.lock : e.key === 'l';
    const times = !e.ctrlKey && !e.altKey && !e.metaKey && !e.shiftKey && window.UXControls?.letterOf(e) === 'T';
    if (held?.refuse && (removes || locks || times)) {
      e.preventDefault();
      held.refuse();
      return;
    }
    if (removes && pid != null) {
      e.preventDefault();
      doRemove(pid, pidx);
      return;
    }
    if (locks && pid != null) {
      // Lowercase L toggles lock on the targeted placement
      e.preventDefault();
      doToggleLock(pid, pidx, e);
      return;
    }
    if (times && pid != null) {
      e.preventDefault();
      openSplitTimeDialog(pid, () => paneEl(pidx)?.querySelector(`.cell[data-placement-id="${pid}"]`));
      return;
    }

    if (e.key >= '1' && e.key <= '4') {
      const idx = parseInt(e.key) - 1;
      paneEl(idx)?.scrollIntoView({ block: 'center' });
    } else if (e.key === 'L') {
      // Uppercase L (Shift+L) cycles common layouts. Keeps lowercase
      // 'l' free for per-cell lock. Respects viewport caps.
      const cycle = [[1,1],[2,1],[2,2],[3,2],[3,3]];
      const cur = cycle.findIndex(([c,r]) => c === S.cols && r === S.rows);
      const maxC = viewportMaxCols(), maxR = viewportMaxRows();
      for (let step = 1; step <= cycle.length; step++) {
        const [c,r] = cycle[(cur + step) % cycle.length];
        if (c <= maxC && r <= maxR) { applyLayout(c, r); break; }
      }
    } else if (e.key === 'i' || e.key === 'I') {
      // Toggle right inspector panel
      toggleRpanel();
    } else if (e.key === 'd' || e.key === 'D') {
      // Toggle bottom demand panel
      toggleBpanel();
    } else if (e.key === 's' || e.key === 'S') {
      // Toggle left sections sidebar
      toggleSidebar();
    }
  });
  // Seed initial 2×2 layout so the hidden-attr is applied consistently on
  // panes 4..15 (HTML defaults only hide 6..15, and --tws-cols/--tws-rows
  // defaults need the class on .tws-quad to match).
  applyLayout(S.cols, S.rows);
  for (let i = 0; i < paneCount(); i++) renderPaneEmpty(i);
  loadScenarios();
})();

// Fully self-contained — no globals leak onto window.
