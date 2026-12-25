/* ══════════════════════════════════════════════════════════════════
   Timetable Workspace — Client-Side Logic
   ══════════════════════════════════════════════════════════════════ */

/* The template's value, not the identifier in quotes.
 *
 * `'LANGUAGE_CODE' === 'ar'` is false for everyone, which pinned all 145 uses
 * of IS_AR — and the whole 27-entry `T` dictionary below — to the English arm.
 * This screen has never rendered in Arabic. Both sibling files
 * (page-timetable-workspace-split.js, page-exam-timetable.js) already read the
 * bare reference; only this one quoted it. `typeof` for the same reason as
 * page-advisor-portfolio.js: a missing template block must degrade to English,
 * not throw at the top level and take the page's JavaScript with it.
 */
const IS_AR = (typeof LANGUAGE_CODE === 'string' ? LANGUAGE_CODE : 'en') === 'ar';
const T = {
  draft: IS_AR ? 'مسودة' : 'Draft',
  published: IS_AR ? 'منشور' : 'Published',
  selectScenario: IS_AR ? 'اختر سيناريو' : 'Select Scenario',
  createScenario: IS_AR ? 'إنشاء سيناريو' : 'Create Scenario',
  scenarioName: IS_AR ? 'اسم السيناريو' : 'Scenario name',
  createBoard: IS_AR ? 'إنشاء لوحة' : 'Create Board',
  boardLabel: IS_AR ? 'اسم اللوحة' : 'Board label',
  placed: IS_AR ? 'موضوعة' : 'Placed',
  publishConfirm: IS_AR ? 'هل تريد نشر هذا السيناريو؟' : 'Publish this scenario?',
  published_ok: IS_AR ? 'تم النشر' : 'Published successfully',
  lockHelp: IS_AR ? 'يثبّت أيام وأوقات هذه الشعبة؛ ويمكن تغيير القاعة.' : "Keeps this section's days and times; its room can still change.",
  publish: IS_AR ? 'نشر' : 'Publish',
  checking: IS_AR ? 'جارٍ التحقق…' : 'Checking…',
};

const $ = id => document.getElementById(id);

const DAYS = ['SUN', 'MON', 'TUE', 'WED', 'THU'];
const DAY_LABELS = IS_AR
  ? ['الأحد', 'الاثنين', 'الثلاثاء', 'الأربعاء', 'الخميس']
  : ['Sun', 'Mon', 'Tue', 'Wed', 'Thu'];

/* ── State ── */
const TW = {
  scenarioId: null,
  scenario: null,
  boardId: null,
  boards: [],
  placements: [],
  conflicts: {},
  conflictsBoardId: null,
  unplacedSections: [],
  undoStack: [],
  redoStack: [],
  selectedPlacementId: null,
  capacityData: null,
  generatedPlan: null,       // section plan from generate
  sectionBudget: null,       // budget per course
  studentSummary: null,      // student classification summary
  // The plan lens, from the quality read (6d): see resetPlanLens and takeLens.
  planLens: {
    plans: [],
    courses: {},
    sections: {},
    loaded: false,
  },
  // How the board groups its sections: 'groups' (student groups), 'programme'
  // or 'section' (the user's choice, kept in this browser; boardGrouping says
  // what is drawn).
  // Programme lanes (owner 2026-12-01; display only): the lanes the board is
  // sorted by (a snapshot that never moves while
  // the user edits: see takeLanes); whether the next answer re-sorts; whether
  // the last read could not bring lanes, or a Re-sort could not (the last
  // sort stays); the lane shown alone (null: all); and which control of
  // the lanes toolbar is its Tab stop (syncLaneTools).
  groupBy: readGroupBy(),
  // "With Shared" (PR 4): the Shared sections this lane's students also take,
  // drawn for reference in a programme lane shown alone; and the term sections
  // drawn that way in the board's last draw (never movable).
  withShared: readWithShared(),
  overlayIds: new Set(),
  lanes: null,
  lanesResort: false,
  lanesFailed: false,
  lanesResortFailed: false,
  laneFocus: null,
  laneToolKey: '',
  // The group of the lane shown alone that is shown alone (1 = G1; null: all).
  laneGroup: null,
  // Each lane's groups, packed as the board is drawn (packLane).
  cohorts: new Map(),
  // Student groups (owner 2026-12-22; display only): what the server chose
  // (readStudentGroups); the group shown alone (its key; null: all); the
  // classes the last draw took from other boards, by placement id; how many
  // cards it gave each meeting (a section several groups use has one in
  // each); and the board it drew.
  studentGroups: noStudentGroups(),
  groupFocus: null,
  away: new Map(),
  cardCopies: new Map(),
  drawnBoardId: null,
  // The programmes (and SHARED) the board's cards were last dimmed by from
  // roles that described the data (lensView's 'updating').
  lensKeyShown: '',
  // The tables the user opened while the filter folds them ({group}|{kind}):
  // page memory for one board and one text, never stored (design record
  // §7.2 item 6, 6c). `foldScope` is the board and text it holds for.
  foldOpen: new Set(),
  foldScope: '',
  // Every successful write bumps this. Scenario-wide reads (quality, publish
  // readiness) are cached against it, so switching boards never recomputes them.
  dataVersion: 0,
  qualityVersion: -1,
  // The best seating while it is applied (the strip's Best seating toggle):
  // `{ scenarioId, version, data }`, the answer of /scenarios/<id>/best-seating/
  // for that scenario and data version, so any write sets it aside
  // (appliedBestSeating). `bestSeatingRead`: its read in flight, if any.
  bestSeating: null,
  bestSeatingRead: null,
  readiness: null,
  readinessVersion: -1,
  // Block-slots mode: an empty cell blocks or unblocks itself, a day name its
  // whole day and a period header its whole period (scenario.blocked_slots,
  // which every engine and the publish check obey).
  blockMode: false,
};

/* Block-slots mode's words (the split view says the same). Times are isolated
   so an Arabic sentence keeps them in reading order. */
const BLOCK_WORDS = IS_AR ? {
  modeOn: 'وضع الحجب مُفعّل — انقر خانة فارغة أو اسم يوم أو رأس فترة لحجبها.',
  modeOff: 'تم إيقاف وضع الحجب.',
  menuStart: 'حجب الخانات',
  menuStartDesc: 'خانات يتركها المخطِّط فارغة',
  menuStop: 'إنهاء حجب الخانات',
  menuStopDesc: 'تبقى الخانات المحجوبة محجوبة',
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
  periodDone: (range, blocked) => (blocked
    ? `تم حجب الفترة ⁦${range}⁩ في كل الأيام.`
    : `تم رفع الحجب عن الفترة ⁦${range}⁩ في كل الأيام.`),
  occupied: n => ` اللقاءات الموجودة في الخانات المحجوبة: ${n}، وتظهر «في وقت محجوب» حتى تُنقل.`,
} : {
  modeOn: 'Block mode on — click an empty cell, a day name or a period header to block it.',
  modeOff: 'Block mode off.',
  menuStart: 'Block slots',
  menuStartDesc: 'Cells the planner leaves free',
  menuStop: 'Stop blocking slots',
  menuStopDesc: 'Blocked cells stay blocked',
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

/* ── Keyboard (design record §7.3, 5a) ──
   The board and the required-sections list are each ONE tab stop
   (UXControls.roving): arrows move over the cards (and the empty cells), ↑/↓
   walk the sections stacked at one time, Enter selects (Selection shows it),
   Escape clears the selection, M moves the card's meeting (5e), R changes
   its room (5c) and L puts its section in a programme lane (display only;
   this map is the only listener that reads M, R or L). The keys
   line under each shows while
   the keyboard is there; what a key did is said in #twBoardStatus, outside
   both panes (a collapsed inspector would silence its own status line).
   A table the filter folds is one stop, its fold toggle (6c): Enter (the
   button's own) opens it, and ↓ goes on into the table. */
const boardNav = window.UXControls?.roving?.($('twGrid'), {
  stop: '.tw-card, .tw-fold-toggle',
  hint: $('twGridKeys'),
  initial: () => (TW.selectedPlacementId ? `placement:${TW.selectedPlacementId}` : ''),
  activate: stop => {
    if (stop.matches('.tw-card')) selectCardFromKeyboard(stop);
    // Block mode: Enter on an empty cell blocks or unblocks it, as a click does.
    else if (TW.blockMode && stop.matches('.tw-cell[data-day][data-start]')) toggleBlockedCell(stop.dataset.day, stop.dataset.start);
  },
  keys: { Escape: () => clearSelectionFromKeyboard(), M: card => runCardKey('move', card), R: card => runCardKey('room', card), L: card => runCardKey('lane', card), G: card => runCardKey('group', card) },
});
const listNav = window.UXControls?.roving?.($('twSectionList'), {
  hint: $('twListKeys'),
  activate: cell => activateListRow(cell),
});

function announceBoard(text) {
  const status = $('twBoardStatus');
  if (!status) return;
  status.textContent = '';
  status.textContent = text;
}

/* Enter on a card: selected, as a click does; the keyboard stays on the card. */
function selectCardFromKeyboard(card) {
  card.click();
  const p = drawnPlacement(card.dataset.placementId);
  if (!p) return;
  const what = `\u2066${p.course_code} ${p.section}\u2069`;
  announceBoard(IS_AR ? `حُدِّدت الشعبة ${what}؛ تفاصيلها في تبويب «التحديد».` : `${what} selected; its details are in Selection.`);
}

/* Escape on the board: the selection is cleared when there is one; otherwise
   the key is not the board's (it passes through). */
function clearSelectionFromKeyboard() {
  if (!TW.selectedPlacementId) return false;
  TW.selectedPlacementId = null;
  markSelection();
  redrawSelection();
  announceBoard(IS_AR ? 'أُلغي التحديد.' : 'Selection cleared.');
  return true;
}

/* Enter on a list row (or a click on its "Place…"): a complete course says
   so; an English row opens its weekly pattern; a row of the unplaced list
   says how to place it (keyboard placement needs a section budget); any
   other row opens Place… (5f) through the seam, the row its origin. */
function activateListRow(cell) {
  if (cell.getAttribute('aria-disabled') === 'true') {
    announceBoard(PLACE_WORDS.allPlaced(isolatedText(cell.dataset.course || '')));
    return;
  }
  if (typeof cell._twEnglish === 'function') {
    if (!workspaceCanEdit()) {
      announceBoard(TW.scenario?.status === 'published' ? REFUSAL.published
        : viewOnlyScenario() ? REFUSAL.viewOnly : REFUSAL.busy);
      return;
    }
    // Back on the list after the chooser, unless the user went elsewhere.
    Promise.resolve(cell._twEnglish()).finally(() => {
      const active = document.activeElement;
      if (!active || active === document.body || $('twSectionList').contains(active)) listNav?.restore();
    });
    return;
  }
  if (String(cell.dataset.focusKey || '').startsWith('ts:') || !cell._twPlace) {
    announceBoard(PLACE_WORDS.needsBudget);
    return;
  }
  TW.keyActions.place(cell._twPlace, { origin: cell.dataset.focusKey });
}

/* ── Card actions: one gate, one seam (design record §7.3.2, 5c, 5e) ──
   Move (M on a card, or Selection's Move…) and Change room (R, or
   Selection's button) go through TW.keyActions[kind](placement, {origin})
   after one gate, whose words are the same wherever it refuses; Place… (a
   list row, or a drop of a course that meets more than once a week) goes
   through TW.keyActions.place(request, {origin}) after the gate's parts
   that apply to a section not placed yet (5f).
   `origin` is a focus key, never a node: the page may draw the card or the
   button again while a dialog is open, and the keyboard goes back to
   whatever answers to that key when it closes. */
const REFUSAL = {
  published: IS_AR ? 'هذا السيناريو منشور ولا يمكن تعديله.' : 'This scenario is published and read-only.',
  viewOnly: globalThis.TimetableAccess?.viewOnlyWords() || '',
  loading: IS_AR ? 'اللوحة ما زالت قيد التحميل.' : 'The board is still loading.',
  job: IS_AR ? 'مهمة المخطِّط قيد التشغيل؛ يمكن التعديل بعد انتهائها.' : 'A planner job is running; edits wait until it ends.',
  busy: IS_AR ? 'انتظر انتهاء العملية الحالية.' : 'Wait for the current operation to finish.',
  external: IS_AR ? 'يملك سيناريو آخر وقت هذه الشعبة وقاعتها؛ عدّلها هناك.' : "Another scenario owns this section's time and room; change it there.",
  locked: IS_AR ? 'وقت هذه الشعبة مقفل. افتح قفل الوقت لنقلها؛ ويمكن تغيير قاعتها.' : "This section's time is locked. Unlock its time to move it; its room can still change.",
  online: IS_AR ? 'هذه الشعبة عن بُعد؛ لا تحتاج إلى قاعة.' : 'This section is online; it needs no room.',
  noRoom: IS_AR ? 'هذه الشعبة لا تحتاج إلى قاعة.' : 'This section needs no room.',
  overlay: IS_AR ? 'هذه الشعبة المشتركة معروضة للاطلاع. اعرض مسار المشتركة لتعديلها.' : 'This Shared section is shown for reference. Show the Shared lane to change it.',
  noLanes: IS_AR ? 'جمّع اللوحة حسب البرنامج لوضع الشعب في المسارات.' : 'Group the board by programme to put sections in lanes.',
  studentGroups: IS_AR ? 'مجموعات الطلاب تتبع حاجة الطلاب. جمّع اللوحة حسب البرنامج لوضع الشعب في المسارات أو المجموعات يدوياً.' : 'Student groups follow what the students need. Group the board by programme to put sections in lanes or groups by hand.',
  away: IS_AR ? 'هذا اللقاء على لوحة أخرى؛ افتح تلك اللوحة لتعديله.' : 'This class is on another board; open that board to change it.',
};
// Not this section's action at all: Selection draws no button for it.
const NOT_APPLICABLE = new Set(['online', 'noRoom']);

/* The server's refusals of a write that the page says in its own words
   (stage 3, B1), wherever they land: twFetch's toast, or a dialog's line. A
   section another scenario owns (Remove, Undo of a create; Move and a
   pattern switch too) says where to change it, as the card's gate does; a
   section label already placed in the scenario (a create, Redo) names the
   section and the first free label the server found. '' for any other
   refusal: the server's own message is said then, as before.
   Split view has a copy (page-timetable-workspace-split.js), pinned to this
   one by the test "classic and split say the same words…" until stage 3
   gives the words one home (E2's timetable-section-labels.js, D5's
   timetable-remove-flow.js), which deletes both copies and that test. */
function serverRefusalWords(error) {
  const code = error && typeof error === 'object' ? error.code : '';
  if (code === 'PLACEMENT_EXTERNALLY_OWNED') return REFUSAL.external;
  if (code !== 'SECTION_LABEL_IN_USE') return '';
  const { course_code: course = '', label = '', next_free: next = '' } = error.details || {};
  // One isolate around the pair, so Arabic never shows it as “S1 CS112”.
  const pair = [course, label].filter(Boolean).join(' ');
  const name = pair ? isolatedText(pair) : '';
  if (IS_AR) {
    const placed = name ? `الشعبة ${name} موضوعة بالفعل في هذا السيناريو.` : 'هذه الشعبة موضوعة بالفعل في هذا السيناريو.';
    return next ? `${placed} أول شعبة متاحة: ${isolatedText(next)}.` : placed;
  }
  const placed = `${name || 'This section'} is already placed in this scenario.`;
  return next ? `${placed} The next free section is ${isolatedText(next)}.` : placed;
}

/* '' or {code, text}; the first rule that applies wins. A write in flight or
   a board refresh never refuses: opening a dialog only reads, and its commit
   waits for them on its own (busy, through data-tw-mutation). A time lock
   holds Move only: a lock freezes days and times, never the room. */
/* A Shared section drawn in a programme lane for reference (With Shared). */
function isOverlayPlacement(p) {
  return Boolean(p && TW.overlayIds?.has(p.term_section_id));
}
/* A meeting drawn on the board: its own, or one a student group takes from
   another board (TW.away). */
function drawnPlacement(id) {
  return TW.placements.find(row => String(row.id) === String(id)) || TW.away.get(Number(id)) || null;
}
/* Every meeting drawn, each once: what the filter dims and counts. */
const drawnMeetings = () => [...TW.placements, ...TW.away.values()];
function cardActionRefusal(kind, p) {
  let code = '';
  if (TW.scenario?.status === 'published') code = 'published';
  else if (viewOnlyScenario()) code = 'viewOnly';
  else if (!TW.boardId || TW.loadedBoardId !== TW.boardId) code = 'loading';
  else if (ACTIVE_PLANNER_STATUSES.has(TW.plannerJob?.status)) code = 'job';
  // A Shared section drawn in a programme lane for reference (With Shared):
  // only its lane can change here.
  else if (kind !== 'lane' && kind !== 'place' && p && TW.overlayIds?.has(p.term_section_id)) code = 'overlay';
  else if (p && TW.away.has(p.id)) code = 'away';
  // A lane is display only: it changes nothing another scenario owns.
  else if ((kind === 'lane' || kind === 'group') && !boardLanes()) code = boardStudentGroups() ? 'studentGroups' : 'noLanes';
  else if (kind !== 'lane' && kind !== 'group' && p?.shared_with_other_scenario) code = 'external';
  else if (kind === 'move' && p?.is_locked) code = 'locked';
  else if (kind === 'room' && p?.is_online) code = 'online';
  else if (kind === 'room' && p?.needs_room === false) code = 'noRoom';
  return code ? { code, text: REFUSAL[code] } : '';
}

/* Any dialog: a template one, the shared `dlg` ones or the English chooser.
   Keys and dialog openers wait for it to close. */
function anyDialogOpen() {
  return Boolean(TW.englishPicker || document.querySelector('dialog[open], .dlg-backdrop'));
}

/* A letter key on a board stop. False leaves the key alone: a dialog is
   open, the stop is an empty cell, or the action is not built yet. A refusal
   is a toast — no dialog is open to say it in. */
function runCardKey(kind, card) {
  if (anyDialogOpen()) return false;
  const p = drawnPlacement(card.dataset.placementId);
  const action = TW.keyActions?.[kind];
  if (!p || typeof action !== 'function') return false;
  const refusal = cardActionRefusal(kind, p);
  if (refusal) {
    notify.warning(refusal.text);
    return true;
  }
  action(p, { origin: card.dataset.focusKey });
  return true;
}
/* The board's stop on a meeting: the card the keyboard is on, when it is one
   of the meeting's (a student group each), else the meeting's first. */
function cardStop(id) {
  const now = boardNav?.active() || '';
  return now.startsWith(`placement:${id}@`) ? now : `placement:${id}`;
}
TW.keyActions = {
  move: (p, options) => openMoveDialog(p, options),
  room: (p, options) => openRoomDialog(p, options),
  lane: (p, options) => openLaneDialog(p, options),
  group: (p, options) => openGroupDialog(p, options),
  capacity: (p, options) => openCapacityDialog(p, options),
  place: (request, options) => openPlaceDialog(request, options),
};

/* The element an origin key names now, else its region's own stop (or the
   inspector body, which takes the keyboard). */
function resolveOrigin(origin) {
  const key = String(origin || '');
  if (key.startsWith('placement:')) return boardNav?.element(key) || boardNav?.element() || null;
  if (key.startsWith('place:') || key.startsWith('ts:')) return listNav?.element(key) || listNav?.element() || null;
  const sel = /^sel:([^:]+):(.+)$/.exec(key);
  if (!sel) return null;
  const body = $('twRightBody');
  return [...body.querySelectorAll('[data-focus-key][data-placement-id]')]
    .find(element => element.dataset.focusKey === sel[1] && element.dataset.placementId === sel[2]) || body;
}

/* Why the page cannot write now, in the gate's words (a key of REFUSAL), or ''. */
function writeHold() {
  if (TW.scenario?.status === 'published') return 'published';
  if (viewOnlyScenario()) return 'viewOnly';
  if (ACTIVE_PLANNER_STATUSES.has(TW.plannerJob?.status)) return 'job';
  return workspaceCanEdit() ? '' : 'busy';
}

/* A dialog's commit (contract C): {data}, or {code, status, error} for
   every failure (status 0: no answer was read; `error` the server's own
   {code, message, details}, or null), with nothing toasted (a toast behind
   a modal is never seen). The keyboard goes
   to the chosen row first, since the commit button turns off as the write
   starts. twFetch's own busy guard would toast, so the hold is checked here
   and answered as a code like any refusal. */
async function dialogWrite(dialog, url, body) {
  const hold = writeHold();
  if (hold) return { code: hold };
  (dialog.querySelector('input[type="radio"]:checked') || dialog.querySelector('.ux-choice-list'))?.focus({ preventScroll: true });
  let code = '', failed = 0, error = null;
  const data = await twFetch(url, {
    method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body), _quiet: true,
    _onError: (answer, status) => {
      code = answer?.error?.code || (answer ? String(status) : 'NETWORK');
      failed = Number(status) || 0;
      // The slot dialog marks the fields a VALIDATION_SLOTS answer names
      // and reviews a confirmation's list: both are in the server's error.
      error = answer?.error && typeof answer.error === 'object' ? answer.error : null;
      return true;
    },
  });
  return data ? { data } : { code: code || 'NETWORK', status: failed, error };
}

/* What a dialog's work came to: in its alert line while it is open. Once the
   user has left it (Escape while its write was out, D17a), in the alert line
   of the helper dialog open now, if any, since a toast behind a modal is
   never seen (D17); else a toast. A helper dialog says what it is about
   (`data-tw-about`, as `placement:<id>`), and the same dialog may be open on
   another meeting by then: in a dialog about anything but `about.key`, the
   words lead with `about.name` (the same form in Arabic), so they never read
   as that dialog's own. The line takes the tone, so a saved change never
   reads as a refusal. Clearing is only ever about the dialog itself. */
function dialogSay(dialog, text, tone = 'warning', about = null) {
  const open = sayingDialog(dialog, text);
  const line = open?.querySelector('[role="alert"]');
  if (line) {
    line.textContent = text && about && open.dataset.twAbout !== about.key ? `${about.name}: ${text}` : text;
    line.hidden = !text;
    line.dataset.tone = tone;
    return;
  }
  if (text) notify[tone](text);
}
/* The helper dialog whose alert line would carry `text` (dialogSay's
   choice), or null when it would be a toast. */
function sayingDialog(dialog, text) {
  const shown = element => Boolean(element && window.UXControls?.dialog?.isOpen(element));
  const open = shown(dialog) ? dialog : text ? [...document.querySelectorAll('dialog[open]')].find(shown) : null;
  return open?.querySelector('[role="alert"]') ? open : null;
}

/* Preview reads (contract E): one request in flight per key, which a second
   open joins; none is aborted (the server's preview lane frees its token
   only when the view returns). An answer is kept for the data version it was
   read at, until a board answer arrives (selectBoard drops the settled
   ones); `fresh` (Retry, Check again) skips a kept answer but still joins a
   read in flight. A failure is not kept: the next open asks again. Each
   read answers {data} or {code, status}. */
const PREVIEW = new Map();
function previewRead(key, url, { fresh = false } = {}) {
  const memo = `${key}|${TW.dataVersion}`;
  const known = PREVIEW.get(memo);
  if (known && (!known.settled || !fresh)) return known.promise;
  const entry = { settled: false, promise: null };
  let failure = null;
  entry.promise = twFetch(url, {
    _quiet: true,
    _onError: (body, status) => {
      failure = { code: body?.error?.code || body?.code || (status ? String(status) : 'NETWORK'), status };
      return true;
    },
  }).then(data => {
    entry.settled = true;
    if (data) return { data };
    if (PREVIEW.get(memo) === entry) PREVIEW.delete(memo);
    return failure || { code: 'NETWORK', status: 0 };
  });
  PREVIEW.set(memo, entry);
  return entry.promise;
}
function dropSettledPreviews() {
  PREVIEW.forEach((entry, memo) => { if (entry.settled) PREVIEW.delete(memo); });
}

// Expose workspace state for the PR8 async-job UI adapter (reads
// TW.scenarioId at submit time so the Run-in-background card targets
// whatever scenario the registrar currently has active).
window.TW = TW;

/* One owner for operations that can replace timetable rows. Read-only board
 * inspection and export remain available while the owner finishes. State is
 * derived afresh when controls are rendered, so a newly rendered Lock button
 * cannot escape the same guard and published scenarios never become editable. */
const TW_ACTIVITY = { owner: null, writes: 0, adapterPending: false, refresh: false, loading: 0, boardLoading: 0 };
let scenarioListRevision = 0;
const ACTIVE_PLANNER_STATUSES = new Set(['queued', 'running', 'unknown']);
function workspaceBusy() {
  return Boolean(TW_ACTIVITY.owner || TW_ACTIVITY.writes || TW_ACTIVITY.adapterPending
    || TW_ACTIVITY.refresh || TW_ACTIVITY.loading || TW_ACTIVITY.boardLoading || ACTIVE_PLANNER_STATUSES.has(TW.plannerJob?.status));
}
function viewOnlyScenario() {
  return Boolean(globalThis.TimetableAccess?.viewOnly(TW.scenario));
}
function workspaceCanEdit() {
  return Boolean(TW.scenarioId && TW.scenario?.status !== 'published' && !viewOnlyScenario() && !workspaceBusy());
}
function syncWorkspaceControls() {
  const busy = workspaceBusy();
  TW.busy = busy;
  const editable = workspaceCanEdit();
  if ($('twCopyScenario')) $('twCopyScenario').disabled = !TW.scenarioId || !TW.scenario || busy || viewOnlyScenario();
  if ($('twViewOnly')) $('twViewOnly').hidden = !viewOnlyScenario();
  // Suggest moves is a read, so it stays open on a published scenario. Its
  // menu's caret does too; the optimiser runs in that menu (.tw-opt-item,
  // below) and the Optimise button itself still need an editable scenario.
  ['twSuggestMoves', 'twOptimiseMenu'].forEach(id => {
    if ($(id)) $(id).disabled = !TW.scenarioId || !TW.scenario || busy;
  });
  ['twGenerate', 'twGenerateRun', 'twEmptyGenerate', 'twMapElectives', 'twNewScenario', 'twScenario',
    'twYear', 'twTerm'].forEach(id => {
    if ($(id)) $(id).disabled = busy;
  });
  ['twNewBoard', 'twSlotEdit', 'twOptimise', 'twBlockMode'].forEach(id => {
    if ($(id)) $(id).disabled = !editable;
  });
  // Block mode ends with its scenario, or when the scenario is published (a
  // write in flight, its own included, only pauses the button).
  if (TW.blockMode && (!TW.scenarioId || TW.scenario?.status === 'published' || viewOnlyScenario())) setBlockMode(false, { redraw: false });
  // Nor are there hover block toggles then: the ones drawn go (addBlockToggle).
  if (!blockTogglesDrawn()) document.querySelectorAll('#twGrid .tw-block-toggle').forEach(toggle => toggle.remove());
  if ($('twUndo')) $('twUndo').disabled = !editable || !TW.undoStack.length;
  if ($('twRedo')) $('twRedo').disabled = !editable || !TW.redoStack.length;
  // `data-tw-hold`: a control that is off for its own reason as well (a
  // save in flight, a section another scenario owns) stays off.
  document.querySelectorAll('.tw-opt-item, [data-tw-mutation]').forEach(el => { el.disabled = !editable || el.hasAttribute('data-tw-hold'); });
  document.querySelectorAll('[data-tw-draggable]').forEach(el => { el.draggable = editable && el.dataset.twMovable !== 'false' && !el.classList.contains('locked'); });
  const workspaceEl = document.querySelector('.tw-workspace');
  if (workspaceEl) workspaceEl.dataset.busy = String(busy);
  updateOpenLinks();
  renderPublishState();
  window.dispatchEvent(new CustomEvent('tw:planner-busy', { detail: { busy } }));
  // Selection's actions and an open dialog's commit follow the same state.
  syncSelectionActions();
  syncMoveDialog();
  syncRoomDialog();
  syncPlaceDialog();
  syncSlotDialog();
  syncSuggestDialog();
  // The strip's Best seating toggle is a read: off only while busy.
  renderSeatingToggle();
}

/* The other views of this timetable are real links, so they open in a new tab
   on a middle click, and each carries the scenario (and board) being looked at. */
function workspaceViewHref(path, withBoard = true) {
  const params = new URLSearchParams();
  if (TW.scenarioId) params.set('scenario', String(TW.scenarioId));
  if (withBoard && TW.boardId) params.set('board', String(TW.boardId));
  const query = params.toString();
  return path + (query ? `?${query}` : '');
}
function updateOpenLinks() {
  if ($('twMriPage')) $('twMriPage').href = workspaceViewHref('/timetable-workspace/mri/');
  if ($('twGraphPage')) $('twGraphPage').href = workspaceViewHref('/timetable-workspace/graph/', false);
  if ($('twSplitPage')) $('twSplitPage').href = workspaceViewHref('/timetable-workspace/split/');
}
function beginWorkspaceOperation(kind) {
  if (workspaceBusy()) {
    notify.warning(IS_AR ? 'انتظر انتهاء العملية الحالية.' : 'Wait for the current operation to finish.');
    return null;
  }
  const token = { kind, scenarioId: TW.scenarioId };
  TW_ACTIVITY.owner = token;
  syncWorkspaceControls();
  return token;
}
function finishWorkspaceOperation(token) {
  if (TW_ACTIVITY.owner === token) TW_ACTIVITY.owner = null;
  syncWorkspaceControls();
}
function announcePlannerJob(job, scenarioId, jobId) {
  window.dispatchEvent(new CustomEvent('tw:planner-job', {
    detail: { job, scenarioId, jobId: jobId || job?.job_id, source: 'workspace' },
  }));
}
window.addEventListener('tw:planner-request', event => {
  TW_ACTIVITY.adapterPending = Boolean(event.detail?.pending);
  syncWorkspaceControls();
});
window.addEventListener('tw:planner-job', async event => {
  const { job, scenarioId, source } = event.detail || {};
  if (String(scenarioId) !== String(TW.scenarioId)) return;
  const previous = TW.plannerJob;
  if (previous && job && previous.job_id === job.job_id
      && !ACTIVE_PLANNER_STATUSES.has(previous.status) && ACTIVE_PLANNER_STATUSES.has(job.status)) return;
  // A late poll from an older job must never replace a newly submitted job.
  if (previous && job && previous.job_id !== job.job_id
      && ACTIVE_PLANNER_STATUSES.has(previous.status)) return;
  TW.plannerJob = job || null;
  if (source !== 'workspace' && job && !ACTIVE_PLANNER_STATUSES.has(job.status)
      && previous && ACTIVE_PLANNER_STATUSES.has(previous.status) && !TW_ACTIVITY.owner) {
    TW_ACTIVITY.refresh = true;
    syncWorkspaceControls();
    TW.undoStack = []; TW.redoStack = [];
    try { await onScenarioChange(); } finally { TW_ACTIVITY.refresh = false; }
  }
  syncWorkspaceControls();
});

/* ── API ── */
async function twFetch(url, opts = {}) {
  // `_quiet`: a background read whose failure only means "unknown" — no toast.
  // `_changed(body)`: a write the server answers "nothing changed" leaves the
  // data version, so every answer read before it stays current.
  // `_onError(body, status)`: a caller that can say more than a toast takes
  // the failure instead (true = handled: no toast). It hears of every
  // failure the server or the network gives, since a dialog keeps its
  // messages inside itself (a toast behind a modal is never seen): `body` is
  // null when a refusal is not JSON (a proxy's error page); status 0 means
  // no answer could be read — the request failed, or a success came back
  // that is not JSON (an expired session's login page).
  // It does not hear the local busy guard below, which toasts and returns
  // null before any request is made. Today's callers without a template
  // dialog (publish, a drop) use no dialog or the page's `dlg` ones, which
  // sit under the toasts and leave them announced, so that toast is seen.
  // A template <dialog> opened modal
  // (UXControls.dialog) is in the top layer, over every toast: it keeps its
  // commit off while the workspace is busy (data-tw-mutation, which
  // syncWorkspaceControls turns off) and checks workspaceCanEdit() before it
  // writes, or it gets null with nothing said inside it.
  // It is asked at most once. A handler that throws has not handled the
  // failure: the slip is logged, and the toast follows as if there were no
  // handler (the server's message; none for a quiet request).
  const { _workspaceToken, _onError, _quiet, _changed, ...requestOptions } = opts;
  let asked = false;
  const handled = (body, status) => {
    if (asked || typeof _onError !== 'function') return false;
    asked = true;
    try {
      return Boolean(_onError(body, status));
    } catch (slip) {
      console.error('[twFetch] the _onError handler threw', slip);
      return false;
    }
  };
  const writes = !['GET', 'HEAD'].includes((opts.method || 'GET').toUpperCase());
  if (writes && workspaceBusy() && (!TW_ACTIVITY.owner || _workspaceToken !== TW_ACTIVITY.owner)) {
    notify.warning(IS_AR ? 'الجدول قيد التحديث؛ انتظر انتهاء العملية.' : 'The timetable is being updated; wait for the operation to finish.');
    return null;
  }
  const held = writes ? globalThis.TimetableAccess?.holdsBack(TW.scenario, url) : '';
  if (held) {
    if (!handled({ error: { code: 'VIEW_ONLY', message: held } }, 403) && !_quiet) notify.warning(held);
    return null;
  }
  if (writes) { TW_ACTIVITY.writes++; syncWorkspaceControls(); }
  // The error words come from our {ok, error: {code, message}} format
  try {
    let response = await fetch(url, _injectCsrf(requestOptions));
    let busyBody = null;
    // A heavy preview (slot candidates) refused because the server's preview
    // lane is full is asked again after Retry-After; a read is safe to repeat.
    for (let attempt = 0; !writes && response.status === 503 && attempt < 6; attempt++) {
      try { busyBody = await response.json(); } catch { busyBody = null; }
      if (busyBody?.code !== 'SERVER_BUSY' && busyBody?.error?.code !== 'SERVER_BUSY') break;
      const seconds = Number(response.headers?.get?.('Retry-After')) || 2;
      await new Promise(resolve => setTimeout(resolve, Math.min(30, Math.max(1, seconds)) * 1000));
      busyBody = null;
      response = await fetch(url, _injectCsrf(requestOptions));
    }
    if (!response.ok) {
      // The retry loop above may have read the body already (a body is read
      // once). One that is not JSON reads as null.
      let d = busyBody;
      if (!d) { try { d = await response.json(); } catch { d = null; } }
      const e = d?.error;
      // A planner job holding the scenario is announced before the caller
      // takes the refusal: a dialog that says "busy" in its own words, or a
      // quiet request, still leaves the page showing the job and holding edits.
      if (e?.code === 'SCENARIO_BUSY' && e.details?.active_job) {
        announcePlannerJob(e.details.active_job, e.details.scenario_id, e.details.active_job.job_id);
      }
      // The end of the session is said by its own notice, inside an open
      // dialog too; the caller hears of it like any failure.
      const failure = window.TimetableRequestFailure?.read(response, d);
      // Publish lists the server's blockers; a dialog keeps the refusal inside itself.
      if (handled(d, response.status)) return null;
      if (_quiet || failure?.ended) return null;
      // A rule's refusal the page words itself is a warning (B1); any other
      // failure is the server's own message.
      const worded = serverRefusalWords(e);
      if (worded) {
        notify.warning(worded);
        return null;
      }
      let msg = (e && typeof e === 'object') ? (e.message || e.code || JSON.stringify(e)) : (e || d?.message || failure?.text || `${response.status}`);
      const seedLabel = runSeedText(e?.details || d);
      if (seedLabel) msg += ` · ${seedLabel}`;
      notify.error(msg);
      return null;
    }
    const body = await response.json();
    if (writes && (typeof _changed !== 'function' || _changed(body))) TW.dataVersion++;
    return body;
  } catch (err) {
    // No answer could be read: fetch rejected (offline, the connection
    // dropped), or a 2xx came back whose body is not JSON. fetch follows a
    // redirect, so a session that expired mid-request lands here with the
    // login page's HTML under a 200. Either way there is no refusal to hand
    // over, and _onError(null, 0) is the intended answer.
    const failure = window.TimetableRequestFailure?.read(null, null, err);
    if (handled(null, 0)) return null;
    if (!_quiet && !failure?.ended) notify.error(failure?.text || err.message || String(err));
    return null;
  } finally {
    if (writes) { TW_ACTIVITY.writes--; syncWorkspaceControls(); }
  }
}

const _sleep = ms => new Promise(r => setTimeout(r, ms));

/* Poll an async planner job until it reaches a terminal status. Uses a raw
   fetch (not twFetch) so transient poll blips don't spam error toasts during a
   long solve. Calls onTick(job, elapsedMs) each poll for progress UI. */
/* Losing contact does not prove a job failed. Keep its write guard in place
   until a later poll confirms its terminal status; the card keeps monitoring. */
async function pollPlannerJob(jobId, onTick, { intervalMs = 2000, maxMs = 1800000, maxConsecutiveErrors = 8, scenarioId = TW.scenarioId } = {}) {
  const start = Date.now();
  let consecutiveErrors = 0;
  while (Date.now() - start < maxMs) {
    let job = null;
    let failure = null;
    try {
      const r = await fetch(`/planner-jobs/${jobId}/`, { credentials: 'same-origin' });
      if (r.ok) job = await r.json();
      else failure = window.TimetableRequestFailure?.read(r, await r.json().catch(() => null));
    } catch (error) { failure = window.TimetableRequestFailure?.read(null, null, error); /* transient — tolerate below */ }
    if (!job) {
      // An ended session does not come back by itself: no further poll.
      if (failure?.ended || ++consecutiveErrors >= maxConsecutiveErrors) {
        const unknown = { job_id: jobId, status: 'unknown', error_message: failure?.ended ? failure.text : 'Connection lost; planner status is unconfirmed.' };
        announcePlannerJob(unknown, scenarioId, jobId);
        return unknown;
      }
    } else {
      consecutiveErrors = 0;
      announcePlannerJob(job, scenarioId, jobId);
      onTick && onTick(job, Date.now() - start);
      if (job.status === 'succeeded' || job.status === 'failed' || job.status === 'cancelled') {
        return job;
      }
    }
    // Sleep AFTER checking, so a job that is already finished (the sync-dispatch
    // path under tests, or a fast "current" run) returns without paying a full
    // interval of latency.
    await _sleep(intervalMs);
  }
  const unknown = { job_id: jobId, status: 'unknown', error_message: 'Monitoring timed out; planner status is unconfirmed.' };
  announcePlannerJob(unknown, scenarioId, jobId);
  return unknown;
}

/* Single optimise request. BOTH modes run off the request thread as a planner
   job and are polled.

   "current" used to run synchronously on the assumption it was fast. It is not:
   measured at ~7 minutes on a 400-student scenario, against gunicorn's
   `--timeout 120`. The worker is SIGKILLed long before it returns, and the
   registrar sees only a dead request and no result. This is the main Optimise
   button, so that was the most-used path in the workspace. The saved timetable
   is safe either way: every run works on a private copy and publishes its
   result in one step at the end.

   Returns the same {ok, optimisation} envelope the sync path returns, so the
   results dialog is identical either way. */
async function runOptimiseRequest(mode, payload, btn, modeLabel, token) {
  const scenarioId = token.scenarioId;
  const url = `/ops/tw/scenarios/${scenarioId}/optimise-v2/`;
  const post = b => ({ method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(b) });
  const sub = await twFetch(url, { ...post({ ...payload, async_run: true }), _workspaceToken: token });
  if (sub === null) return null;  // HTTP error — twFetch already toasted
  if (sub.job_id) {
    announcePlannerJob({ job_id: sub.job_id, status: sub.status || 'queued' }, scenarioId, sub.job_id);
    const job = await pollPlannerJob(sub.job_id, (j, ms) => {
      const secs = Math.round((ms || 0) / 1000);
      const detail = j.last_stage_seen ? ` (${j.last_stage_seen})` : (secs ? ` (${secs}s)` : '');
      btn.textContent = `${modeLabel}${detail}`;
    }, { scenarioId });
    if (job.status === 'succeeded') {
      const res = await twFetch(`/planner-jobs/${sub.job_id}/result/`);
      return (res && res.result)
        ? { ok: true, optimisation: res.result }
        : { ok: false, error: { code: 'NO_RESULT', message: 'job finished but result was missing' } };
    }
    const code = job.status === 'cancelled' ? 'CANCELLED' : 'FAILED';
    const message = [job.error_message || job.status, runSeedText({ seed: job.seed ?? sub.seed })].filter(Boolean).join(' · ');
    if (job.status === 'unknown') return { ok: false, error: { code: 'STATUS_UNCONFIRMED', message } };
    return { ok: false, error: { code, message, details: { seed: job.seed } } };
  }
  // No job_id: the PR7 flag is off, so the view IGNORED async_run and ran the
  // pipeline synchronously in THIS request — `sub` already is the completed
  // {ok, optimisation} envelope. Re-POSTing here (as an earlier cut did) would
  // run the whole ~7-minute optimisation a SECOND time and discard the first
  // result, in precisely the state settings.py documents as the runtime revert
  // lever. The server does the work either way; the only question is whether we
  // throw it away.
  return sub;
}

/* Timetable outcome helpers — pure renderers, also used by the split workspace. */
function runSeedText(result) {
  const seed = result?.seed;
  return Number.isInteger(seed) && seed >= 0 && seed <= 2147483647
    ? `${IS_AR ? 'بذرة التشغيل' : 'Run seed'}: ${seed}` : '';
}

function renderRunSeed(result) {
  const label = runSeedText(result);
  return label ? `<div class="tw-run-seed" style="margin-bottom:12px"><b>${label}</b><div style="font-size:11px;color:var(--t3)">${IS_AR ? 'احتفظ بهذه البذرة لإعادة استخدام نقطة بدء البحث. قد تختلف النتائج بسبب حدود الوقت.' : 'Keep this seed to reuse the search starting point. Time limits may still change the outcome.'}</div></div>` : '';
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
    <div style="font-size:11px;color:var(--t3)">${IS_AR ? 'يشمل نقص القاعات القاعات الأصغر من السعة المطلوبة. تمت حماية أيام وفراغات كل مدرس.' : 'Room shortages include undersized rooms. Each instructor’s days and gaps were protected.'}</div>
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
    <div style="font-weight:700;color:var(--teal)">${IS_AR ? 'جدول المدرسين' : 'Instructor schedule'}</div>
    ${row(IS_AR ? 'مجموع أيام العمل' : 'Total working days', 'working_days')}
    ${row(IS_AR ? 'دقائق الانتظار' : 'Idle minutes', 'idle_minutes')}
    ${coverage ? `<div>${esc(teacherCoverageText(coverage))}</div>` : ''}
    ${priority ? `<div style="font-size:11px;color:var(--t3);margin-top:5px">${IS_AR ? 'الأولوية لتقليل أيام المدرسين ثم الانتظار، مع حماية التسجيل والقيود الأساسية. قد تتغير فراغات الطلاب.' : 'Priority: fewer instructor days, then less idle time, with hard enrolment and operational constraints protected. Student gaps may change.'}</div>` : ''}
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

/* What the new engine actually achieved, said out loud.
 *
 * The scheduler returns a full report — instructor days against their proven
 * floor, unroomed meetings against theirs, how many sections keep the same hour
 * all week — and a `notes` list for anything it had to give up. None of it was
 * reaching the screen: a build that quietly dropped a rule looked identical to
 * one that met it. Notes are shown as warnings for exactly that reason.
 */
async function showSchedulerOutcome(jobId) {
  // Deliberately NOT twFetch: that helper toasts an error on any non-2xx, and a
  // hiccup fetching this summary would then show a red failure for a build that
  // succeeded. This is a nice-to-have on top of a finished job; if it cannot be
  // fetched, say nothing.
  let r = null;
  try {
    const res = await fetch(`/planner-jobs/${jobId}/result/`, { credentials: 'same-origin' });
    if (res.ok) r = (await res.json()).result;
  } catch { /* the build succeeded; the summary is decoration */ }
  if (!r) {
    $('twGenStatus').textContent = schedulerSeatingText({});
    return;
  }

  $('twGenStatus').textContent = schedulerOutcomeText(r);
  // `warnings` only, never `notes`. Notes are a mixed channel — every successful
  // two-pass run appends one ("19 working days held; idle 3255 -> 1635") — so
  // showing them as warnings would put an amber triangle on every good build and
  // teach the reader to ignore the one that matters.
  (r.warnings || []).forEach(warning => notify.warning(warning));
}

/* ── Init ──
   Menus open, close, place themselves and take the keyboard through the design
   system's ux-controls.js; this script only answers their items. */
(function init() {
  // New ▾ / empty state: generating is a dialog with its own year and term, so
  // preparing next term never clears the scenario that is open.
  $('twGenerate').addEventListener('click', openGenerateDialog);
  $('twEmptyGenerate')?.addEventListener('click', openGenerateDialog);
  wireGenerateDialog();
  $('twNewScenario').addEventListener('click', createScenarioPrompt);

  // ⋯ scenario actions
  $('twCopyScenario')?.addEventListener('click', copyScenarioPrompt);
  $('twSlotEdit').addEventListener('click', () => openSlotDialog());
  // Optimise ▾ → Suggest moves… (a read, beside the optimiser's runs)
  $('twSuggestMoves')?.addEventListener('click', () => openSuggestDialog());
  // The strip's Best seating toggle (a read)
  $('twSeatingToggle')?.addEventListener('click', () => toggleBestSeating());

  // Scenario picker and its scope
  $('twScenario').addEventListener('change', () => onScenarioChange());
  ['twYear', 'twTerm'].forEach(id => $(id).addEventListener('change', loadScenarios));

  // Optimise: the main button improves the current timetable; Full rebuild
  // replaces every unlocked placement, so it asks first.
  $('twOptimise').addEventListener('click', () => runOptimiseV2('current'));
  document.querySelectorAll('.tw-opt-item').forEach(item => {
    item.addEventListener('click', () => runOptimiseMode(item.dataset.mode));
  });
  // Export: the main button follows the active filter / programme lens.
  $('twExport').addEventListener('click', () => exportScenario('per-plan'));
  document.querySelectorAll('.tw-export-item').forEach(item => {
    item.addEventListener('click', () => exportScenario(item.dataset.mode));
  });
  $('twPublish').addEventListener('click', publishScenario);

  // Board bar. The strip is the global `.ux-overflow` (ux-controls.js): it
  // keeps the focused, else the chosen, board in view through every render
  // and resize.
  $('twNewBoard').addEventListener('click', createBoardPrompt);
  $('twBlockMode')?.addEventListener('click', toggleBlockMode);
  $('twBlockDone')?.addEventListener('click', endBlockMode);
  $('twAddCourse')?.addEventListener('click', () => openCourseEditor());
  // The filter is a view over the board (§7.2 item 6, 6c): it folds and dims in
  // place (applyGridView, which also writes the count), never redraws it, so
  // a drag or a focused card survives typing. A programme or SHARED typed
  // while the lens is from before the last change reads it once (6d).
  $('twSearch')?.addEventListener('input', debounce(() => {
    applyGridView();
    renderBudgetSidebar();
    readLensForFilter();
  }, 120));
  // A fold the user opens or shuts stays so for this board and text, and the
  // count's words say how many tables are still folded.
  $('twGrid').addEventListener('ux-disclosure', event => {
    const key = event.target.closest?.('.tw-fold-toggle')?.dataset.foldKey;
    if (!key) return;
    if (event.detail?.open) TW.foldOpen.add(key); else TW.foldOpen.delete(key);
    updateSearchStatus();
  });
  $('twSectionSearch').addEventListener('input', debounce(renderBudgetSidebar, 200));

  // Inspector tabs
  document.querySelectorAll('.tw-right .tw-panel-tab').forEach(tab => {
    tab.addEventListener('click', () => {
      document.querySelectorAll('.tw-right .tw-panel-tab').forEach(t => t.classList.remove('active'));
      tab.classList.add('active');
      renderRightPanel(tab.dataset.tab);
    });
  });

  // Prime the selector on first paint using the default year/term so it is
  // never empty when the page loads.
  loadScenarios().then(restoreWorkspaceContext);
})();

async function runOptimiseMode(mode) {
  if (mode === 'full') {
    const ok = await dlg.confirm({
      title: IS_AR ? 'إعادة بناء كاملة؟' : 'Rebuild the whole scenario?',
      body: IS_AR
        ? 'تُستبدل كل الشعب غير المقفلة في كل لوحات هذا السيناريو بنتيجة جديدة (7 استراتيجيات وبحث محلي). الشعب المقفلة تبقى في أوقاتها. قد يستغرق ذلك عدة دقائق.'
        : 'Every unlocked placement on every board of this scenario is replaced by a new result (7 strategies plus local search). Locked sections keep their days and times. This can take several minutes.',
      kind: 'warning',
      confirmText: IS_AR ? 'إعادة البناء' : 'Rebuild',
    });
    if (!ok) return;
  }
  runOptimiseV2(mode);
}

/* ── Generate dialog ── */
function generateDialogValues() {
  const programmes = [...document.querySelectorAll('input[name="twGenProgramme"]:checked')]
    .map(box => box.value.trim().toUpperCase()).filter(Boolean);
  return {
    year: ($('twGenYear')?.value || '').trim(),
    term: ($('twGenTerm')?.value || '').trim(),
    programs: programmes,
    section: (document.querySelector('input[name="twGenSection"]:checked')?.value || '').toUpperCase(),
    engine: document.querySelector('input[name="twGenEngine"]:checked')?.value || 'classic',
    slots: generateDialogSlots(),
  };
}
/* ── Generate: the new draft's time slots ──
   Default sends nothing (the server's defaults). Custom sends both lists as
   typed in its two boxes, one column per line (the slot module's text rows).
   A time's Arabic-Indic digits are read as 0–9, as a slot save reads them; a
   label is sent as typed. A line that cannot be read is refused here, by its
   number, never dropped: a list emptied that way would quietly become the
   defaults. A column the source listed with a flag (online-only, policy)
   keeps it when its start and end are unchanged; the server also carries the
   default columns' flags, and refuses a list that moves or leaves out a
   flagged default column (SLOT_FLAGS_DROPPED), so Custom always starts with
   the default online windows in it. The new scheduler engine builds on its
   own fixed grid, so Custom is not offered with it. A problem with the
   columns is said under the boxes and described on each box it is about. */
const GEN_SLOT_BOXES = { slot_config: 'twGenSlotLectures', lab_slot_config: 'twGenSlotLabs' };
const GEN_SLOT_DIGITS = /[\u0660-\u0669\u06F0-\u06F9]/g;
const generateSlotText = value => String(value ?? '').replace(GEN_SLOT_DIGITS, digit => {
  const code = digit.charCodeAt(0);
  return String(code - (code >= 0x06F0 ? 0x06F0 : 0x0660));
});
/* A line's label as typed, read by the slot module's own rules (parseLines):
   the parts before the two times joined by one space, or, on a line of
   single spaces, everything before them. A digit is read one character for
   one and whitespace is left alone, so the typed line splits where the read
   one does. A line of two times has no label of its own. */
const GEN_SLOT_TIME = /^\d{1,2}:\d{2}$/;
const GEN_SLOT_SPLIT = /\t|\s{2,}/;
function typedSlotLabel(raw, line, row) {
  const parts = line.split(GEN_SLOT_SPLIT).map(part => part.trim()).filter(Boolean);
  const typed = raw.split(GEN_SLOT_SPLIT).map(part => part.trim()).filter(Boolean);
  if (parts.length >= 3 && GEN_SLOT_TIME.test(parts[parts.length - 2]) && GEN_SLOT_TIME.test(parts[parts.length - 1])) {
    return typed.length === parts.length ? typed.slice(0, -2).join(' ') : row.label;
  }
  if (parts.length === 2) return row.label;
  const match = line.trim().match(/^(.+?)\s+(\d{1,2}:\d{2})\s+(\d{1,2}:\d{2})$/);
  if (!match) return row.label;
  const lead = line.length - line.trimStart().length;
  return raw.slice(lead, lead + match[1].length);
}
/* One box's text as columns: each line read with its digits as 0–9, its
   label as typed. */
function parseGenerateSlotBox(text) {
  const SC = window.TimetableSlotConfig;
  const rows = [];
  const rejected = [];
  String(text ?? '').replace(/\r\n/g, '\n').split('\n').forEach((raw, index) => {
    if (!raw.trim()) return;
    const line = generateSlotText(raw);
    const row = SC.parseLines(line).rows[0];
    if (!row) { rejected.push(index + 1); return; }
    rows.push({ ...row, label: typedSlotLabel(raw, line, row) });
  });
  return { rows, rejected };
}
function generateDefaultSlots() {
  try {
    const data = JSON.parse($('twGenDefaultSlots')?.textContent || '{}');
    return { slot_config: data.slot_config || [], lab_slot_config: data.lab_slot_config || [] };
  } catch {
    return { slot_config: [], lab_slot_config: [] };
  }
}
// A time as HH:MM (a stored "8:30" or "08:30:00" is the same column).
const genSlotTime = value => {
  const match = /^\s*(\d{1,2}):(\d{2})/.exec(String(value ?? ''));
  return match ? `${match[1].padStart(2, '0')}:${match[2]}` : String(value ?? '');
};
const genSlotKey = slot => `${genSlotTime(slot.start)}|${genSlotTime(slot.end)}`;
// Columns compared by everything a new draft keeps: label, times and flags.
const genSlotSignature = slots => JSON.stringify((slots || []).map(slot => [
  String(slot.label ?? ''), genSlotTime(slot.start), genSlotTime(slot.end), Boolean(slot.online_only), Boolean(slot.policy_only),
]));
/* A list with every flagged default column it lacks (matched by start and
   end) put back where the defaults have it: after the nearest earlier default
   column the list keeps, else before the nearest later one, else at the end.
   The server refuses a list without them. A kept column at another end (an
   online window moved and confirmed) stays beside it, as the source had it. */
function withDefaultFlagged(slots, defaults) {
  const out = [...(slots || [])];
  const at = slot => out.findIndex(item => genSlotKey(item) === genSlotKey(slot));
  (defaults || []).forEach((slot, index) => {
    if (!(slot.online_only || slot.policy_only) || at(slot) >= 0) return;
    for (let j = index - 1; j >= 0; j--) {
      const place = at(defaults[j]);
      if (place >= 0) { out.splice(place + 1, 0, slot); return; }
    }
    for (let j = index + 1; j < defaults.length; j++) {
      const place = at(defaults[j]);
      if (place >= 0) { out.splice(place, 0, slot); return; }
    }
    out.push(slot);
  });
  return out;
}
/* What Custom starts from: the open scenario's columns, and whether they are
   its own rather than the generator's defaults. A generated draft stores the
   defaults it got, so a stored list alone says nothing. */
function generateSlotSource() {
  const defaults = generateDefaultSlots();
  if (!TW.scenario) return { own: false, ...defaults };
  const lectures = scenarioLectureSlots();
  const labs = scenarioLabSlots();
  const source = {
    slot_config: withDefaultFlagged(lectures.length ? lectures : defaults.slot_config, defaults.slot_config),
    lab_slot_config: withDefaultFlagged(labs.length ? labs : defaults.lab_slot_config, defaults.lab_slot_config),
  };
  const own = genSlotSignature(source.slot_config) !== genSlotSignature(defaults.slot_config)
    || genSlotSignature(source.lab_slot_config) !== genSlotSignature(defaults.lab_slot_config);
  return { own, ...source };
}
function generateSlotsCustom() {
  return document.querySelector('input[name="twGenSlots"]:checked')?.value === 'custom';
}
function syncGenerateSlots() {
  const editor = $('twGenSlotEditor');
  if (editor) editor.hidden = !generateSlotsCustom();
}
/* The columns' problem under the boxes, described on and marking
   (aria-invalid) each box it is about; '' clears it. Returns the first of
   those boxes. */
function generateSlotError(message, lists = []) {
  const line = $('twGenSlotError');
  if (line) { line.textContent = message || ''; line.hidden = !message; }
  const about = new Set(message ? (lists.length ? lists : ['slot_config']) : []);
  Object.entries(GEN_SLOT_BOXES).forEach(([name, id]) => {
    const box = $(id);
    if (!box) return;
    setAttr(box, 'aria-invalid', about.has(name) ? 'true' : '');
    setAttr(box, 'aria-describedby', about.has(name) ? 'twGenSlotFormat twGenSlotError' : 'twGenSlotFormat');
  });
  const first = Object.keys(GEN_SLOT_BOXES).find(name => about.has(name));
  return first ? $(GEN_SLOT_BOXES[first]) : null;
}
/* Focus the box a problem is about, and keep the words in view with it. */
function showGenerateSlotError(message, lists) {
  const box = generateSlotError(message, lists);
  if (!box) return;
  box.focus();
  $('twGenSlotError')?.scrollIntoView?.({ block: 'nearest' });
}
function withSourceFlags(rows, source) {
  const bySpan = new Map((source || []).map(slot => [genSlotKey(slot), slot]));
  return rows.map(row => {
    const match = bySpan.get(genSlotKey(row)) || {};
    const out = { label: row.label, start: row.start, end: row.end };
    ['online_only', 'policy_only'].forEach(flag => { if (match[flag] === true) out[flag] = true; });
    return out;
  });
}
/* null for Default; otherwise both lists and, per list, the line numbers
   that could not be read. */
function generateDialogSlots() {
  if (!generateSlotsCustom()) return null;
  const source = TW.generateSlotSource || generateSlotSource();
  const lectures = parseGenerateSlotBox($('twGenSlotLectures')?.value);
  const labs = parseGenerateSlotBox($('twGenSlotLabs')?.value);
  return {
    slot_config: withSourceFlags(lectures.rows, source.slot_config),
    lab_slot_config: withSourceFlags(labs.rows, source.lab_slot_config),
    rejected: { slot_config: lectures.rejected, lab_slot_config: labs.rejected },
  };
}
/* A Custom list the dialog cannot send: {text, lists}, or null when both can go. */
function generateSlotsProblem(slots) {
  if (!slots) return null;
  const { slot_config: lectureLines, lab_slot_config: labLines } = slots.rejected;
  if (lectureLines.length || labLines.length) {
    const part = (lines, en, ar) => (lines.length ? (IS_AR ? `${ar}: السطر ${lines.join('، ')}` : `${en}: line ${lines.join(', ')}`) : '');
    const parts = [part(lectureLines, 'Lectures', 'المحاضرات'), part(labLines, 'Labs', 'المعامل')].filter(Boolean);
    return {
      lists: [lectureLines.length && 'slot_config', labLines.length && 'lab_slot_config'].filter(Boolean),
      text: IS_AR
        ? `لم تُفهم هذه الأسطر (الاسم ثم البداية ثم النهاية): ${parts.join('؛ ')}`
        : `These lines were not understood (name, start, end): ${parts.join('; ')}`,
    };
  }
  if (!slots.slot_config.length) {
    return { lists: ['slot_config'], text: IS_AR ? 'أدخل عمود محاضرات واحداً على الأقل، أو اختر الافتراضية.' : 'Enter at least one lecture column, or choose Default.' };
  }
  // An emptied list would quietly be the defaults on the server.
  if (!slots.lab_slot_config.length) {
    return { lists: ['lab_slot_config'], text: IS_AR ? 'أدخل أعمدة المعامل (ونوافذ المقررات عن بُعد معها)، أو اختر الافتراضية.' : 'Enter the lab columns (the online windows with them), or choose Default.' };
  }
  return null;
}
const GEN_SLOT_LIST_WORD = IS_AR ? { slot_config: 'المحاضرات', lab_slot_config: 'المعامل' } : { slot_config: 'Lectures', lab_slot_config: 'Labs' };
const genSlotLists = items => [...new Set((items || []).map(item => item.list).filter(name => name in GEN_SLOT_BOXES))];
/* Generate's refusal of the columns, as {text, lists} for under the boxes,
   or {general} for the dialog's own alert; null when the refusal is another. */
function generateRefusal(error) {
  const SC = window.TimetableSlotConfig;
  const details = error?.details || {};
  if (error?.code === 'VALIDATION_SLOTS') {
    const errors = details.errors || [];
    const lines = errors.slice(0, 6).map(item => {
      // The server names a column by its place in the list sent (blank lines
      // are not sent), so this is its column number, not its line.
      const where = item.index >= 0 ? (IS_AR ? ` العمود ${item.index + 1}` : ` column ${item.index + 1}`) : '';
      return `${GEN_SLOT_LIST_WORD[item.list] || item.list}${where}: ${SC.fieldErrorText(item)}`;
    });
    return {
      lists: genSlotLists(errors),
      text: (IS_AR ? 'لم يُنشأ شيء — الفترات الزمنية غير صحيحة: ' : 'Nothing was generated — some time slots are not valid: ') + lines.join(IS_AR ? '؛ ' : '; '),
    };
  }
  if (error?.code === 'SLOT_FLAGS_DROPPED') {
    const dropped = details.dropped_flags || [];
    const named = flag => dropped.filter(column => (column.flags || []).includes(flag))
      .map(column => isolatedText(`${column.label} (${column.start}–${column.end})`)).join(IS_AR ? '، ' : ', ');
    const online = named('online_only');
    const policy = named('policy_only');
    const parts = [
      online && (IS_AR ? `نوافذ المقررات عن بُعد: ${online}` : `the online windows: ${online}`),
      policy && (IS_AR ? `أعمدة عرض السياسة: ${policy}` : `the policy display columns: ${policy}`),
    ].filter(Boolean);
    return {
      lists: genSlotLists(dropped),
      text: IS_AR
        ? `لم يُنشأ شيء — يجب أن تبقى هذه الأعمدة كما هي: ${parts.join('؛ ')}. أعد أسطرها دون تغيير، أو اختر الافتراضية.`
        : `Nothing was generated — these columns must stay as they are, ${parts.join('; ')}. Put their lines back unchanged, or choose Default.`,
    };
  }
  if (error?.code === 'SLOTS_NEED_CLASSIC') {
    return { general: IS_AR ? 'المحرك الجديد يبني على شبكته الثابتة: الفترات المخصصة تحتاج المولد الحالي.' : 'The new scheduler engine builds on its own fixed grid: custom time slots need the current generator.' };
  }
  return null;
}
function generateDialogError(message) {
  const error = $('twGenError');
  if (!error) return;
  error.textContent = message || '';
  error.hidden = !message;
}
/* The new engine builds one section (M or F) at a time: "Both" is not offered
   with it, rather than refused after the click. Nor is Custom: it builds on
   its own fixed grid. The note says so, described on the Custom choice, and
   is said as it appears (a status line, empty with the current generator). */
function syncGenerateDialog() {
  const engine = document.querySelector('input[name="twGenEngine"]:checked')?.value || 'classic';
  const scheduler = engine === 'scheduler';
  const both = document.querySelector('input[name="twGenSection"][value=""]');
  if (both) {
    both.disabled = scheduler;
    if (both.disabled && both.checked) {
      const male = document.querySelector('input[name="twGenSection"][value="M"]');
      if (male) male.checked = true;
    }
  }
  const custom = document.querySelector('input[name="twGenSlots"][value="custom"]');
  if (custom) {
    custom.disabled = scheduler;
    setAttr(custom, 'aria-describedby', scheduler ? 'twGenSlotsEngineNote' : '');
    // Back on the current generator, the choice the dialog opened with comes
    // back unless the user picked Default or Custom themselves.
    if (!scheduler && !custom.checked && TW.generateSlotSource?.own && !TW.generateSlotsChosen) custom.checked = true;
    if (scheduler && custom.checked) {
      const plain = document.querySelector('input[name="twGenSlots"][value="default"]');
      if (plain) plain.checked = true;
      generateSlotError('');
    }
  }
  const note = $('twGenSlotsEngineNote');
  if (note) setText(note, scheduler ? note.dataset.message || '' : '');
  syncGenerateSlots();
}
function openGenerateDialog() {
  if (workspaceBusy()) {
    notify.warning(IS_AR ? 'انتظر انتهاء العملية الحالية.' : 'Wait for the current operation to finish.');
    return;
  }
  const dialog = $('twGenerateDialog');
  if (!dialog) return;
  $('twGenYear').value = $('twYear').value.trim();
  $('twGenTerm').value = $('twTerm').value.trim();
  // Start from what is open: its programmes and its section.
  const programs = (TW.scenario?.programs || []).map(code => String(code).trim().toUpperCase());
  if (programs.length) {
    document.querySelectorAll('input[name="twGenProgramme"]').forEach(box => {
      box.checked = programs.includes(box.value.trim().toUpperCase());
    });
  }
  const gender = String(TW.scenario?.gender || '').trim().toUpperCase();
  const genderRadio = document.querySelector(`input[name="twGenSection"][value="${gender === 'M' || gender === 'F' ? gender : ''}"]`);
  if (genderRadio) genderRadio.checked = true;
  // A person who works on one side is offered that side only.
  if (!document.querySelector('input[name="twGenSection"]:checked')) {
    const first = document.querySelector('input[name="twGenSection"]');
    if (first) first.checked = true;
  }
  // And its time slots: Custom, filled with its columns, when they are its
  // own; otherwise Default, with Custom filled from the defaults.
  const SC = window.TimetableSlotConfig;
  const source = generateSlotSource();
  TW.generateSlotSource = source;
  TW.generateSlotsChosen = false;
  // Times written as HH:MM: a box reads no seconds (a stored 08:30:00 is 08:30).
  const asTyped = slots => slots.map(slot => ({ ...slot, start: genSlotTime(slot.start), end: genSlotTime(slot.end) }));
  $('twGenSlotLectures').value = SC.rowsToText(asTyped(source.slot_config));
  $('twGenSlotLabs').value = SC.rowsToText(asTyped(source.lab_slot_config));
  const slotsRadio = document.querySelector(`input[name="twGenSlots"][value="${source.own ? 'custom' : 'default'}"]`);
  if (slotsRadio) slotsRadio.checked = true;
  generateSlotError('');
  syncGenerateDialog();
  generateDialogError('');
  if (typeof dialog.showModal === 'function') dialog.showModal();
  else dialog.setAttribute('open', '');
}
/* Generate refused the time slots after the dialog closed: show it again as
   it was left, the refusal said where it belongs, and the box it is about
   focused with the words in view. */
function reopenGenerateDialog(refusal) {
  const dialog = $('twGenerateDialog');
  if (!dialog) return;
  generateDialogError(refusal.general || '');
  if (!refusal.general && !generateSlotsCustom()) {
    const custom = document.querySelector('input[name="twGenSlots"][value="custom"]');
    if (custom) custom.checked = true;
    syncGenerateSlots();
  }
  if (refusal.general) generateSlotError('');
  if (typeof dialog.showModal === 'function') dialog.showModal();
  else dialog.setAttribute('open', '');
  if (refusal.general) $('twGenError')?.scrollIntoView?.({ block: 'nearest' });
  else showGenerateSlotError(refusal.text, refusal.lists);
}
function closeGenerateDialog() {
  const dialog = $('twGenerateDialog');
  if (!dialog) return;
  if (typeof dialog.close === 'function') dialog.close();
  else dialog.removeAttribute('open');
}
globalThis.TimetableAccess?.applyTo({
  make: ['twNewGroup', 'twEmptyGenerate'], electives: ['twMapElectives'], sideRadios: 'twGenSection',
});
function wireGenerateDialog() {
  const dialog = $('twGenerateDialog');
  if (!dialog) return;
  dialog.querySelectorAll('[data-dialog-close]').forEach(button => button.addEventListener('click', closeGenerateDialog));
  dialog.querySelectorAll('input[name="twGenEngine"]').forEach(radio => radio.addEventListener('change', syncGenerateDialog));
  dialog.querySelectorAll('input[name="twGenSlots"]').forEach(radio => radio.addEventListener('change', () => {
    TW.generateSlotsChosen = true;
    generateSlotError('');
    syncGenerateSlots();
  }));
  // Editing the box a problem was about takes the problem back.
  // (Wired while the page script still loads: the boxes, not GEN_SLOT_BOXES.)
  dialog.querySelectorAll('#twGenSlotEditor textarea').forEach(box => box.addEventListener('input', () => {
    if (box.getAttribute('aria-invalid') !== 'true') return;
    // This box is fixed in the reader's eyes; the words stay while another is marked.
    setAttr(box, 'aria-invalid', '');
    setAttr(box, 'aria-describedby', 'twGenSlotFormat');
    if (!dialog.querySelector('#twGenSlotEditor textarea[aria-invalid="true"]')) generateSlotError('');
  }));
  $('twGenerateForm')?.addEventListener('submit', event => {
    event.preventDefault();
    const request = generateDialogValues();
    if (!request.year || !request.term) {
      generateDialogError(IS_AR ? 'أدخل السنة والفصل.' : 'Enter the year and the term.');
      return;
    }
    if (!request.programs.length) {
      generateDialogError(IS_AR ? 'اختر برنامجاً واحداً على الأقل.' : 'Choose at least one programme.');
      return;
    }
    if (request.engine === 'scheduler' && !request.section) {
      generateDialogError(IS_AR ? 'المحرك الجديد يبني شعبة واحدة: اختر M أو F.' : 'The new engine builds one section at a time: choose M or F.');
      return;
    }
    const slotsProblem = generateSlotsProblem(request.slots);
    if (slotsProblem) {
      generateDialogError('');
      showGenerateSlotError(slotsProblem.text, slotsProblem.lists);
      return;
    }
    generateSlotError('');
    closeGenerateDialog();
    runGenerate(request.engine, request);
  });
}

/* MRI/Graph/Split handoffs carry the saved scenario and board in the URL. */
async function restoreWorkspaceContext() {
  const params = new URLSearchParams(window.location.search);
  const scenarioId = params.get('scenario');
  if (!scenarioId || TW.scenarioId || workspaceBusy()) return;
  const select = $('twScenario');
  if (![...select.options].some(option => option.value === scenarioId)) return;
  select.value = scenarioId;
  await onScenarioChange(params.get('board'));
}

/* ── Generate Workspace ── */
async function runGenerate(engine = 'classic', request = {}) {
  if ($('twGenerate').disabled) return;
  const year = String(request.year || '').trim();
  const term = String(request.term || '').trim();
  const program = (request.programs || []).join(',').toUpperCase();
  const section = String(request.section || '').trim().toUpperCase() || null;

  if (!year || !term || !program) {
    notify.error(IS_AR ? 'أدخل السنة والفصل والبرنامج' : 'Enter year, term, and program');
    return;
  }

  const token = beginWorkspaceOperation('generate');
  if (!token) return;
  try {
    $('twGenStatus').textContent = engine === 'scheduler'
      ? (IS_AR ? 'جاري التوليد بالمحرك الجديد...' : 'Generating with the new engine...')
      : (IS_AR ? 'جاري التوليد...' : 'Generating...');

    const data = await twFetch('/ops/tw/generate-workspace/', {
      _workspaceToken: token,
      method: 'POST',
      headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({
        year: parseInt(year),
        semester: parseInt(term),
        program: program,
        section: section,
        // The one portfolio this generator has; the server reads it only when
        // it places sections itself, which a deferred build does not.
        strategy: 'compact',
        engine: engine,     // 'classic' = the original placer, 'scheduler' = the new engine
        defer_build: true,  // place sections via an async job (won't block the request)
        // Custom time slots: the draft is created with them, so its first
        // build uses them. Left out, the draft gets the defaults.
        ...(request.slots ? { slot_config: request.slots.slot_config, lab_slot_config: request.slots.lab_slot_config } : {}),
      }),
      _onError: body => {
        const refusal = generateRefusal(body?.error);
        if (!refusal) return false;
        reopenGenerateDialog(refusal);
        return true;
      },
    });

    if (!data) { $('twGenStatus').textContent = ''; return; }

    // Store generated data
    TW.generatedPlan = data.section_plan || [];
    TW.sectionBudget = data.section_budget || [];
    TW.studentSummary = data.student_summary || {};

    // Auto-set scenario
    TW.scenarioId = data.scenario.id;
    TW.scenario = data.scenario;
    TW.boards = data.boards || [];
    token.scenarioId = data.scenario.id;
    TW.boardId = null;
    TW.loadedBoardId = null;
    TW.selectedPlacementId = null;
    TW.undoStack = []; TW.redoStack = [];
    TW.quality = null; TW.qualityVersion = -1;
    // Nor its lens: the board's first quality read brings the new one's.
    resetPlanLens();
    // The new scenario's readiness is unknown: never show the previous one's.
    TW.readiness = null; TW.readinessVersion = -1;
    TW.plannerJob = null;
    if (data.build_job_id) announcePlannerJob({ job_id: data.build_job_id, status: 'queued' }, token.scenarioId, data.build_job_id);

    const ss = TW.studentSummary;
    $('twGenStatus').textContent = IS_AR
      ? `${ss.classified || 0} طالب | خطة: ${ss.on_plan || 0} | متقاطع: ${ss.cross_term || 0} | ${TW.boards.length} لوحات`
      : `${ss.classified || 0} students | On-plan: ${ss.on_plan || 0} | Cross-term: ${ss.cross_term || 0} | ${TW.boards.length} boards`;

    updateValidationBadge();
    $('twExport').disabled = false;
    $('twExportMenu').disabled = false;
    syncWorkspaceControls();

    // The new draft belongs to the year and term it was generated for: show
    // that scope, and the saved scenarios of THAT term beside it.
    const scopeChanged = $('twYear').value.trim() !== year || $('twTerm').value.trim() !== term;
    $('twYear').value = year;
    $('twTerm').value = term;
    const sel = $('twScenario');
    if (scopeChanged) await refreshScenarioOptions(data.scenario.id);
    if (![...(sel.options || [])].some(item => String(item.value) === String(data.scenario.id))) {
      const option = document.createElement('option');
      option.value = data.scenario.id; option.textContent = data.scenario.name;
      sel.appendChild(option);
    }
    sel.value = data.scenario.id;
    window.dispatchEvent(new CustomEvent('tw:scenario-selected', { detail: { scenarioId: TW.scenarioId, job: TW.plannerJob } }));

    // Render boards and sidebar
    renderBoardTabs();
    renderBudgetSidebar();

    // Auto-select first board
    if (TW.boards.length > 0) {
      await selectBoard(TW.boards[0].id);
    }

    // Deferred build: the heavy section placement (+ optimise + compaction) runs
    // as an async planner job so the request never blocks on a long multi-program
    // build. Poll it and refresh the board when it lands. (No build_job_id → the
    // build already ran synchronously, e.g. async planner disabled.)
    if (data.build_job_id) {
      const building = IS_AR ? 'جاري بناء الجدول ومقارنة المرشحين...' : 'Building timetable and comparing candidates...';
      $('twGenStatus').textContent = building;
      const job = await pollPlannerJob(data.build_job_id, (j, ms) => {
        const secs = Math.round((ms || 0) / 1000);
        const detail = ` (${secs}s)${j.last_stage_seen ? ` · ${j.last_stage_seen}` : ''}`;
        $('twGenStatus').textContent = building + detail;
      }, { scenarioId: token.scenarioId });
      if (job.status === 'succeeded') {
        if (String(TW.scenarioId) !== String(token.scenarioId)) return;
        await onScenarioChange();
        $('twGenStatus').textContent = '';
        notify.success(IS_AR ? 'تم التوليد والبناء' : 'Generated + built');
        if (engine === 'scheduler') await showSchedulerOutcome(data.build_job_id);
        else {
          const report = await twFetch(`/planner-jobs/${data.build_job_id}/result/`);
          if (report?.result) {
            $('twGenStatus').innerHTML = renderRunSeed(report.result) + renderInstructorOutcome(report.result);
          }
        }
      } else {
        const uncertain = job.status === 'unknown';
        $('twGenStatus').textContent = uncertain
          ? [IS_AR ? 'تعذر تأكيد حالة البناء؛ تستمر متابعة المخطط.' : 'Build status unconfirmed; the planner card continues monitoring.', runSeedText({ seed: job.seed ?? data.seed })].filter(Boolean).join(' · ')
          : (IS_AR ? 'لم يكتمل البناء: ' : 'Build did not complete: ') + [job.error_message || job.status, runSeedText({ seed: job.seed ?? data.seed })].filter(Boolean).join(' · ');
        if (uncertain) notify.warning($('twGenStatus').textContent);
        else { notify.error($('twGenStatus').textContent); await onScenarioChange(); }
      }
      return;
    }

    if (data.build_summary) {
      if (engine === 'scheduler') {
        $('twGenStatus').textContent = schedulerOutcomeText(data.build_summary);
        (data.build_summary.warnings || []).forEach(warning => notify.warning(warning));
      } else {
        $('twGenStatus').innerHTML = renderRunSeed(data.build_summary) + renderInstructorOutcome(data.build_summary);
      }
      notify.success(IS_AR ? 'تم التوليد والبناء' : 'Generated + built');
    } else {
      $('twGenStatus').textContent = IS_AR ? 'أُنشئ السيناريو؛ لم يبدأ البناء. استخدم إعادة البناء الكاملة.' : 'Scenario created; build did not start. Use Full rebuild.';
      notify.warning($('twGenStatus').textContent);
    }
    await refreshWorkspaceQuality();
  } catch (error) {
    notify.error(error.message || String(error));
  } finally {
    finishWorkspaceOperation(token);
  }
}

/* debounce() now in shared-utils.js */

/* ── Scenarios ── */
function persistWorkspaceScenario(scenarioId, boardId = null) {
  const url = new URL(window.location.href);
  if (scenarioId) url.searchParams.set('scenario', String(scenarioId));
  else url.searchParams.delete('scenario');
  if (scenarioId && boardId) url.searchParams.set('board', String(boardId));
  else url.searchParams.delete('board');
  window.history.replaceState(window.history.state, '', url.pathname + url.search + url.hash);
}
function scenarioOptionText(scenario) {
  const text = scenario.status === 'published' ? `${scenario.name} · ${T.published}` : scenario.name;
  return globalThis.TimetableAccess?.optionText(scenario, text) || text;
}
async function loadScenarios() {
  if (workspaceBusy()) return;
  const revision = ++scenarioListRevision;
  const year = $('twYear').value.trim();
  const term = $('twTerm').value;
  if (!year || !term) return;

  const data = await twFetch(`/ops/tw/scenarios/?year=${year}&term=${term}`);
  if (!data || revision !== scenarioListRevision || year !== $('twYear').value.trim() || term !== $('twTerm').value || workspaceBusy()) return;

  const sel = $('twScenario');
  sel.innerHTML = `<option value="">${T.selectScenario}</option>`;
  TW.scenarioChoices = data.scenarios || [];
  TW.scenarioChoices.forEach(s => {
    const opt = document.createElement('option');
    opt.value = s.id;
    opt.textContent = scenarioOptionText(s);
    sel.appendChild(opt);
  });

  TW.scenarioId = null;
  TW.scenario = null;
  TW.boardId = null;
  TW.loadedBoardId = null;
  TW.plannerJob = null;
  resetWorkspace();
  window.dispatchEvent(new CustomEvent('tw:scenario-selected', { detail: { scenarioId: null, job: null } }));
}

/* Re-read the scenario list for the current scope without closing what is open
   (loadScenarios resets the workspace). */
async function refreshScenarioOptions(selectedId) {
  const year = $('twYear').value.trim();
  const term = $('twTerm').value.trim();
  const data = await twFetch(`/ops/tw/scenarios/?year=${encodeURIComponent(year)}&term=${encodeURIComponent(term)}`, { _quiet: true });
  if (!data || year !== $('twYear').value.trim() || term !== $('twTerm').value.trim()) return;
  const sel = $('twScenario');
  sel.innerHTML = `<option value="">${T.selectScenario}</option>`;
  TW.scenarioChoices = data.scenarios || [];
  TW.scenarioChoices.forEach(s => {
    const opt = document.createElement('option');
    opt.value = s.id;
    opt.textContent = scenarioOptionText(s);
    sel.appendChild(opt);
  });
  if (selectedId != null) sel.value = String(selectedId);
}

let scenarioLoadRevision = 0;
async function onScenarioChange(requestedBoardId = null) {
  scenarioListRevision++;
  const sid = $('twScenario').value;
  if (globalThis.TimetableAccess?.openPart(TW.scenarioChoices, sid)) return;
  const revision = ++scenarioLoadRevision;
  TW_ACTIVITY.loading = revision;
  // Any (re)load, after a planner job too, which changes the boards without
  // a write of the page's own: the quick seating again, and a best seating
  // read in flight lands for nothing.
  TW.bestSeating = null; TW.bestSeatingRead = null;
  syncWorkspaceControls();
  try {
    if (!sid) {
      persistWorkspaceScenario(null);
      TW.scenarioId = null; TW.scenario = null; TW.boardId = null; TW.plannerJob = null; resetWorkspace();
      window.dispatchEvent(new CustomEvent('tw:scenario-selected', { detail: { scenarioId: null, job: null } }));
      return;
    }
    const sameScenario = String(TW.scenarioId) === String(sid);
    const preferredBoard = requestedBoardId ?? (sameScenario ? TW.boardId : null);

    resetPlanLens();
    const data = await twFetch(`/ops/tw/scenarios/${sid}/`);
    if (revision !== scenarioLoadRevision || sid !== $('twScenario').value) return;
    if (!data) {
      $('twScenario').value = TW.scenarioId || '';
      window.dispatchEvent(new CustomEvent('tw:scenario-selected', { detail: { scenarioId: TW.scenarioId, job: TW.plannerJob || null } }));
      return;
    }

    TW.scenarioId = data.scenario.id;
    TW.scenario = data.scenario;
    TW.boardId = null;
    TW.loadedBoardId = null;
    TW.selectedPlacementId = null;
    TW.placements = []; TW.conflicts = {}; TW.conflictsBoardId = null; TW.capacityData = null; TW.quality = null;
    if (!sameScenario) {
      TW.undoStack = []; TW.redoStack = []; TW.plannerJob = null;
      TW.sectionBudget = null; TW.unplacedSections = [];
    }
    if (data.active_job) TW.plannerJob = data.active_job;
    else if (!TW_ACTIVITY.owner && ACTIVE_PLANNER_STATUSES.has(TW.plannerJob?.status)) TW.plannerJob = null;
    window.dispatchEvent(new CustomEvent('tw:scenario-selected', { detail: { scenarioId: TW.scenarioId, job: TW.plannerJob || null } }));
    if (data.active_job) announcePlannerJob(data.active_job, TW.scenarioId, data.active_job.job_id);
    const search = $('twSearch');
    if (search) search.value = '';
    updateSearchStatus();
    TW.readiness = null; TW.readinessVersion = -1; TW.qualityVersion = -1;

    updateValidationBadge();
    $('twExport').disabled = false;
    $('twExportMenu').disabled = false;
    syncWorkspaceControls();

    // The student groups are read beside the boards: the first draw needs them.
    readStudentGroups();
    // The lens comes with the board's first quality read (lensWanted: none
    // is held since the reset above).
    const boardsLoaded = await loadBoards(preferredBoard);
    if (revision === scenarioLoadRevision) persistWorkspaceScenario(TW.scenarioId, TW.loadedBoardId);
    syncWorkspaceControls();
    return boardsLoaded;
  } finally {
    if (TW_ACTIVITY.loading === revision) TW_ACTIVITY.loading = 0;
    syncWorkspaceControls();
  }
}

let copyScenarioPromptOpen = false;
function copyScenarioSuggestedName(name) {
  let suggestion = '';
  for (const character of `${name} ${IS_AR ? '(نسخة)' : '(copy)'}`) {
    // Keep whole code points within the input's UTF-16 maxlength.
    if (suggestion.length + character.length > 200) break;
    suggestion += character;
  }
  return suggestion;
}
function clearCopyWorkspaceBoards() {
  TW.boardId = null; TW.loadedBoardId = null;
  resetWorkspace();
  $('twGrid').innerHTML = '';
  $('twRightBody').innerHTML = '';
}
async function copyScenarioPrompt() {
  if (!TW.scenarioId || !TW.scenario || workspaceBusy() || copyScenarioPromptOpen) return;
  const sourceId = TW.scenarioId;
  const defaultName = copyScenarioSuggestedName(TW.scenario.name);
  const sourceBoardIds = new Set(TW.boards.map(board => String(board.id)));
  copyScenarioPromptOpen = true;
  let token = null;
  let copied = null;
  try {
    const name = await dlg.confirm({
      title: IS_AR ? 'نسخ السيناريو' : 'Copy scenario',
      body: IS_AR ? 'إنشاء مسودة مستقلة تحفظ الجدول والقاعات والأقفال والطلاب والإعدادات. يبقى السيناريو الأصلي كما هو.' : 'Create an independent draft with the timetable, rooms, locks, students and settings. The original scenario stays unchanged.',
      inputLabel: IS_AR ? 'اسم النسخة (اختياري)' : 'Copy name (optional)',
      defaultValue: defaultName,
      maxLength: 200,
      confirmText: IS_AR ? 'إنشاء نسخة' : 'Create copy',
      cancelText: IS_AR ? 'إلغاء' : 'Cancel',
    });
    if (name === false || name == null || TW.scenarioId !== sourceId) return;
    token = beginWorkspaceOperation('copy-scenario');
    if (!token) return;
    scenarioListRevision++;
    const data = await twFetch(`/ops/tw/scenarios/${sourceId}/copy/`, {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(typeof name === 'string' && name.trim() && name.trim() !== defaultName ? { name: name.trim() } : {}),
      _workspaceToken: token,
    });
    if (!data?.scenario) return;
    copied = data.scenario;
    clearCopyWorkspaceBoards();
    const option = document.createElement('option');
    option.value = copied.id; option.textContent = `${copied.name} (${copied.status})`;
    $('twScenario').appendChild(option);
    $('twScenario').value = String(copied.id);
    const loaded = await onScenarioChange();
    const expectedIds = Array.isArray(data.boards) ? data.boards.map(board => String(board.id)).sort() : null;
    const actualIds = TW.boards.map(board => String(board.id)).sort();
    if (!loaded || String(TW.scenarioId) !== String(copied.id) || !expectedIds
        || expectedIds.some(id => sourceBoardIds.has(id)) || JSON.stringify(actualIds) !== JSON.stringify(expectedIds)) throw new Error('Copy load failed');
    notify.success(IS_AR ? 'تم إنشاء النسخة وفتحها' : 'Copy created and opened');
  } catch (error) {
    if (copied) {
      TW.scenarioId = null; TW.scenario = null; TW.plannerJob = null;
      $('twScenario').value = '';
      persistWorkspaceScenario(null);
      clearCopyWorkspaceBoards();
      window.dispatchEvent(new CustomEvent('tw:scenario-selected', { detail: { scenarioId: null, job: null } }));
      notify.warning(IS_AR ? `حُفظت النسخة «${copied.name}» (رقم ${copied.id}). تعذر فتحها؛ اخترها من قائمة السيناريوهات.` : `Copy “${copied.name}” (ID ${copied.id}) was saved but could not be opened. Select it from the scenario list.`);
    }
    else notify.error(error.message || (IS_AR ? 'تعذر نسخ السيناريو' : 'Could not copy scenario'));
  } finally {
    copyScenarioPromptOpen = false;
    if (token) finishWorkspaceOperation(token);
  }
}

async function createScenarioPrompt() {
  const access = globalThis.TimetableAccess;
  const asksForArea = Boolean(access?.asksForArea());
  let area = {};
  const asked = dlg.confirm({
    title: T.createScenario,
    ...(asksForArea ? { body: '<div id="twNewArea"></div>' } : {}),
    inputLabel: T.scenarioName,
    inputPlaceholder: 'Draft A',
    confirmText: IS_AR ? 'إنشاء' : 'Create',
  });
  if (asksForArea) {
    // The fields leave with the dialog, so what is chosen is kept as it changes.
    const box = $('twNewArea');
    access.drawArea(box, 'twNew');
    area = access.areaValues('twNew', box);
    box.addEventListener('change', () => { area = access.areaValues('twNew', box); });
  }
  const name = await asked;
  if (!name || name === true) return;
  if (asksForArea && !area.program) { notify.error(access.chooseProgramme()); return; }

  const year = $('twYear').value;
  const term = $('twTerm').value;
  if (!year || !term) { notify.error('Select year and term first'); return; }

  const data = await twFetch('/ops/tw/scenarios/create/', {
    method: 'POST',
    headers: {'Content-Type': 'application/json'},
    body: JSON.stringify({ academic_year: year, term: term, name: name, ...area }),
  });
  if (!data) return;

  notify.success(IS_AR ? 'تم إنشاء السيناريو' : 'Scenario created');
  await loadScenarios();
  $('twScenario').value = data.scenario.id;
  await onScenarioChange();
}

/* ── Boards ── */
async function loadBoards(preferredBoard = TW.boardId) {
  if (!TW.scenarioId) return false;
  const scenarioId = TW.scenarioId;
  const data = await twFetch(`/ops/tw/boards/?scenario_id=${scenarioId}`);
  if (!data || TW.scenarioId !== scenarioId) return false;

  TW.boards = data.boards || [];
  renderBoardTabs();

  if (TW.boards.length > 0) {
    const target = TW.boards.find(board => String(board.id) === String(preferredBoard));
    await selectBoard(target ? target.id : TW.boards[0].id);
    return TW.scenarioId === scenarioId && TW.loadedBoardId === (target ? target.id : TW.boards[0].id);
  }
  return true;
}

let boardLoadRevision = 0;
async function selectBoard(boardId) {
  const revision = ++boardLoadRevision;
  const scenarioId = TW.scenarioId;
  TW_ACTIVITY.boardLoading = revision;
  TW.boardId = boardId;
  syncWorkspaceControls();
  try {
    const data = await twFetch(`/ops/tw/boards/${boardId}/`);
    if (revision !== boardLoadRevision || TW.scenarioId !== scenarioId) return;
    if (!data) {
      TW.boardId = TW.loadedBoardId || null;
      renderBoardTabs();
      if (!TW.boardId) { $('twGrid').classList.add('d-none'); $('twEmptyState').style.display = ''; }
      return;
    }
    if (TW.loadedBoardId !== boardId) {
      TW.laneGroup = null;
      TW.selectedPlacementId = null;
      renewStudentGroups();
      // Another board: the keyboard starts at its first stop.
      boardNav?.reset();
    }
    // Previews answered before this board answer are read again; one still
    // in flight stays joinable (contract E).
    dropSettledPreviews();
    TW.loadedBoardId = boardId;
    persistWorkspaceScenario(TW.scenarioId, boardId);

    TW.placements = data.placements || [];
    // The board carries the scenario's columns; take the ones it has (an
    // undefined field must not wipe a known one).
    const columns = {};
    ['slot_config', 'lab_slot_config', 'effective_slot_config', 'effective_lab_slot_config'].forEach(key => {
      if (data[key] !== undefined) columns[key] = data[key];
    });
    TW.scenario = { ...TW.scenario, ...columns };

    renderBoardTabs();
    await loadConflicts();   // load conflicts BEFORE rendering grid so colors are correct
    await firstStudentGroups();
    if (revision !== boardLoadRevision || TW.scenarioId !== scenarioId) return;
    renderGrid();
    await loadCapacity();
    if (revision !== boardLoadRevision || TW.scenarioId !== scenarioId) return;
    await loadBudget();
    if (revision !== boardLoadRevision || TW.scenarioId !== scenarioId) return;
    await refreshWorkspaceQuality(false, { lens: lensWanted() });
    renderWorkspaceQuality();
    syncWorkspaceControls();
    // After an edit: which groups the students would need now.
    if (revision === boardLoadRevision && TW.scenarioId === scenarioId) readStudentGroups();
  } finally {
    if (TW_ACTIVITY.boardLoading === revision) TW_ACTIVITY.boardLoading = 0;
    syncWorkspaceControls();
  }
}

async function createBoardPrompt() {
  if (!workspaceCanEdit()) return;
  const scenarioId = TW.scenarioId;
  const label = await dlg.confirm({
    title: T.createBoard,
    inputLabel: T.boardLabel,
    inputPlaceholder: 'Term 3 Group A',
    confirmText: IS_AR ? 'إنشاء' : 'Create',
  });
  if (!label || label === true) return;
  if (!workspaceCanEdit() || TW.scenarioId !== scenarioId) return;

  const data = await twFetch('/ops/tw/boards/create/', {
    method: 'POST',
    headers: {'Content-Type': 'application/json'},
    body: JSON.stringify({ scenario_id: TW.scenarioId, label: label }),
  });
  if (!data) return;

  notify.success(IS_AR ? 'تم إنشاء اللوحة' : 'Board created');
  await loadBoards();
  await selectBoard(data.board.id);
}

/* ── Budget Sidebar ── */
/* The Add course / section dialog (timetable-course-editor.js), from
   "+ Course / section" or, on a course (`courseKey`), from the weekly-meetings
   line over the list. */
function openCourseEditor(courseKey = '') {
  const scenarioId = TW.scenarioId;
  TimetableCourseEditor.open({
    scenarioId: TW.scenarioId, published: TW.scenario?.status === 'published' || viewOnlyScenario(),
    viewOnly: viewOnlyScenario() ? REFUSAL.viewOnly : '',
    budget: TW.sectionBudget || [], arabic: IS_AR, courseKey,
    // The line is drawn again when a save changes what it says: the keyboard
    // goes back to the same course there, else to the list.
    returnFocus: () => TimetableCourseEditor.focusSummary($('twMeetingSummary'), { key: courseKey, fallback: $('twSectionList') }),
    // The editor is a modal dialog, over every toast: a refusal it asks to
    // hear (its weekly-meetings save) is handed to it in the server's words,
    // with the server's error (its code says why a programme default was not
    // used, in the page's words).
    request: (url, opts, onError) => twFetch(url, onError
      ? { ...opts, _onError: body => { onError(body?.error?.message || '', body?.error || null); return true; } }
      : opts),
    // A programme default gone or changed since the list was read: the list
    // is read again, and the dialog shows its course as read now (never
    // another scenario's rows).
    reread: async () => {
      await loadBudget();
      return TW.scenarioId === scenarioId ? TW.sectionBudget || [] : null;
    },
    onSaved: async (_budget, change) => {
      await loadBudget();
      // A weekly-meetings save is said on the dialog's own status line.
      if (change?.action === 'meeting_pattern') return;
      // An add names the weekly meetings its programmes gave it, when they did.
      notify.success(change?.message || (IS_AR ? 'تمت الإضافة. اختر الشعبة من قائمة الشعب المطلوبة لوضعها.' : 'Added. Choose the section from Required sections to place it.'));
    },
  });
}

/* The weekly-meetings line over the list: the courses whose programmes
   decided something for them (in their shape, programmes that differ, or
   different from the programmes' default), each opening the dialog on it,
   and "Use programme defaults (N)". Drawn by the course editor's own
   renderMeetingSummary from the budget rows, so it follows every read of
   them; hidden when no course has anything to say (no programme set one). */
function renderMeetingSummary() {
  const box = $('twMeetingSummary');
  const editor = globalThis.TimetableCourseEditor;
  if (!box || typeof editor?.renderMeetingSummary !== 'function') return;
  const apply = editor.renderMeetingSummary(box, TW.scenarioId ? TW.sectionBudget || [] : [], {
    arabic: IS_AR, disabled: !workspaceCanEdit(), applyClass: 'btn btn-sm btn-neutral',
    onOpen: courseKey => openCourseEditor(courseKey),
    onApply: rows => applyProgrammeDefaults(rows),
    fallback: $('twSectionList'),
  });
  // A write: off while the workspace is busy or the scenario published.
  if (apply) apply.dataset.twMutation = '';
}

/* "Use programme defaults (N)": each course that differs from what its
   programmes agreed on is set, one after another, as one operation of the
   page so nothing else writes meanwhile, to what its programmes decide NOW:
   the server reads them for each save (POST …/budget/meeting-pattern/ with
   use_programme_default) and refuses one that is gone or no longer the
   value shown. The first refusal stops it and is said, with the course and
   why (the page's words for a programme default gone or changed, else the
   server's); the courses before it stay saved. The list is read again
   either way. Placed sections a saved course left meeting the old way are
   named, as one course's own save names them, and make it a warning. */
async function applyProgrammeDefaults(rows) {
  const token = beginWorkspaceOperation('programme-defaults');
  if (!token) return;
  const scenarioId = TW.scenarioId;
  const editor = globalThis.TimetableCourseEditor;
  let saved = 0;
  let stopped = null;
  const left = [];
  try {
    for (const row of rows) {
      let refusal = '';
      let error = null;
      const result = await twFetch(`/ops/tw/scenarios/${scenarioId}/budget/meeting-pattern/`, {
        _workspaceToken: token, method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(editor.programmeDefaultBody(row)),
        _onError: body => { refusal = body?.error?.message || ''; error = body?.error || null; return true; },
      });
      if (!result?.ok) { stopped = { row, refusal, error }; break; }
      saved++;
      if (Array.isArray(result.mismatched_sections)) left.push(...result.mismatched_sections);
    }
  } finally {
    finishWorkspaceOperation(token);
  }
  if (TW.scenarioId !== scenarioId) return;
  await loadBudget();
  const said = editor.programmeDefaultsWords({ saved, total: rows.length, stopped, left, arabic: IS_AR });
  if (stopped || left.length) notify.warning(said); else notify.success(said);
  // The button is gone, or was turned off under the keyboard while it ran.
  if (!document.activeElement || document.activeElement === document.body) {
    editor.focusSummary($('twMeetingSummary'), { key: '', fallback: $('twSectionList') });
  }
}

async function loadBudget() {
  if (!TW.scenarioId) return;
  const scenarioId = TW.scenarioId;
  const boardId = TW.boardId;
  const data = await twFetch(`/ops/tw/scenarios/${TW.scenarioId}/budget/`);
  if (TW.scenarioId !== scenarioId) return;
  if (data) {
    TW.sectionBudget = data.budget || [];
    TW.unplacedSections = [];
    if (!TW.sectionBudget.length && boardId) {
      const sections = await twFetch(`/ops/tw/boards/${boardId}/unplaced/`);
      if (TW.scenarioId !== scenarioId || TW.boardId !== boardId) return;
      TW.unplacedSections = sections?.unplaced || [];
    }
    renderBudgetSidebar();
  }
}

function renderBudgetSidebar() {
  renderMeetingSummary();
  if (TW.boardId && !TW.sectionBudget?.length) { renderUnplacedList(); return; }
  const list = $('twSectionList');
  const budget = TW.sectionBudget || [];
  const search = sectionBudgetSearch();

  if (budget.length === 0) {
    list.innerHTML = `<p class="tw-pane-empty">${TW.scenarioId
      ? (IS_AR ? 'لا توجد ميزانية شعب لهذا السيناريو.' : 'This scenario has no section budget.')
      : (IS_AR ? 'افتح سيناريو لعرض الشعب المطلوبة.' : 'Open a scenario to see its required sections.')}</p>`;
    setLeftCount(0);
    return;
  }

  // Filter by active board's nominal_term or search
  let items = budget;
  const activeBoard = TW.boards.find(b => b.id === TW.boardId);
  const activeTerm = activeBoard ? activeBoard.nominal_term : null;

  if (search) {
    items = items.filter(c => budgetMatchesSearch(c, search));
  }

  list.innerHTML = '';

  // Group by programme_term
  const byTerm = {};
  items.forEach(c => {
    const t = c.programme_term || 0;
    if (!byTerm[t]) byTerm[t] = [];
    byTerm[t].push(c);
  });

  const sortedTerms = Object.keys(byTerm).map(Number).sort((a, b) => a - b);

  let leftToPlace = 0;
  let firstGrid = true;
  sortedTerms.forEach(t => {
    // Term header, and its rows as a one-column grid (one keyboard stop for the
    // whole list; design record §7.3, 5a).
    const hdr = document.createElement('h3');
    hdr.className = 'tw-term-head' + (t === activeTerm ? ' is-active' : '');
    hdr.id = `twTerm-${t}`;
    hdr.textContent = `${IS_AR ? 'المستوى' : 'Term'} ${t}`;
    list.appendChild(hdr);
    const termGrid = listGrid(`twTerm-${t}`, firstGrid);
    firstGrid = false;
    list.appendChild(termGrid);

    byTerm[t].forEach(c => {
      const remaining = c.remaining_sections || 0;
      const used = c.used_sections || 0;
      const planned = c.planned_sections || 0;

      // One card per remaining section
      const count = Math.max(remaining, 0);
      leftToPlace += count;
      if (count === 0 && used > 0) {
        // A course whose sections are all placed: a quiet, readable line (it was
        // faded to 40% opacity, which no one could read).
        const div = listRow(termGrid, `place:${c.course_key}|complete`);
        div.className = 'tw-section-item is-complete';
        div.setAttribute('aria-disabled', 'true');
        div.dataset.course = c.course_code;
        // Placed in full, it still says when it differs from its programmes'
        // default or they differ (nothing for any other course).
        const chip = programmeChip(c);
        div.innerHTML = `
          <span class="code"><span class="ux-tone-icon" data-tone="ok" aria-hidden="true"></span>${esc(c.course_code)}</span>
          <span class="meta ux-meta"><span>${IS_AR ? `${used}/${planned} موضوعة` : `${used}/${planned} placed`}</span><span>${IS_AR ? `${c.total_demand} طالب` : `demand ${c.total_demand}`}</span>${chip ? `<span>${esc(chip)}</span>` : ''}</span>
        `;
        return;
      }

      freeSectionLabels(c).forEach(secLabel => {
        const div = listRow(termGrid, `place:${c.course_key}|${secLabel}`);
        div.className = 'tw-section-item';
        div.dataset.course = c.course_code;
        const meetings = Number(c.required_meetings_per_section) || 1;
        div.draggable = workspaceCanEdit();
        div.dataset.twDraggable = 'true';
        // The row is the control (5f): Enter, or a click on its "Place…",
        // opens Place… (an English row: its pattern chooser), a dialog
        // either way. A click anywhere else on it is still a drag.
        div.setAttribute('aria-haspopup', 'dialog');
        const facts = [c.department || '', `${c.credit_hours || '?'} ${IS_AR ? 'س' : 'cr'}`, meetingShapeLabel(c), programmeChip(c),
          `${IS_AR ? 'سعة' : 'cap'} ${c.max_per_section || '?'}`, meetings > 1 ? PLACE_WORDS.meetingsWeek(meetings) : ''];
        div.innerHTML = `
          <span class="tw-section-head"><span class="code">${esc(c.course_code)} <bdi>${esc(secLabel)}</bdi></span><span class="tw-place-hint" aria-hidden="true">${esc(PLACE_WORDS.hint)}</span></span>
          <span class="meta ux-meta">${facts.filter(Boolean).map(part => `<span>${esc(part)}</span>`).join('')}</span>
          <span class="meta ux-meta"><span>${IS_AR ? `${used}/${planned} موضوعة` : `${used}/${planned} placed`}</span><span>${IS_AR ? `${c.total_demand} طالب` : `demand ${c.total_demand}`}</span></span>
        `;
        div.addEventListener('dragstart', (e) => {
          if (!workspaceCanEdit()) { e.preventDefault(); return; }
          e.dataTransfer.setData('text/plain', JSON.stringify({
            type: 'create_planned',
            course_code: c.course_code,
            course_key: c.course_key,
            course_number: c.course_number,
            course_name: c.course_name,
            section_label: secLabel,
            department: c.department || '',
            credit_hours: c.credit_hours || 0,
            max_per_section: c.max_per_section || 40,
            total_students: c.total_demand || 0,
            required_meetings_per_section: c.required_meetings_per_section || 1,
            programme_term: c.programme_term,
          }));
          e.dataTransfer.effectAllowed = 'copy';
        });
        if (globalThis.TimetableMeetingPolicy?.isEnglish(c)) {
          div._twEnglish = () => chooseEnglishWorkspacePattern({ ...c, type: 'create_planned', section_label: secLabel });
        } else {
          div._twPlace = placeRequestOf(c, secLabel);
        }
      });
    });
  });
  setLeftCount(leftToPlace);
  listNav?.refresh();
  renderBoardTabs();
  renderWorkspaceQuality();
}

/* The labels of a course placed anywhere in the scenario, as the server
   names them. An older server without the list: the first `used_sections`
   labels count as used, as before. */
function usedSectionLabels(c) {
  const placed = Array.isArray(c.used_section_labels)
    ? c.used_section_labels
    : Array.from({ length: Number(c.used_sections) || 0 }, (_, i) => `S${i + 1}`);
  return new Set(placed.map(label => String(label).trim().toUpperCase()));
}
/* The labels a course's next sections take: the first free S1, S2, … (with
   S1 and S3 placed the next are S2 and S4, never S3 again). */
function freeSectionLabels(c) {
  const count = Math.max(Number(c.remaining_sections) || 0, 0);
  const used = usedSectionLabels(c);
  const free = [];
  for (let n = 1; free.length < count && n <= count + used.size; n++) {
    if (!used.has(`S${n}`)) free.push(`S${n}`);
  }
  return free;
}
/* The weekly shape a course is set to in this scenario ("2 × 100 min"), in
   the page's language, from its budget row; '' for a course on its credit
   hours' standard pattern, which says nothing new. */
function meetingShapeLabel(c) {
  return (IS_AR ? c?.meeting_pattern_label_ar : c?.meeting_pattern_label) || '';
}
/* What a course's programmes decided, when it is news: "programme default
   2 × 100 min" for a course that differs from it, "programmes differ" when
   they do; '' for any other course, and on a page without the course editor. */
function programmeChip(c) {
  return globalThis.TimetableCourseEditor?.programmeChip?.(c, IS_AR) || '';
}

/* What Place… is asked to place (5f), from a budget row or a list row's
   drag payload: the course's identity, the label, the seats, how many
   meetings a week it needs and its programme term. */
function placeRequestOf(c, label = c.section_label) {
  return {
    course_code: c.course_code, course_key: c.course_key || c.course_code, course_name: c.course_name || c.course_code,
    section_label: label, capacity: Number(c.max_per_section) || 40,
    required: Number(c.required_meetings_per_section) || 1, programme_term: c.programme_term,
  };
}

/* The list's grids: one per term (or one for the unplaced sections), each row
   one cell, the cell the keyboard's stop. */
function listGrid(labelledBy, describe) {
  const grid = document.createElement('div');
  grid.className = 'tw-term-list';
  grid.setAttribute('role', 'grid');
  grid.setAttribute('aria-labelledby', labelledBy);
  if (describe) grid.setAttribute('aria-describedby', 'twListKeys');
  return grid;
}
function listRow(grid, key) {
  const row = document.createElement('div');
  row.className = 'ux-grid-row';
  row.setAttribute('role', 'row');
  const cell = document.createElement('div');
  cell.setAttribute('role', 'gridcell');
  cell.dataset.focusKey = key;
  row.appendChild(cell);
  grid.appendChild(row);
  return cell;
}

/* ── Conflicts ── */
async function loadConflicts() {
  const boardId = TW.boardId;
  const scenarioId = TW.scenarioId;
  if (!TW.boardId) return;
  const data = await twFetch(`/ops/tw/boards/${TW.boardId}/conflicts/`);
  if (TW.boardId !== boardId || TW.scenarioId !== scenarioId) return;
  if (data) {
    TW.conflicts = data;
    TW.conflictsBoardId = boardId;
  } else {
    // A failed load leaves this board's clashes unknown: an edit may have
    // changed them, so the earlier answer is not shown as current.
    TW.conflicts = {};
    TW.conflictsBoardId = null;
  }
  // A failed load redraws too: the inspector then says this board's clashes
  // are not loaded, instead of keeping an earlier or another board's list.
  const activeTab = document.querySelector('.tw-right .tw-panel-tab.active');
  renderRightPanel((activeTab && activeTab.dataset.tab) || 'issues');
  updateQuickStats();
}

/* ── Publish ──
   Publishing is the server's decision (check_publish_readiness): it blocks on
   more than this page's critical count — unroomed meetings, room clashes,
   missing sections, patterns. Readiness is read on scenario load and after each
   edit (cached against TW.dataVersion), so the button says before any click
   whether the scenario can be published, and a refusal lists the reasons. */
// Bilingual wording for every blocker/warning code the server returns
// (core/services/timetable_workspace.py, check_publish_readiness, whose
// docstring lists the vocabulary). An unknown code falls back to the server's
// English sentence, so a new server-side check is never shown blank.
const plural = (n, one, many) => `${n} ${n === 1 ? one : many}`;
const READINESS_ITEM_TEXT = {
  no_boards: () => IS_AR ? 'السيناريو بلا لوحات.' : 'The scenario has no boards.',
  board_no_placements: p => IS_AR ? `اللوحة «${p.board_label}» بلا شعب موضوعة.` : `Board “${p.board_label}” has no sections placed.`,
  board_critical_conflicts: p => IS_AR ? `اللوحة «${p.board_label}»: ${p.count} تعارضات مانعة.` : `Board “${p.board_label}”: ${plural(p.count, 'blocking clash', 'blocking clashes')}.`,
  board_blocked_slot_placements: p => {
    const slots = (p.slots || []).join('، ');
    return IS_AR ? `اللوحة «${p.board_label}»: ${p.count} لقاءات في أوقات محجوبة${slots ? ` (${slots})` : ''}.`
      : `Board “${p.board_label}”: ${plural(p.count, 'meeting', 'meetings')} on blocked times${slots ? ` (${(p.slots || []).join(', ')})` : ''}.`;
  },
  board_room_conflicts: p => IS_AR ? `اللوحة «${p.board_label}»: ${p.count} قاعات محجوزة مرتين.` : `Board “${p.board_label}”: ${plural(p.count, 'room double-booked', 'rooms double-booked')}.`,
  board_sections_without_rooms: p => IS_AR ? `اللوحة «${p.board_label}»: ${p.count} لقاءات بلا قاعة.` : `Board “${p.board_label}”: ${plural(p.count, 'meeting', 'meetings')} without a room.`,
  missing_required_section: p => IS_AR
    ? `${p.course_code}: ${p.count} من ${p.planned_sections} شعب لم توضع (المستوى ${p.programme_term}).`
    : `${p.course_code}: ${p.count} of ${p.planned_sections} sections not placed (term ${p.programme_term}).`,
  incomplete_section_pattern: p => IS_AR
    ? `${p.course_code} ${p.section}: ${p.placed_meetings} من ${p.expected_meetings} لقاءات موضوعة.`
    : `${p.course_code} ${p.section}: ${p.placed_meetings} of ${p.expected_meetings} meetings placed.`,
  invalid_section_pattern: p => IS_AR
    ? `${p.course_code} ${p.section}: نمط اللقاءات غير مسموح${p.detail ? ` (${p.detail})` : ''}.`
    : `${p.course_code} ${p.section}: meeting pattern not allowed${p.detail ? ` (${p.detail})` : ''}.`,
  board_warnings: p => IS_AR ? `اللوحة «${p.board_label}»: ${p.count} تحذيرات.` : `Board “${p.board_label}”: ${plural(p.count, 'warning', 'warnings')}.`,
  cross_board_conflicts: p => IS_AR
    ? `${p.count} تداخلات بين اللوحات يشترك فيها ${p.threshold} طالباً أو أكثر.`
    : `${plural(p.count, 'cross-board overlap', 'cross-board overlaps')} shared by ${p.threshold} or more students.`,
  // An English course and a co-course whose shared students cannot all take
  // both (the English access rule, docs/ENGLISH-ACCESS-DOR.md): a warning,
  // never a blocker. A manual move into the English hours is saved, and said
  // here. Each code is isolated, so Arabic never reverses the pair.
  english_access_blocked: p => {
    const pair = `${isolatedText(p.english_code || '')} × ${isolatedText(p.course_code || '')}`;
    const n = Number(p.count) || 0;
    const held = (p.blocking_sections || []).map(isolatedText).join(IS_AR ? '، ' : ', ');
    return IS_AR
      ? `إتاحة الإنجليزية: ${pair}: ${pluralAr(n, { one: 'طالب واحد يحتاج المقررين ولا يستطيع أخذهما معاً', two: 'طالبان يحتاجان المقررين ولا يستطيعان أخذهما معاً', few: '{n} طلاب يحتاجون المقررين ولا يستطيعون أخذهما معاً', many: '{n} طالباً يحتاجون المقررين ولا يستطيعون أخذهما معاً', other: '{n} طالب يحتاجون المقررين ولا يستطيعون أخذهما معاً' })}${held ? ` (في ساعات الإنجليزية: ${held})` : ''}.`
      : `English access: ${pair}: ${n} ${n === 1 ? 'student who needs both cannot' : 'students who need both cannot'} take both${held ? ` (in the English hours: ${held})` : ''}.`;
  },
  // A class that needs a room, in a window kept for online courses (stage 3,
  // B4): a warning, never a blocker. The pair, the window and the times are
  // each isolated, so Arabic never reverses them.
  online_window_room_class: p => {
    const name = isolatedText([p.course_code, p.section].filter(Boolean).join(' '));
    const when = `${dayText(p.day)} ${isolatedText(`${p.start}–${p.end}`)}`;
    return IS_AR
      ? `تجتمع ${name} في «${onlineWindowName(p.slot_label)}» (${when})، وهي فترة مخصصة للمقررات عن بُعد.`
      : `${name} meets in ${onlineWindowName(p.slot_label)} (${when}), a window kept for online courses.`;
  },
  // A placed section of a course set to a weekly shape (2 × 100 min) whose
  // meetings sit in other columns: a warning, never a blocker. A manual move
  // is never refused for it (owner rule): it is saved, and said here. Both
  // shapes are worded from their minutes (`expected_durations`,
  // `placed_minutes`), the one form the item has in every language.
  section_meeting_pattern_mismatch: p => {
    const name = isolatedText([p.course_code, p.section].filter(Boolean).join(' '));
    const placed = meetingLengthsText(p.placed_minutes);
    const expected = meetingLengthsText(p.expected_durations);
    return IS_AR
      ? `تجتمع ${name} بواقع ${placed}، لكن المقرر مضبوط على ${expected}. انقل لقاءاتها إلى أعمدة مدتها ١٠٠ دقيقة، أو احذفها ثم شغّل «تحسين».`
      : `${name} meets ${placed} but the course is set to ${expected}. Move its meetings into 100-minute columns, or remove it and run Optimise.`;
  },
  // One section at different days or times on two boards, and one room two
  // boards use at the same time: warnings, never blockers. A manual move that
  // causes either is saved, and said here. Each name, room and time is
  // isolated, so Arabic never reverses them.
  cross_board_section_times: p => {
    const n = Number(p.count) || 0;
    const named = readinessExamples(p, one => `${isolatedText(`${one.course_code} ${one.section}`)} (${(one.boards || [])
      .map(board => `${isolatedText(board.board_label)}: ${(board.meetings || []).map(meetingTimeText).join(IS_AR ? '، ' : ', ')}`).join(' / ')})`);
    return IS_AR
      ? `${pluralAr(n, { one: 'شعبة واحدة', two: 'شعبتان', few: '{n} شعب', many: '{n} شعبةً', other: '{n} شعبة' })} في أيام أو أوقات مختلفة بين اللوحات: ${named}.`
      : `${plural(n, 'section', 'sections')} at different days or times on different boards: ${named}.`;
  },
  cross_board_room_conflicts: p => {
    const n = Number(p.count) || 0;
    const named = readinessExamples(p, one => `${isolatedText(one.room)} ${meetingTimeText(one)} (${(one.sections || [])
      .map(s => `${isolatedText(`${s.course_code} ${s.section}`)} ${IS_AR ? 'على' : 'on'} ${(s.board_labels || []).map(isolatedText).join(' + ')}`).join(IS_AR ? '، ' : ', ')})`);
    return IS_AR
      ? `${pluralAr(n, { one: 'لقاء واحد', two: 'لقاءان', few: '{n} لقاءات', many: '{n} لقاءً', other: '{n} لقاء' })} في قاعة محجوزة في لوحة أخرى في الوقت نفسه: ${named}.`
      : `${plural(n, 'meeting', 'meetings')} in a room also booked on another board at that time: ${named}.`;
  },
  // A meeting at a time its teacher's rules forbid: a warning, never a blocker.
  board_teacher_rule_violations: p => {
    const names = (p.teachers || []).map(isolatedText).join(IS_AR ? '، ' : ', ');
    const n = Number(p.count) || 0;
    return IS_AR
      ? `اللوحة «${p.board_label}»: ${pluralAr(n, { one: 'لقاء واحد', two: 'لقاءان', few: '{n} لقاءات', many: '{n} لقاءً', other: '{n} لقاء' })} خارج أوقات تدريس المدرّس${names ? ` (${names})` : ''}.`
      : `Board “${p.board_label}”: ${n} meeting${n === 1 ? '' : 's'} outside the teacher’s teaching times${names ? ` (${names})` : ''}.`;
  },
  // A course set to 2 × 100 min in a scenario with no 100-minute column an
  // in-person class may use: no engine can place its in-person sections.
  meeting_pattern_no_window: p => {
    const course = isolatedText(p.course_code || '');
    const expected = meetingLengthsText(p.expected_durations);
    return IS_AR
      ? `${course} مضبوط على ${expected}، لكن هذا السيناريو بلا عمود مدته ١٠٠ دقيقة للمحاضرات الحضورية. استخدم «تعديل الفترات الزمنية…» لإضافة عمود.`
      : `${course} is set to ${expected}, but this scenario has no 100-minute column for in-person classes. Use Edit time slots… to add one.`;
  },
};
/* The examples a readiness item names, and how many it does not. */
function readinessExamples(p, words) {
  const named = (p.examples || []).map(words).join(IS_AR ? '؛ ' : '; ');
  const more = Number(p.more) || 0;
  return more > 0 ? `${named}${IS_AR ? ` و${more} غيرها` : ` +${more} more`}` : named;
}
const meetingTimeText = m => `${dayText(m.day)} ${isolatedText(`${m.start}–${m.end}`)}`;
/* Meeting lengths in words, shortest first: "2 × 75 min" when they are one
   length, else "75 + 100 min"; in Arabic in the digits the server's shape
   labels use ("٢ × ١٠٠ دقيقة", core/services/timetable_meeting_shape.py), so
   a shape reads as its label does on the course list. */
function meetingLengthsText(minutes) {
  const lengths = (Array.isArray(minutes) ? minutes : []).map(Number).filter(n => n > 0).sort((a, b) => a - b);
  if (!lengths.length) return '—';
  const text = lengths.length > 1 && lengths.every(n => n === lengths[0]) ? `${lengths.length} × ${lengths[0]}` : lengths.join(' + ');
  return IS_AR ? `${text.replace(/\d/g, digit => '٠١٢٣٤٥٦٧٨٩'[digit])} دقيقة` : `${text} min`;
}
/* An online window's label as the page says it: a default window
   (timetable_autoplace.DEFAULT_LAB_SLOTS, "Online N") in the page's language,
   any other label as it was typed, isolated. */
function onlineWindowName(label) {
  const text = String(label ?? '').trim();
  const number = /^Online (\d+)$/.exec(text)?.[1];
  if (number) return IS_AR ? `عن بُعد ${number}` : `Online ${number}`;
  return text ? isolatedText(text) : '—';
}
function readinessItemText(item) {
  if (!item) return '';
  const params = { ...(item.params || {}), board_label: item.board_label || '', count: item.count };
  const render = READINESS_ITEM_TEXT[item.code];
  return render ? render(params) : (item.message || item.code || '');
}
/* The board a readiness item is about: its own, or for a section not yet
   placed anywhere, the board of its programme term. */
function readinessItemBoard(item) {
  if (item?.board_id) return item.board_id;
  const term = item?.params?.programme_term;
  if (term == null) return null;
  return TW.boards.find(board => Number(board.nominal_term) === Number(term))?.id || null;
}

/* One readiness check per scenario and data version: callers arriving while it
   runs share it (a board click no longer starts another full check). The
   background refresh after an edit waits for edits to settle and fails quietly;
   only Publish itself (force) reports a failure. */
let readinessRequest = null;
let readinessTimer = null;
function scheduleReadinessRefresh() {
  clearTimeout(readinessTimer);
  // Scheduled is as good as running for what the page says: "checking".
  TW.readinessLoading = true;
  readinessTimer = setTimeout(() => { refreshPublishReadiness(); }, 800);
}
function refreshPublishReadiness(force = false) {
  const scenarioId = TW.scenarioId;
  // A scheduled check that turns out not to be needed is not "checking".
  if (!scenarioId || TW.scenario?.status === 'published') {
    TW.readiness = null; TW.readinessLoading = Boolean(readinessRequest); renderPublishState(); return Promise.resolve(null);
  }
  if (!force && TW.readiness && TW.readinessVersion === TW.dataVersion) {
    TW.readinessLoading = Boolean(readinessRequest); renderPublishState(); return Promise.resolve(TW.readiness);
  }
  const version = TW.dataVersion;
  // Background callers share one request per version. Publish (force) asks on
  // its own and reports a failure: joining a quiet request would make a failed
  // check a silent click.
  if (!force && readinessRequest && readinessRequest.scenarioId === scenarioId && readinessRequest.version === version) {
    return readinessRequest.promise;
  }
  TW.readinessLoading = true;
  renderPublishState();
  if (document.querySelector('.tw-right .tw-panel-tab.active')?.dataset.tab === 'issues') renderRightPanel('issues');
  const promise = (async () => {
    try {
      const data = await twFetch(`/ops/tw/scenarios/${scenarioId}/readiness/`, { _quiet: !force });
      if (TW.scenarioId !== scenarioId) return null;
      // An answer about older data never replaces one about newer data.
      if (data?.readiness && version >= TW.readinessVersion) { TW.readiness = data.readiness; TW.readinessVersion = version; }
      return data?.readiness || null;
    } finally {
      if (readinessRequest?.promise === promise) readinessRequest = null;
      TW.readinessLoading = Boolean(readinessRequest);
      renderReadinessViews();
    }
  })();
  if (!force) readinessRequest = { scenarioId, version, promise };
  return promise;
}

/* Everything that shows a readiness answer: Publish, the counts, the board
   flags, and the Issues tab when it is open (it lists the board's blockers, so
   without a redraw it shows the previous answer). */
function renderReadinessViews() {
  renderPublishState();
  renderWorkspaceQuality();
  renderBoardTabs();
  const activeTab = document.querySelector('.tw-right .tw-panel-tab.active');
  if (activeTab?.dataset.tab === 'issues') renderRightPanel('issues');
}

/* The publish blockers the server places on one board (its critical clashes
   are already counted from the board's own conflicts). A section not placed
   anywhere belongs to the board of its programme term. */
function boardReadinessBlockers(boardId) {
  if (!TW.readiness || boardId == null) return [];
  return readinessBlockers(TW.readiness)
    .filter(item => item.code !== 'board_critical_conflicts' && readinessItemBoard(item) === boardId);
}

function readinessBlockers(readiness) {
  if (!readiness) return [];
  if (Array.isArray(readiness.blocker_items) && readiness.blocker_items.length) return readiness.blocker_items;
  return (readiness.blockers || []).map(text => ({ code: '', message: text }));
}
function readinessWarnings(readiness) {
  if (!readiness) return [];
  if (Array.isArray(readiness.warning_items) && readiness.warning_items.length) return readiness.warning_items;
  return (readiness.warnings || []).map(text => ({ code: '', message: text }));
}

/* Publish is the one primary action, and only when the server says the
   scenario is ready. Blocked, it is a neutral button that names the count and
   opens the reasons. */
function renderPublishState() {
  const button = $('twPublish');
  if (!button) return;
  const label = $('twPublishLabel');
  const icon = $('twPublishIcon');
  const published = TW.scenario?.status === 'published';
  const blockers = readinessBlockers(TW.readiness).length;
  // The label keeps the last known count while a newer check runs; the button
  // becomes the primary only on an answer about the current data.
  const known = Boolean(TW.readiness);
  const fresh = known && TW.readinessVersion === TW.dataVersion;
  button.disabled = !workspaceCanEdit() || published;
  const ready = fresh && blockers === 0 && !published;
  button.classList.toggle('btn-primary', ready);
  button.classList.toggle('btn-neutral', !ready);
  if (icon) icon.hidden = !(known && blockers > 0);
  let text = T.publish;
  if (published) text = T.published;
  else if (known && blockers > 0) text = IS_AR ? `نشر · ${blockers} موانع` : `Publish · ${blockers} ${blockers === 1 ? 'blocker' : 'blockers'}`;
  if (label) label.textContent = text;
  button.title = published
    ? (IS_AR ? 'هذا السيناريو منشور ولا يمكن تعديله.' : 'This scenario is published and read-only.')
    : viewOnlyScenario() ? REFUSAL.viewOnly
    : TW.readinessLoading ? T.checking
    : known && blockers > 0 ? (IS_AR ? 'اعرض ما يمنع النشر' : 'See what blocks publishing')
    : (IS_AR ? 'نشر السيناريو: يصبح للقراءة فقط' : 'Publish the scenario: it becomes read-only');
}

function readinessListHtml(items, tone) {
  if (!items.length) return '';
  return `<ul class="tw-readiness-list" data-tone="${tone}">${items.map(item => `<li>
    <span class="ux-tone-icon" data-tone="${tone}" aria-hidden="true"></span>
    <span>${esc(readinessItemText(item))}</span>
    ${(() => { const board = readinessItemBoard(item);
      return board && board !== TW.boardId && TW.boards.some(row => row.id === board)
        ? `<button type="button" class="btn btn-sm btn-neutral tw-readiness-go" data-board="${board}">${IS_AR ? 'افتح اللوحة' : 'Open board'}</button>` : ''; })()}
  </li>`).join('')}</ul>`;
}

async function showPublishBlockers(readiness) {
  const blockers = readinessBlockers(readiness);
  const warnings = readinessWarnings(readiness);
  const body = `<p class="tw-readiness-lead">${IS_AR
    ? 'لا يمكن نشر هذا السيناريو حتى تُحل هذه المشاكل:'
    : 'This scenario cannot be published until these are resolved:'}</p>
    ${readinessListHtml(blockers, 'critical')}
    ${warnings.length ? `<p class="tw-readiness-lead">${IS_AR ? 'تحذيرات لا تمنع النشر:' : 'Warnings that do not block publishing:'}</p>${readinessListHtml(warnings, 'warning')}` : ''}`;
  const shown = dlg.confirm({
    title: IS_AR ? 'النشر غير متاح بعد' : 'Not ready to publish',
    body, kind: 'danger', confirmText: IS_AR ? 'حسناً' : 'OK',
  });
  wireReadinessLinks();
  await shown;
}

/* "Open board" in a readiness list takes the user to that board. It closes the
   dialog by CANCELLING it — the same list sits in the publish confirmation,
   whose confirm button publishes. */
function wireReadinessLinks() {
  setTimeout(() => {
    document.querySelectorAll('.dlg-backdrop .tw-readiness-go').forEach(button => button.addEventListener('click', () => {
      document.querySelector('.dlg-backdrop .btn-cancel')?.click();
      selectBoard(Number(button.dataset.board));
    }));
  }, 0);
}

async function publishScenario() {
  if (!workspaceCanEdit()) return;
  const scenarioId = TW.scenarioId;
  if (!TW.scenarioId) return;

  const readiness = await refreshPublishReadiness(true);
  if (TW.scenarioId !== scenarioId) return;
  if (!readiness) return;  // twFetch already said why
  if (readinessBlockers(readiness).length) { await showPublishBlockers(readiness); return; }

  const warnings = readinessWarnings(readiness);
  const body = `<p class="tw-readiness-lead">${IS_AR
    ? 'بعد النشر يصبح هذا السيناريو للقراءة فقط.'
    : 'Once published, this scenario becomes read-only.'}</p>
    ${warnings.length ? `<p class="tw-readiness-lead">${IS_AR ? 'تحذيرات لا تمنع النشر:' : 'Warnings that do not block publishing:'}</p>${readinessListHtml(warnings, 'warning')}` : ''}`;
  const confirmed = dlg.confirm({ title: T.publishConfirm, body, kind: 'warning', confirmText: T.publish });
  wireReadinessLinks();
  const ok = await confirmed;
  if (!ok) return;
  if (!workspaceCanEdit() || TW.scenarioId !== scenarioId) return;

  let refused = null;
  const data = await twFetch(`/ops/tw/scenarios/${TW.scenarioId}/publish/`, {
    method: 'POST', headers: {'Content-Type': 'application/json'}, body: '{}',
    _onError: body => {
      const error = body?.error;
      if (error?.code !== 'PUBLISH_BLOCKED') return false;
      refused = error.details || {};
      return true;
    },
  });
  if (refused) {
    TW.readiness = { ready: false, ...refused };
    TW.readinessVersion = TW.dataVersion;
    renderReadinessViews();
    await showPublishBlockers(TW.readiness);
    return;
  }
  if (!data) return;
  notify.success(T.published_ok);
  TW.scenario = data.scenario;
  TW.readiness = null;
  updateValidationBadge();
  syncWorkspaceControls();
}

function exportScenario(mode) {
  if (!TW.scenarioId) { notify.error(IS_AR ? 'اختر سيناريو' : 'No scenario selected'); return; }
  const params = new URLSearchParams();
  const search = activeWorkspaceSearch();
  if (mode === 'per-plan' && search) params.set('search', search);
  const suffix = params.toString() ? `?${params.toString()}` : '';
  const url = mode === 'per-plan'
    ? `/ops/tw/scenarios/${TW.scenarioId}/export-per-plan${suffix}`
    : `/ops/tw/scenarios/${TW.scenarioId}/export.xlsx`;
  // Downloaded on the page (safe-fetch.js): an error is a toast in words,
  // never a raw server page in a new tab; the Export button says it is busy.
  return safeDownload(url, { busyEl: $('twExport'), kind: 'export' });
}

/* ── Rendering ── */
function resetWorkspace() {
  TW.boards = []; TW.placements = []; TW.conflicts = {}; TW.conflictsBoardId = null; TW.capacityData = null;
  TW.quality = null; TW.undoStack = []; TW.redoStack = []; TW.selectedPlacementId = null;
  TW.readiness = null; TW.readinessVersion = -1; TW.qualityVersion = -1;
  TW.bestSeating = null; TW.bestSeatingRead = null;
  TW.sectionBudget = null; TW.unplacedSections = [];
  resetPlanLens();
  renderMeetingSummary();
  $('twBoardTabs').innerHTML = '';
  $('twSectionList').innerHTML = `<p class="tw-pane-empty">${IS_AR ? 'افتح سيناريو لعرض الشعب المطلوبة.' : 'Open a scenario to see its required sections.'}</p>`;
  $('twGrid').classList.add('d-none');
  $('twGrid').style.display = '';
  $('twEmptyState').style.display = '';
  $('twExport').disabled = true;
  $('twExportMenu').disabled = true;
  updateValidationBadge();
  renderWorkspaceQuality();
  syncWorkspaceControls();
}

/* Sections still to place on a board: the budget rows of its nominal term. */
function boardSectionsLeft(board) {
  if (!board || !TW.sectionBudget?.length) return null;
  return TW.sectionBudget
    .filter(row => Number(row.programme_term) === Number(board.nominal_term))
    .reduce((sum, row) => sum + Math.max(0, Number(row.remaining_sections) || 0), 0);
}

/* The open board: what the model knows, and while its clashes are unknown
   the board list's own count for them (rather than none). */
function activeBoardCritical(board) {
  const model = buildBoardIssues();
  return model.counts.critical + (model.known.conflicts ? 0 : (board.critical || 0));
}
/* What blocks publishing on a board that is not open: the publish check's
   items for it (a clash or room count counts each one), or, before any check,
   the board list's own clash count. */
const COUNTED_READINESS_CODES = new Set(['board_critical_conflicts', 'board_room_conflicts', 'board_sections_without_rooms', 'board_blocked_slot_placements']);
function otherBoardCritical(board) {
  if (!TW.readiness) return board.critical || 0;
  return readinessBlockers(TW.readiness)
    .filter(item => readinessItemBoard(item) === board.id)
    .reduce((sum, item) => sum + (COUNTED_READINESS_CODES.has(item.code) ? (item.count || 1) : 1), 0);
}

/* One board switcher: segmented buttons (not tabs — no arrow-key panels are
   promised). Each says what is wrong on its board — blocking issues, with the
   octagon — and how many sections are left; meetings and students are in its
   name and tooltip. */
function renderBoardTabs() {
  const wrap = $('twBoardTabs');
  // A re-render replaces the buttons: keep the keyboard on the same board.
  const focusedBoard = wrap.contains(document.activeElement) ? document.activeElement.dataset.boardId : null;
  wrap.innerHTML = '';
  TW.boards.forEach(b => {
    const btn = document.createElement('button');
    btn.type = 'button';
    btn.className = 'ux-seg-item';
    btn.dataset.boardId = String(b.id);
    const active = b.id === TW.boardId;
    if (active) btn.setAttribute('aria-current', 'true');
    const critical = active ? activeBoardCritical(b) : otherBoardCritical(b);
    const left = boardSectionsLeft(b);
    const students = `${b.primary_count || 0}${b.visitor_count ? ` + ${b.visitor_count}` : ''}`;
    const meetings = active ? TW.placements.length : (b.placement_count || 0);
    const parts = [
      IS_AR ? `${students} طالب` : `${students} students`,
      IS_AR ? `${meetings} لقاء` : `${meetings} meetings`,
    ];
    if (critical) parts.push(IS_AR ? `موانع النشر: ${critical}` : `${critical} ${critical === 1 ? 'issue blocks' : 'issues block'} publishing`);
    if (left) parts.push(IS_AR ? `${left} شعب لم توضع` : `${left} sections to place`);
    btn.title = parts.join(' · ');
    btn.setAttribute('aria-label', `${b.label}: ${parts.join(', ')}`);
    btn.innerHTML = `<bdi>${esc(b.label)}</bdi>`
      + (critical ? `<span class="ux-seg-flag" data-tone="critical"><span class="ux-tone-icon" data-tone="critical" aria-hidden="true"></span>${critical}</span>` : '')
      + (left ? `<span class="ux-seg-meta">${IS_AR ? `${left} متبقية` : `${left} left`}</span>` : '');
    btn.addEventListener('click', () => selectBoard(b.id));
    wrap.appendChild(btn);
  });
  // The strip's `.ux-overflow` keeps the board that has the keyboard (the one
  // focused again here), else the chosen board, in view after this and every
  // later render. It scrolls the STRIP only: scrollIntoView also scrolled the
  // page, on every keystroke.
  if (focusedBoard) wrap.querySelector(`[data-board-id="${focusedBoard}"]`)?.focus({ preventScroll: true });
}

/* The columns the scenario really uses: the server's effective config (its
   own, or the defaults). The page keeps no defaults of its own — it used to
   draw Lab 6 and no online windows where the scheduler had the opposite. */
function scenarioLectureSlots() {
  return (TW.scenario && (TW.scenario.effective_slot_config || TW.scenario.slot_config)) || [];
}
function scenarioLabSlots() {
  return (TW.scenario && (TW.scenario.effective_lab_slot_config || TW.scenario.lab_slot_config)) || [];
}

function renderGrid() {
  renderGridWithSlots(scenarioLectureSlots(), scenarioLabSlots());
}

/* ── Block-slots mode ──
   The scenario's blocked cells, and the whole days and whole periods they
   fill (as the split view's splitBlockContext): a day when every column start
   of the scenario (lecture and lab, online windows included) is blocked on
   it, the cells a whole-day block writes (`_scenario_column_starts` in the
   views); a period when its start is blocked on every teaching day. */
function blockContext(columns) {
  const blocked = new Set((TW.scenario?.blocked_slots || []).map(b => `${b.day}|${b.start}`));
  const starts = [...new Set((columns || []).map(column => column && column.start).filter(Boolean))];
  const dayFull = new Set(DAYS.filter(day => starts.length && starts.every(start => blocked.has(`${day}|${start}`))));
  const periodFull = new Set(starts.filter(start => DAYS.every(day => blocked.has(`${day}|${start}`))));
  return { blocked, dayFull, periodFull };
}

function blockDayName(day) {
  const index = DAYS.indexOf(day);
  return (IS_AR ? DAY_LABELS[index] : DAY_NAMES_EN[index]) || day;
}

function blockScopeKey(head) {
  return head.dataset.blockDay ? `day|${head.dataset.blockDay}` : `period|${head.dataset.blockStart}`;
}

/* A day name (`{day}`) or a period header (`{start, end}`). In block mode it
   holds a toggle button that blocks or unblocks all of it (blockScope),
   pressed when it is blocked in full; elsewhere it is a plain label, hatched
   with a tooltip when blocked in full, and it holds a hover block toggle
   (addBlockToggle). The same day or period in the board's other tables
   repeats the button for the mouse; only its first is a Tab stop. */
function decorateBlockHead(head, scope, ctx) {
  const full = scope.day ? ctx.dayFull.has(scope.day) : ctx.periodFull.has(scope.start);
  const name = scope.day ? blockDayName(scope.day) : `${scope.start}–${scope.end}`;
  head.classList.toggle('tw-blocked-all', full);
  if (!TW.blockMode) {
    if (full) head.title = scope.day ? BLOCK_WORDS.dayBlocked(name) : BLOCK_WORDS.periodBlocked(name);
    addBlockToggle(head, scope.day ? { kind: 'day', day: scope.day } : { kind: 'period', start: scope.start, end: scope.end }, full);
    return;
  }
  const button = document.createElement('button');
  button.type = 'button';
  button.className = 'tw-block-head';
  if (scope.day) button.dataset.blockDay = scope.day;
  else { button.dataset.blockStart = scope.start; button.dataset.blockEnd = scope.end; }
  button.setAttribute('aria-pressed', full ? 'true' : 'false');
  button.setAttribute('aria-label', scope.day ? BLOCK_WORDS.dayName(name) : BLOCK_WORDS.periodName(name));
  button.title = scope.day
    ? (full ? BLOCK_WORDS.unblockDay(name) : BLOCK_WORDS.blockDay(name))
    : (full ? BLOCK_WORDS.unblockPeriod(name) : BLOCK_WORDS.blockPeriod(name));
  if (!TW.blockHeadStops) TW.blockHeadStops = new Set();
  const key = blockScopeKey(button);
  if (TW.blockHeadStops.has(key)) button.tabIndex = -1;
  else TW.blockHeadStops.add(key);
  button.append(...head.childNodes);
  head.appendChild(button);
  button.addEventListener('click', event => {
    event.stopPropagation();
    blockScope(button);
  });
}

/* ── Hover block toggles (owner, 2026-12-06: as on the exam timetable) ──
   Every cell, day name and period header holds a small no-entry toggle. It
   shows while the pointer is over its cell or label, a pressed one (blocked)
   always shows on a cell, and a click blocks or unblocks that cell, or the
   whole day or period at once (the label's own toggle in block mode does the
   same). They are for the pointer only: the board is one Tab stop
   (boardNav), and the keyboard blocks in block mode, where the day names and
   period headers are the toggles themselves. A touch screen has no hover:
   the stylesheet hides them there, and Block slots mode blocks by tapping.
   A published scenario draws none. */
const BLOCK_TOGGLE_SVG = 'http://www.w3.org/2000/svg';
function blockToggleIcon() {
  const svg = document.createElementNS(BLOCK_TOGGLE_SVG, 'svg');
  svg.setAttribute('class', 'tw-block-icon');
  svg.setAttribute('viewBox', '0 0 16 16');
  svg.setAttribute('aria-hidden', 'true');
  svg.setAttribute('focusable', 'false');
  const ring = document.createElementNS(BLOCK_TOGGLE_SVG, 'circle');
  ring.setAttribute('cx', '8');
  ring.setAttribute('cy', '8');
  ring.setAttribute('r', '6.25');
  const bar = document.createElementNS(BLOCK_TOGGLE_SVG, 'path');
  bar.setAttribute('d', 'M4.75 8h6.5');
  svg.append(ring, bar);
  return svg;
}

function blockTogglesDrawn() {
  return Boolean(TW.scenarioId && TW.scenario && TW.scenario.status !== 'published' && !viewOnlyScenario());
}

/* One toggle: `{kind: 'cell', day, start, end}`, `{kind: 'day', day}` or
   `{kind: 'period', start, end}`. Off while the workspace is busy, as every
   write is (`data-tw-mutation`, syncWorkspaceControls). */
function addBlockToggle(host, scope, pressed) {
  if (!blockTogglesDrawn()) return null;
  const toggle = document.createElement('button');
  toggle.type = 'button';
  toggle.className = 'tw-block-toggle';
  toggle.tabIndex = -1;
  toggle.dataset.twMutation = '';
  toggle.disabled = !workspaceCanEdit();
  toggle.dataset.blockScope = scope.kind;
  if (scope.day) toggle.dataset.blockDay = scope.day;
  if (scope.start) {
    toggle.dataset.blockStart = scope.start;
    toggle.dataset.blockEnd = scope.end;
  }
  toggle.setAttribute('aria-pressed', pressed ? 'true' : 'false');
  const day = scope.day ? blockDayName(scope.day) : '';
  const range = scope.start ? `${scope.start}–${scope.end}` : '';
  if (scope.kind === 'cell') {
    toggle.setAttribute('aria-label', BLOCK_WORDS.toggleCell(day, range));
    toggle.title = pressed ? BLOCK_WORDS.unblockCell : BLOCK_WORDS.blockCell;
  } else if (scope.kind === 'day') {
    toggle.setAttribute('aria-label', BLOCK_WORDS.toggleDay(day));
    toggle.title = pressed ? BLOCK_WORDS.unblockDay(day) : BLOCK_WORDS.blockDay(day);
  } else {
    toggle.setAttribute('aria-label', BLOCK_WORDS.blockPeriod(range));
    toggle.title = pressed ? BLOCK_WORDS.unblockPeriod(range) : BLOCK_WORDS.blockPeriod(range);
  }
  toggle.appendChild(blockToggleIcon());
  // The pointer's own control: pressing it leaves the keyboard where it was.
  toggle.addEventListener('mousedown', event => event.preventDefault());
  toggle.addEventListener('click', event => {
    // A double-click blocks once; it never blocks and then unblocks.
    if (event.detail > 1) return;
    if (scope.kind === 'cell') toggleBlockedCell(scope.day, scope.start);
    else blockScope(toggle);
  });
  host.appendChild(toggle);
  return toggle;
}

/* The mode draws the day names and period headers as buttons: the board is
   drawn again when it changes. Ended without a redraw (its scenario went
   away or was published), the buttons go back to plain labels in place. */
function setBlockMode(on, { redraw = true } = {}) {
  const next = Boolean(on);
  const changed = TW.blockMode !== next;
  TW.blockMode = next;
  syncBlockModeControls();
  document.body.classList.toggle('tw-block-mode', next);
  if (!changed) return;
  if (redraw && TW.loadedBoardId != null && !$('twGrid').classList.contains('d-none')) renderGrid();
  else if (!next) document.querySelectorAll('#twGrid .tw-block-head').forEach(button => button.replaceWith(...button.childNodes));
}

/* The scenario menu's item says what it will do; the banner shows while the
   mode is on. */
function syncBlockModeControls() {
  const title = $('twBlockModeTitle'), desc = $('twBlockModeDesc'), banner = $('twBlockBanner');
  if (title) title.textContent = TW.blockMode ? BLOCK_WORDS.menuStop : BLOCK_WORDS.menuStart;
  if (desc) desc.textContent = TW.blockMode ? BLOCK_WORDS.menuStopDesc : BLOCK_WORDS.menuStartDesc;
  if (banner) banner.hidden = !TW.blockMode;
}

function toggleBlockMode() {
  if (!TW.blockMode && !workspaceCanEdit()) return;
  setBlockMode(!TW.blockMode);
  announceBoard(TW.blockMode ? BLOCK_WORDS.modeOn : BLOCK_WORDS.modeOff);
}

/* The banner's Done: the mode ends, and the keyboard goes to the scenario
   menu, where the mode is turned on again. */
function endBlockMode() {
  if (!TW.blockMode) return;
  toggleBlockMode();
  $('twMoreMenu')?.focus();
}

/* One write of the scenario's blocked slots: a cell `{day, start}`, or a
   whole day or period `{scope, day | start, blocked}`. twFetch refuses it
   while another write runs or the scenario is busy. An answer that changed
   nothing (a scope already as asked) keeps every read current. */
function writeBlockedSlots(body) {
  const scenarioId = TW.scenarioId;
  if (!scenarioId || TW.scenario?.status === 'published') return Promise.resolve(null);
  return twFetch(`/ops/tw/scenarios/${scenarioId}/blocked-slots/`, {
    method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body),
    _changed: answer => answer?.changed !== 0,
  }).then(data => (data && TW.scenarioId === scenarioId ? data : null));
}

/* After a write: the scenario keeps the server's list and the board is read
   again (its cells, its issues and the publish check follow the blocked
   cells); a write that changed nothing only draws the board again. */
async function afterBlockWrite(data) {
  TW.scenario = { ...TW.scenario, blocked_slots: data.blocked_slots || [] };
  if (TW.boardId && data.changed !== 0) await selectBoard(TW.boardId);
  else if (TW.loadedBoardId != null && !$('twGrid').classList.contains('d-none')) {
    renderGrid();
    renderBoardIssueViews();
  }
}

/* Block or unblock one cell: a click (or Enter) on an empty cell in block
   mode, or a cell's hover toggle. `occupied` counts the scenario's meetings
   at that time, on every board: a block never moves one. */
async function toggleBlockedCell(day, start) {
  if (!day || !start) return;
  const data = await writeBlockedSlots({ day, start });
  if (!data) return;
  const occupied = Number(data.occupied || 0);
  notify.success(BLOCK_WORDS.cellDone(data.blocked) + (data.blocked && occupied ? BLOCK_WORDS.occupied(occupied) : ''));
  await afterBlockWrite(data);
}

/* Block or unblock the whole day or whole period of a block button (block
   mode's, or a hover toggle). The server writes the cells (every column start
   of the day, or the period's start on every teaching day). A day or period
   blocked in full is unblocked, any other is blocked in full; unblocking also
   clears its cells blocked one by one. */
async function blockScope(head) {
  if (!head) return;
  const day = head.dataset.blockDay;
  const start = head.dataset.blockStart;
  if (!day && !start) return;
  const blocked = head.getAttribute('aria-pressed') !== 'true';
  const name = day ? blockDayName(day) : `${start}–${head.dataset.blockEnd}`;
  const key = blockScopeKey(head);
  const refocus = document.activeElement === head;
  const data = await writeBlockedSlots(day ? { scope: 'day', day, blocked } : { scope: 'period', start, blocked });
  if (!data) return;
  const occupied = Number(data.occupied || 0);
  notify.success((day ? BLOCK_WORDS.dayDone(name, data.blocked) : BLOCK_WORDS.periodDone(name, data.blocked))
    + (data.blocked && occupied ? BLOCK_WORDS.occupied(occupied) : ''));
  await afterBlockWrite(data);
  // The board was drawn again: the keyboard goes back to this day's or period's Tab stop.
  if (refocus) [...document.querySelectorAll('#twGrid .tw-block-head')].find(button => blockScopeKey(button) === key && button.tabIndex !== -1)?.focus();
}

// 20 pastel course colours (a way to find your place, not an identity).
const COURSE_COLORS = [
  '#D4E6F1','#D5F5E3','#FADBD8','#FCF3CF','#D7BDE2',
  '#A9DFBF','#F9E79F','#AED6F1','#F5CBA7','#A3E4D7',
  '#E8DAEF','#FDEBD0','#ABB2B9','#A2D9CE','#F5B7B1',
  '#D6DBDF','#ABEBC6','#FAD7A0','#D2B4DE','#AEB6BF',
];
function courseColorKey(code) {
  return String(code || '').replace(/\u00a0/g, ' ').trim().toUpperCase().replace(/\s+/g, '') || '__UNKNOWN__';
}
/* A course's colour from its identity (course key) alone, by an FNV-1a hash:
   the same on every board and every visit — it used to depend on the order
   courses were first drawn — and most often different for two courses
   sharing a code (20 colours: two courses on a board can share one, so the
   colour helps find a course; it does not identify it). A card keeps one
   pastel token, which its CSS mixes for the dark theme. */
function courseColor(identity) {
  const key = courseColorKey(identity);
  let hash = 0x811c9dc5;
  for (let i = 0; i < key.length; i++) {
    hash ^= key.charCodeAt(i);
    hash = Math.imul(hash, 0x01000193) >>> 0;
  }
  return COURSE_COLORS[hash % COURSE_COLORS.length];
}

function courseKeyOf(item) {
  return String(item?.course_key || item?.course_code || '').trim();
}

/* ── The plan lens (design record §7.2 item 6, 6d) ──
   Who sits where, by programme, and what each programme's per-plan file
   shows (`programme_view`, contract B). It comes with the quality read —
   `quality/?lens=1`, one seating on the server — and only while it is
   wanted (lensWanted): the first quality read of an opened or reset
   scenario, while the filter holds a programme or SHARED, on Selection's
   Refresh and after a programme mark is saved. Every other quality read is
   plain. `version` says which data it describes; every path that opens
   another scenario resets it (onScenarioChange, resetWorkspace and
   Generate's switch to the scenario it made). A read that brings no lens (it
   failed, or `plan_lens: null`) keeps what the lens had and marks it
   `failed`; `failedVersion` is the data that read was about, which is not
   asked again unless the user asks (Refresh) or the data moves on. The page
   holds no copy of the per-plan rule: the dims and the role words read the
   server's roles. */

// The quality read in flight ({scenarioId, version, lens, promise}) and the
// count that lets only the newest read land (contract C).
let qualityRead = null;
let qualityLoadRevision = 0;
function setQualityRead(read) {
  qualityRead = read;
  TW.qualityLoading = Boolean(read);
  TW.planLens.loading = Boolean(read?.lens);
}

function resetPlanLens() {
  // Whatever read is in flight answers for data that is gone (a reload after
  // a planner job keeps the data version but not the timetable): the quality
  // read in flight, which carries the lens, is forgotten with it.
  qualityLoadRevision++;
  TW.planLens = { plans: [], courses: {}, sections: {}, loaded: false };
  setQualityRead(null);
  TW.lensKeyShown = '';
  // The lanes describe the same data: the next lens read sorts them anew
  // (a scenario opened, reset, generated, or reloaded after a planner job).
  TW.lanes = null;
  TW.lanesResort = false;
  TW.lanesFailed = false;
  TW.lanesResortFailed = false;
  // A new sort shows every lane (another scenario's AI2 is not the lane
  // the user chose).
  TW.laneFocus = null;
  TW.laneGroup = null;
  // The student groups too, and whatever read of them is in flight.
  TW.studentGroups = noStudentGroups();
  studentGroupsRead = null;
  TW.groupFocus = null;
  TW.drawnBoardId = null;
}

/* The lens answers for the data now, or could not, and is not asked again
   for it unless the user asks. */
function lensCurrent() {
  const lens = TW.planLens;
  return lens.failedVersion === TW.dataVersion || Boolean(lens.loaded && !lens.failed && lens.version === TW.dataVersion);
}

const hasLensTokens = query => Boolean(query.programmes.length || query.shared);

/* Contract C: wanted while no lens has been read for this scenario since it
   opened or was reset, or while the filter holds a programme or SHARED. A
   Refresh and a mark save ask for it themselves. */
function lensWanted() {
  if (!TW.scenarioId) return false;
  if (!TW.planLens.loaded && !TW.planLens.failed) return true;
  return lanesWanted() || hasLensTokens(filterQuery());
}

/* A quality read's lens: its answer, or a failure (null), which keeps what
   the lens had. */
function takeLens(planLens, version) {
  if (planLens) {
    TW.planLens = { plans: [], courses: {}, sections: {}, ...planLens, loaded: true, failed: false, loading: false, version };
    return;
  }
  Object.assign(TW.planLens, { failed: true, failedVersion: version });
}

/* What the lens dims by now (contract D; the states of §7.4, 6d):
   'fresh'    the roles describe the data now;
   'updating' the data changed since and the board was dimmed for these same
              programmes: the old roles stay until the new ones arrive (a
              meeting they never saw is unknown, so not dimmed);
   'checking' no roles to show for these programmes yet (a read is out, or
              will be);
   'failed'   the last read brought no programme view: nothing is dimmed. */
function lensView(query = filterQuery()) {
  const lens = TW.planLens;
  const view = lens.loaded ? lens.programme_view || null : null;
  if (view && !lens.failed && lens.version === TW.dataVersion) return { state: 'fresh', view };
  const kept = view && !lens.failed && lensKey(query) && lensKey(query) === TW.lensKeyShown ? view : null;
  const failed = lens.failed || (lens.loaded && !lens.programme_view);
  if (!lens.loading && failed) return { state: 'failed', view: null };
  return kept ? { state: 'updating', view: kept } : { state: 'checking', view: null };
}
const lensKey = query => (hasLensTokens(query) ? `${[...query.programmes].sort().join(' ')}${query.shared ? ' SHARED' : ''}` : '');

/* The roles of a programme view, indexed once per view. */
const VIEW_INDEX = new WeakMap();
function viewIndex(view) {
  let index = VIEW_INDEX.get(view);
  if (!index) {
    const byProgramme = roles => Object.fromEntries(Object.entries(roles || {}).map(([plan, lists]) => [plan,
      new Map(Object.entries(lists || {}).flatMap(([role, ids]) => (ids || []).map(id => [String(id), role])))]));
    index = { ids: new Set((view.placement_ids || []).map(String)), roles: byProgramme(view.roles), shared: byProgramme(view.shared_roles) };
    VIEW_INDEX.set(view, index);
  }
  return index;
}

/* Each programme of the filter with the role its per-plan file gives the
   meeting ([[P, role]], none when no file shows it), or null when it is
   unknown: no programme or SHARED in the filter, no roles, or a meeting the
   roles never saw. SHARED reads the export's SHARED classification
   (`shared_roles`); alone, it means every programme. */
function lensRoles(p, query, view) {
  if (!hasLensTokens(query) || !view) return null;
  const index = viewIndex(view);
  const id = String(p.id);
  if (!index.ids.has(id)) return null;
  const roles = query.shared ? index.shared : index.roles;
  const programmes = query.programmes.length ? query.programmes : view.programmes || [];
  return programmes.map(plan => [plan, roles[plan]?.get(id)]).filter(([, role]) => role);
}

/* The role words of a card's title: c and t are the seats the section's
   lens row counts (the same numbers the server classified it by). */
const ROLE_WORDS = {
  main: plan => (IS_AR ? `${plan}: شعبة خاصة به` : `${plan}: its own section`),
  mixed: (plan, c, t) => (IS_AR ? `${plan}: شعبة مختلطة (${c} من ${t})` : `${plan}: mixed section (${c} of ${t})`),
  other: (plan, c, t) => (IS_AR ? `${plan}: فيها ${c} من ${t}؛ ومعظمها لبرنامج آخر` : `${plan}: seats ${c} of ${t}; mainly another programme’s`),
  outside: plan => (IS_AR ? `${plan}: خارج خطته؛ يذكر ملفه المقرر بين المقررات المطروحة` : `${plan}: outside its plan; its file lists the course as placed`),
};
function roleWords(p, roles) {
  const row = sectionLensForPlacement(p);
  return roles.map(([plan, role]) => ROLE_WORDS[role]?.(isolatedText(plan),
    Number(row?.actual_plans?.[plan] || 0), Number(row?.actual_total || 0))).filter(Boolean);
}
const LENS_UNKNOWN = IS_AR ? '(جارٍ التحقق)' : '(checking)';

/* The lens on request (Selection's Refresh, a saved mark): one quality read
   with the lens. Selection says it is loading, then shows the answer (the
   read draws the open tab again), and a screen reader hears what landed:
   "updated" only for a lens of the data now. A read overtaken by a plain
   one (an edit made meanwhile, with no programme in the filter) brings no
   lens, so the mix held is from before that edit, as Selection says. */
async function refreshPlanLens() {
  const read = refreshWorkspaceQuality(true, { lens: true });
  redrawSelection();
  await read;
  const lens = TW.planLens;
  // Not of the data now: older than it, unless a read failed for it (or
  // none is held), as Selection says.
  announceInspector(lens.loaded && !lens.failed && lens.version === TW.dataVersion
    ? (IS_AR ? 'حُدِّث توزيع البرامج.' : 'Programme mix updated.')
    : lens.loaded && lens.failedVersion !== TW.dataVersion
      ? (IS_AR ? 'توزيع البرامج من قبل آخر تعديل.' : 'The programme mix is from before your last change.')
      : (IS_AR ? 'توزيع البرامج غير متاح.' : 'The programme mix is not available.'));
}

/* After a quality read that asked for the lens: the left list filters anew
   when a programme is in its search, and the board is drawn again only when
   the codes two courses share changed (a card names its course then, E19). */
function afterLensAnswer(lanesMoved = false) {
  const lanes = lanesMoved && boardGrouping() === 'programme';
  if (TW.loadedBoardId != null && (lanes || duplicatedCodesKey() !== TW.drawnDupKey)) renderGrid();
  else renderLaneBar();
  const tokens = [...workspaceSearchTokens(), ...sectionBudgetSearch().split(/\s+/)];
  if (tokens.some(token => planTokenFromSearch(token))) renderBudgetSidebar();
}

/* ── Programme lanes (owner 2026-12-01; display only) ──
   The board groups its sections by programme: one lane per programme of the
   board, then Shared, instead of by section number. The server decides each
   section's lane (core/services/timetable_board_lanes.py: its "Mainly for"
   mark, else a programme holding 70% of its students on this board, else
   Shared) and sends `board_lanes` with a lens read that asks (`lanes=1`).
   The board is sorted by a snapshot of that answer, taken when a scenario
   opens or is reset (Generate, Optimise, a planner job's reload) and when the
   user presses Re-sort; it never reshuffles while the user edits. This page
   does not read the lens after each edit (a seating per edit is costly):
   only while the search names a programme, when Selection's programme mix
   is refreshed, or on Re-sort. Such a later answer only adds what the
   snapshot lacks (a board or a section), moves a section whose mark changed
   (the user's own choice), and refreshes who sits where; until one comes, a
   section made since the sort is "Not sorted yet" and the mix lines are
   the last read's. (The split page reads the lens after every write.)
   Nothing here writes: Generate, Optimise, seating and the planner never
   read lanes. */
const SHARED_LANE = 'SHARED';
const UNSORTED_LANE = 'UNSORTED';
function readWithShared() {
  try { return localStorage.getItem('tw.withShared') === '1'; } catch (_) { return false; }
}
/* Student groups until the user chooses another view, here or in split view
   (one choice for both pages). `tw.groupBy` is the choice from before there were
   student groups: someone who grouped by section number still does. */
function readGroupBy() {
  try {
    const chosen = localStorage.getItem('tw.boardGrouping');
    if (['groups', 'programme', 'section'].includes(chosen)) return chosen;
    return localStorage.getItem('tw.groupBy') === 'section' ? 'section' : 'groups';
  } catch (_) { return 'groups'; }
}
/* What the open board is drawn by now. Student groups shows the programme
   lanes on a board that has none (studentGroupsInstead says why), and the
   section numbers until its first answer. */
function boardGrouping() {
  if (TW.groupBy !== 'groups' || !TW.placements.length || boardStudentGroups()) return TW.groupBy;
  return TW.studentGroups.held || TW.studentGroups.failed ? 'programme' : 'section';
}
/* A lens read should bring lanes: none held, or a Re-sort asked for (they come
   with the same seating, so the student groups view has them ready for a board
   without groups; grouping by section number needs none). One the server could
   not build is not asked again until the user does (Re-sort, or choosing
   Programme again). */
function lanesWanted() {
  return TW.groupBy !== 'section' && (TW.lanesResort || (!TW.lanes && !TW.lanesFailed));
}
/* Family, then generation (AI, AI2, CS, DS, DS2): the server's own order. */
function programmeOrderKey(code) {
  const match = /^([A-Z]+?)(\d*)$/.exec(String(code));
  return match ? [match[1], Number(match[2] || 1), code] : [String(code), 0, String(code)];
}
function compareProgrammes(a, b) {
  const [x, y] = [programmeOrderKey(a), programmeOrderKey(b)];
  return x[0].localeCompare(y[0]) || x[1] - y[1] || x[2].localeCompare(y[2]);
}
const cloneLanes = value => JSON.parse(JSON.stringify(value));
/* A lens read's lanes (`null`: it could not bring them). Returns whether the
   board must be drawn again. */
function takeLanes(answer, version) {
  if (!answer || typeof answer !== 'object') {
    // The board stays as it is drawn (its lanes, or by section): only the
    // lane bar says so (afterLensAnswer draws it), whether no sort is held
    // or a Re-sort could not replace the one that is.
    if (!TW.lanes) TW.lanesFailed = true;
    else if (TW.lanesResort) TW.lanesResortFailed = true;
    TW.lanesResort = false;
    return false;
  }
  TW.lanesFailed = false;
  TW.lanesResortFailed = false;
  if (!TW.lanes || TW.lanesResort) {
    TW.lanes = { boards: cloneLanes(answer), version, at: new Date(), latest: answer };
    TW.lanesResort = false;
    return true;
  }
  let changed = false;
  TW.lanes.latest = answer;
  Object.entries(answer).forEach(([boardId, board]) => {
    const held = TW.lanes.boards[boardId];
    if (!held) { TW.lanes.boards[boardId] = cloneLanes(board); changed = true; return; }
    held.students = { ...(board.students || {}) };
    (board.programmes || []).forEach(code => {
      if (!held.programmes.includes(code)) { held.programmes.push(code); changed = true; }
    });
    held.programmes.sort(compareProgrammes);
    Object.entries(board.sections || {}).forEach(([tsId, row]) => {
      const old = held.sections[tsId];
      if (!old || (old.mark || '') !== (row.mark || '') || (old.placed || '') !== (row.placed || '') || (old.group ?? null) !== (row.group ?? null)) {
        held.sections[tsId] = { ...row };
        changed = true;
      } else if (JSON.stringify(old.mix) !== JSON.stringify(row.mix)) {
        // Who sits there is always current; the lane stays until Re-sort.
        old.mix = { ...row.mix };
        old.total = row.total;
        changed = true;
      }
    });
  });
  return changed;
}
/* The lanes the open board is drawn by, or null (grouped by section). */
function boardLanes() {
  if (boardGrouping() !== 'programme' || !TW.lanes || TW.loadedBoardId == null) return null;
  return TW.lanes.boards[String(TW.loadedBoardId)] || null;
}
/* A placement's lane row on the open board: the sort's, else the latest
   answer's (a section made since), else none. */
function laneRowOf(p, lanes = boardLanes()) {
  if (!lanes) return null;
  const id = String(p.term_section_id);
  return lanes.sections?.[id] || TW.lanes?.latest?.[String(TW.loadedBoardId)]?.sections?.[id] || null;
}
/* Every programme of the scenario's lanes, in order: a programme has one
   colour on every board. */
function laneProgrammes() {
  const codes = new Set(TW.studentGroups.held?.programmes || []);
  Object.values(TW.lanes?.boards || {}).forEach(board => (board.programmes || []).forEach(code => codes.add(code)));
  return [...codes].sort(compareProgrammes);
}
/* A programme's colour (1–8, in the scenario's order), or the Shared and
   not-yet-sorted lanes' own; any other programme (a visitor) is plain. */
function laneTone(lane) {
  if (lane === SHARED_LANE) return 'shared';
  if (lane === UNSORTED_LANE) return 'unsorted';
  const index = laneProgrammes().indexOf(lane);
  return index < 0 ? 'other' : String((index % 8) + 1);
}
const LANE_WORDS = IS_AR ? {
  shared: 'مشتركة',
  unsorted: 'لم تُفرز بعد',
  groupBy: 'التجميع حسب',
  programme: 'البرنامج',
  section: 'رقم الشعبة',
  all: 'كل المسارات',
  lanes: 'المسارات',
  resort: 'إعادة فرز المسارات',
  sharedNote: 'لا يملك أي برنامج 70% من طلابها',
  unsortedNote: 'أُضيفت بعد آخر فرز',
  mixLegend: 'طلاب الشعبة حسب البرنامج',
  sorting: 'جارٍ الفرز في مسارات البرامج…',
  failed: 'تعذّر فرز المسارات؛ تُعرض حسب رقم الشعبة.',
  saveFailed: 'تعذّر حفظ المسار؛ بقيت الشعبة في مكانها.',
  resortFailed: 'تعذّرت إعادة فرز المسارات؛ يبقى الفرز السابق.',
  sortedAt: time => `فُرزت ${time}`,
  wouldMove: n => pluralAr(n, { one: 'شعبة واحدة ستغيّر مسارها', two: 'شعبتان ستغيّران مسارهما', few: '{n} شعب ستغيّر مساراتها', many: '{n} شعبة ستغيّر مساراتها', other: '{n} شعبة ستغيّر مساراتها' }),
  students: (n, code) => `${pluralAr(n, { one: 'طالب واحد', two: 'طالبان', few: '{n} طلاب', many: '{n} طالباً', other: '{n} طالب' })} من ${code} في هذه اللوحة`,
  sections: n => pluralAr(n, { one: 'شعبة واحدة', two: 'شعبتان', few: '{n} شعب', many: '{n} شعبة', other: '{n} شعبة' }),
  lane: 'المسار',
  moveTo: 'نقل إلى مسار…',
  dialogTitle: what => `ضع ${what} في مسار`,
  automatic: 'تلقائي',
  automaticHint: (lane, why) => `تقرّره القاعدة: ${lane}${why ? ` (${why})` : ''}`,
  now: 'المسار الحالي',
  moved: (what, lane) => `نُقلت ${what} إلى ${lane} · للعرض فقط`,
  backToAuto: (what, lane) => `عادت ${what} إلى مسارها التلقائي: ${lane}`,
  dropHint: lane => `انقل إلى ${lane}`,
  group: n => `G${n}`,
  groupOf: 'المجموعة',
  allGroups: 'كل المجموعات',
  groupLabel: (n, clashes) => (clashes ? `G${n} · ${pluralAr(clashes, { one: 'تعارض واحد', two: 'تعارضان', few: '{n} تعارضات', many: '{n} تعارضاً', other: '{n} تعارض' })}` : `G${n}`),
  clashes: n => pluralAr(n, { one: 'تعارض واحد في الوقت', two: 'تعارضان في الوقت', few: '{n} تعارضات في الوقت', many: '{n} تعارضاً في الوقت', other: '{n} تعارض في الوقت' }),
  moveToGroup: 'نقل إلى مجموعة…',
  groupTitle: what => `ضع ${what} في مجموعة`,
  groupsOf: lane => `مجموعات ${lane}`,
  newGroup: n => `مجموعة جديدة (G${n})`,
  groupAuto: list => (list ? `يقرّرها التوزيع: ${list}` : 'يقرّرها التوزيع'),
  packed: 'يقرّرها التوزيع',
  pinnedGroup: n => `وُضعت في G${n} يدوياً`,
  groupMoved: (what, n) => `وُضعت ${what} في G${n} · للعرض فقط`,
  groupBack: what => `عادت ${what} إلى توزيع مسارها`,
  groupsReset: what => `${what}: عادت المجموعات إلى التوزيع`,
  resetGroups: 'إعادة ضبط المجموعات',
  cantRegister: n => `تعذّر التسجيل: ${n}`,
  healthTitle: (lane, n, list) => `طلاب ${lane} الذين تعذّر تسجيلهم في هذه اللوحة: ${n}. ${list}`,
  healthReasons: { full: 'ممتلئة', clash: 'تعارض', both: 'ممتلئة أو تعارض', other: 'بلا مقعد' },
  moreCourses: n => `+${n} أخرى`,
  withShared: 'مع المشتركة',
  withSharedTitle: lane => `اعرض أيضاً الشعب المشتركة التي يأخذها طلاب ${lane}`,
  sharedShown: n => pluralAr(n, { one: 'مع شعبة مشتركة واحدة', two: 'مع شعبتين مشتركتين', few: 'مع {n} شعب مشتركة', many: 'مع {n} شعبة مشتركة', other: 'مع {n} شعبة مشتركة' }),
  overlayLegend: 'مُتقطّعة: شعبة مشتركة يأخذها طلاب هذا المسار أيضاً',
  groupSaveFailed: 'تعذّر حفظ المجموعة؛ بقيت الشعبة في مجموعتها.',
  reasons: {
    placed: () => 'وُضعت في هذا المسار يدوياً',
    mark: code => `مخصّصة أساساً لبرنامج ${code}`,
    share: (code, pct) => `${pct}% من طلابها في هذه اللوحة من ${code}`,
    outside: code => `معظم طلابها من ${code}، وليس من برامج هذه اللوحة`,
    mixed: () => 'لا يملك أي برنامج 70% من طلابها في هذه اللوحة',
    demand: code => `لم يُقعد فيها أحد بعد؛ ${code} وحده يطلب المقرر`,
    unseated: () => 'لم يُقعد فيها أحد بعد',
  },
} : {
  shared: 'Shared',
  unsorted: 'Not sorted yet',
  groupBy: 'Group by',
  programme: 'Programme',
  section: 'Section number',
  all: 'All lanes',
  lanes: 'Lanes',
  resort: 'Re-sort lanes',
  sharedNote: 'No programme holds 70% of its students',
  unsortedNote: 'Added since the last sort',
  mixLegend: 'Students seated in a section, by programme',
  sorting: 'Sorting into programme lanes…',
  failed: 'Lanes could not be sorted; showing section numbers.',
  saveFailed: 'The lane could not be saved; the section stays where it was.',
  resortFailed: 'The lanes could not be sorted again; the last sort stays.',
  sortedAt: time => `Sorted ${time}`,
  wouldMove: n => `${n} ${n === 1 ? 'section would change lane' : 'sections would change lane'}`,
  students: (n, code) => `${n} ${code} ${n === 1 ? 'student' : 'students'} on this board`,
  sections: n => `${n} ${n === 1 ? 'section' : 'sections'}`,
  lane: 'Lane',
  moveTo: 'Move to lane…',
  dialogTitle: what => `Put ${what} in a lane`,
  automatic: 'Automatic',
  automaticHint: (lane, why) => `The rule decides: ${lane}${why ? ` (${why})` : ''}`,
  now: 'Its lane now',
  moved: (what, lane) => `${what} moved to ${lane} · display only`,
  backToAuto: (what, lane) => `${what} is back in its automatic lane: ${lane}`,
  dropHint: lane => `Move to ${lane}`,
  group: n => `G${n}`,
  groupOf: 'Group',
  allGroups: 'All groups',
  groupLabel: (n, clashes) => (clashes ? `G${n} · ${clashes} ${clashes === 1 ? 'clash' : 'clashes'}` : `G${n}`),
  clashes: n => `${n} ${n === 1 ? 'time clash' : 'time clashes'}`,
  moveToGroup: 'Move to group…',
  groupTitle: what => `Put ${what} in a group`,
  groupsOf: lane => `${lane} groups`,
  newGroup: n => `New group (G${n})`,
  groupAuto: list => (list ? `The packing decides: ${list}` : 'The packing decides'),
  packed: 'The packing decides',
  pinnedGroup: n => `Put in G${n} by hand`,
  groupMoved: (what, n) => `${what} put in G${n} · display only`,
  groupBack: what => `${what} is back in its lane's packing`,
  groupsReset: what => `${what}: groups back to the packing`,
  resetGroups: 'Reset groups',
  cantRegister: n => `Can't register: ${n}`,
  healthTitle: (lane, n, list) => `${lane} students who can't register on this board: ${n}. ${list}`,
  healthReasons: { full: 'full', clash: 'clash', both: 'full or clash', other: 'no seat' },
  moreCourses: n => `+${n} more`,
  withShared: 'With Shared',
  withSharedTitle: lane => `Also show the Shared sections ${lane} students take`,
  sharedShown: n => `with ${n} Shared ${n === 1 ? 'section' : 'sections'}`,
  overlayLegend: "Dashed: a Shared section this lane's students also take",
  groupSaveFailed: 'The group could not be saved; the section stays where it was.',
  reasons: {
    placed: () => 'Put in this lane by hand',
    mark: code => `Marked mainly for ${code}`,
    share: (code, pct) => `${pct}% of its students on this board are ${code}`,
    outside: code => `Mostly ${code} students, a programme not on this board`,
    mixed: () => 'No programme holds 70% of its students on this board',
    demand: code => `Nobody seated yet; only ${code} asks for the course`,
    unseated: () => 'Nobody seated yet',
  },
};
function laneName(lane) {
  if (lane === SHARED_LANE) return LANE_WORDS.shared;
  if (lane === UNSORTED_LANE) return LANE_WORDS.unsorted;
  return lane;
}
/* Why a section sits where it does, in words (Selection). */
function laneReasonWords(row) {
  if (!row) return '';
  const top = Object.entries(row.mix || {})[0];
  const pct = top && row.total ? Math.round((100 * top[1]) / row.total) : 0;
  const say = LANE_WORDS.reasons[row.reason];
  if (!say) return '';
  if (row.reason === 'mark') return say(row.mark);
  if (row.reason === 'share') return say(row.lane, pct);
  if (row.reason === 'outside') return say(top ? top[0] : '');
  if (row.reason === 'demand') return say(row.lane);
  return say();
}
/* The open board's sections whose lane the latest answer would change. */
function lanesWouldMove(lanes = boardLanes()) {
  const latest = TW.lanes?.latest?.[String(TW.loadedBoardId)]?.sections || {};
  return Object.entries(lanes?.sections || {}).filter(([id, row]) => latest[id] && latest[id].lane !== row.lane).length;
}
/* The board's placements by lane: the board's programmes in order, then
   Shared, then sections no sort has seen; empty lanes are left out. */
function laneGroups(placements, lanes) {
  const by = new Map();
  placements.forEach(p => {
    const lane = laneRowOf(p, lanes)?.lane || UNSORTED_LANE;
    if (!by.has(lane)) by.set(lane, []);
    by.get(lane).push(p);
  });
  const extra = [...by.keys()].filter(lane => ![...(lanes.programmes || []), SHARED_LANE, UNSORTED_LANE].includes(lane)).sort(compareProgrammes);
  return [...(lanes.programmes || []), ...extra, SHARED_LANE, UNSORTED_LANE]
    .filter(lane => by.has(lane))
    .map(lane => ({ key: `lane:${lane}`, lane, placements: by.get(lane) }));
}
/* A programme lane (not Shared, not the not-yet-sorted one). */
const isProgrammeLane = lane => Boolean(lane) && lane !== SHARED_LANE && lane !== UNSORTED_LANE;
/* With Shared: the open board's placements of the Shared sections that have
   this lane's students sitting in them (every meeting of each). */
function sharedOverlay(lane, lanes = boardLanes()) {
  if (!lanes || !isProgrammeLane(lane)) return [];
  return TW.placements.filter(p => {
    const row = laneRowOf(p, lanes);
    return row && row.lane === SHARED_LANE && Number(row.mix?.[lane] || 0) > 0;
  });
}
function setWithShared(on) {
  TW.withShared = Boolean(on);
  try { localStorage.setItem('tw.withShared', TW.withShared ? '1' : '0'); } catch (_) { /* this browser keeps nothing */ }
  renderGrid();
}
/* The lanes the board shows now (by programme, or for want of student groups),
   when no read has brought them. */
function readLanesShown() {
  if (boardGrouping() !== 'programme' || TW.lanes || !TW.scenarioId) return;
  TW.lanesFailed = false;
  refreshWorkspaceQuality(true, { lens: true });
}
/* The view chosen; the board drawn again. Choosing one again asks again for
   what could not be read. */
function setGroupBy(value) {
  TW.groupBy = ['groups', 'section'].includes(value) ? value : 'programme';
  try { localStorage.setItem('tw.boardGrouping', TW.groupBy); } catch (_) { /* this browser keeps nothing */ }
  if (TW.groupBy === 'groups') {
    if (TW.studentGroups.failed) TW.studentGroups.version = -1;
    renewStudentGroups();
    readStudentGroups();
  }
  readLanesShown();
  TW.laneFocus = null;
  if (TW.loadedBoardId != null) renderGrid();
  else renderLaneBar();
}
/* Re-sort: the next lens read becomes the board's lanes. */
function resortLanes() {
  if (!TW.scenarioId) return undefined;
  TW.lanesResort = true;
  TW.lanesFailed = false;
  const read = refreshWorkspaceQuality(true, { lens: true });
  renderLaneBar();
  return read;
}
/* The bar above the board: Group by, the lanes (each one shown alone, or
   all), and how fresh the sort is. Written in place (UXControls.redraw keeps
   the keyboard on a chip through a redraw). */
function renderLaneBar() {
  const bar = $('twLaneBar');
  if (!bar) return;
  const shown = TW.loadedBoardId != null && !$('twGrid').classList.contains('d-none');
  bar.hidden = !shown;
  if (!shown) return;
  // Whether the keyboard is in the lanes toolbar now: the redraw below may
  // take away the chip it is on (syncLaneTools).
  const toolsHeldKeyboard = Boolean($('twLaneTools')?.contains(document.activeElement));
  bar.querySelectorAll('input[name="twGroupBy"]').forEach(input => { input.checked = input.value === TW.groupBy; });
  const lanes = boardLanes();
  const student = boardStudentGroups();
  const byGroups = TW.groupBy === 'groups';
  // The groups' chips have a row of their own, so a message moves nothing.
  bar.dataset.view = byGroups && !lanes ? 'groups' : 'lanes';
  const chips = $('twLaneChips');
  setAttr($('twLaneTools'), 'aria-label', student ? GROUP_WORDS.title : LANE_WORDS.lanes);
  let chipsHtml = student ? studentGroupChips(student) : '';
  if (lanes) {
    const groups = laneGroups(TW.placements, lanes);
    const sections = group => new Set(group.placements.map(p => p.term_section_id)).size;
    chipsHtml = safeHtml`<button type="button" class="tw-lane-pick" data-lane-focus="" data-focus-key="lane-focus:" aria-pressed="${TW.laneFocus ? 'false' : 'true'}">${LANE_WORDS.all}</button>${groups.map(group => safeHtml`<button type="button" class="tw-lane-pick" data-lane-focus="${group.lane}" data-focus-key="lane-focus:${group.lane}" aria-pressed="${TW.laneFocus === group.lane ? 'true' : 'false'}" aria-label="${laneName(group.lane)} · ${LANE_WORDS.sections(sections(group))}"><span class="tw-lane-chip" data-lane-tone="${laneTone(group.lane)}"><span class="tw-lane-dot" aria-hidden="true"></span><bdi>${laneName(group.lane)}</bdi></span> <span class="tw-lane-pick-n">${sections(group)}</span></button>`)}`;
  }
  const focus = lanes && TW.laneFocus ? TW.cohorts.get(TW.laneFocus) : null;
  if (focus && (focus.groups.length > 1 || focus.pinned.length)) {
    if (TW.laneGroup > focus.groups.length) TW.laneGroup = null;
    const picks = focus.groups.map((_ids, index) => {
      const number = index + 1;
      const clash = focus.clashes[index].length;
      return safeHtml`<button type="button" class="tw-lane-pick tw-group-pick" data-group-pick="${number}" data-focus-key="group-pick:${number}" aria-pressed="${TW.laneGroup === number ? 'true' : 'false'}" aria-label="${LANE_WORDS.groupLabel(number, clash)}">${LANE_WORDS.group(number)}${clash ? safeHtml` <span class="ux-tone-icon tw-group-clash" data-tone="warning" aria-hidden="true"></span>` : ''}</button>`;
    });
    chipsHtml = safeHtml`${chipsHtml}<span class="tw-group-sep" aria-hidden="true"></span><button type="button" class="tw-lane-pick tw-group-pick" data-group-pick="0" data-focus-key="group-pick:0" aria-pressed="${TW.laneGroup ? 'false' : 'true'}">${LANE_WORDS.allGroups}</button>${picks}${focus.pinned.length && !viewOnlyScenario() ? safeHtml`<button type="button" class="btn btn-sm btn-neutral tw-group-reset" data-focus-key="group-reset">${LANE_WORDS.resetGroups}</button>` : ''}`;
  } else TW.laneGroup = null;
  if (lanes && isProgrammeLane(TW.laneFocus) && sharedOverlay(TW.laneFocus, lanes).length) {
    chipsHtml = safeHtml`${chipsHtml}<span class="tw-group-sep" aria-hidden="true"></span><button type="button" class="tw-lane-pick tw-with-shared" data-with-shared data-focus-key="with-shared" aria-pressed="${TW.withShared ? 'true' : 'false'}" title="${LANE_WORDS.withSharedTitle(TW.laneFocus)}">${LANE_WORDS.withShared}</button>`;
  }
  if (window.UXControls?.redraw) window.UXControls.redraw(chips, String(chipsHtml));
  else chips.innerHTML = chipsHtml;
  chips.hidden = !lanes && !student;
  const sorting = byGroups ? studentGroupsAwaited() : TW.groupBy === 'programme' && Boolean(qualityRead?.lanes);
  // Said only when there is something to say: sorting, could not sort (or
  // sort again), or sections the last lens read would put in another lane
  // (that read is not one per edit: see the lanes block). When the lanes
  // were sorted is on Re-sort itself.
  let status = '';
  let moved = 0;
  if (byGroups) ({ status, moved } = studentGroupsStatus());
  else if (TW.groupBy === 'programme') {
    if (sorting && (!TW.lanes || TW.lanesResort)) status = LANE_WORDS.sorting;
    else if (!lanes && TW.lanesFailed) status = LANE_WORDS.failed;
    else if (!lanes) status = LANE_WORDS.sorting;
    else if (TW.lanesResortFailed) status = LANE_WORDS.resortFailed;
    else {
      moved = lanesWouldMove(lanes);
      status = moved ? LANE_WORDS.wouldMove(moved) : '';
    }
  }
  bar.dataset.stale = moved ? 'true' : 'false';
  setText($('twLaneStatus'), status);
  // Re-sort, or for the student groups Refresh.
  const resort = $('twLaneResort');
  const { held, failed } = TW.studentGroups;
  resort.hidden = !TW.scenarioId || (byGroups ? !TW.placements.length || !(held || failed)
    : TW.groupBy !== 'programme' || (!lanes && !TW.lanesFailed));
  // Not `disabled`: a toolbar's control keeps its place while it cannot
  // act (a disabled button would drop the keyboard to the page).
  if (sorting) resort.setAttribute('aria-disabled', 'true');
  else resort.removeAttribute('aria-disabled');
  const at = byGroups ? held?.at : TW.lanes?.at;
  const [action, doneAt] = byGroups ? [GROUP_WORDS.refresh, GROUP_WORDS.chosenAt] : [LANE_WORDS.resort, LANE_WORDS.sortedAt];
  const label = at
    ? `${action} · ${doneAt(`${String(at.getHours()).padStart(2, '0')}:${String(at.getMinutes()).padStart(2, '0')}`)}`
    : action;
  setAttr(resort, 'title', label);
  setAttr(resort, 'aria-label', label);
  syncLaneTools(toolsHeldKeyboard);
}
/* The lanes toolbar (#twLaneTools): its lane chips and Re-sort are one Tab
   stop; ← → move between them (mirrored in Arabic) and Home and End go to
   the ends, as a toolbar's keys do. The stop is the control the keyboard
   is on, else the one it was on last (kept through a redraw by its key),
   else the lane shown. `keep`: the keyboard was in the toolbar before a
   redraw; if the redraw took its chip away (that lane is gone), it goes to
   the stop, never to the page. */
const LANE_TOOL = '.tw-lane-pick, .tw-group-reset, #twLaneResort';
const laneToolKey = control => (control.id === 'twLaneResort' ? 'resort' : control.dataset.focusKey || '');
function laneToolStops() {
  const tools = $('twLaneTools');
  return tools ? [...tools.querySelectorAll(LANE_TOOL)].filter(control => !control.closest('[hidden]')) : [];
}
function syncLaneTools(keep = false) {
  const stops = laneToolStops();
  const stop = stops.find(control => control === document.activeElement)
    || stops.find(control => laneToolKey(control) === TW.laneToolKey)
    || stops.find(control => control.getAttribute('aria-pressed') === 'true')
    || stops[0];
  stops.forEach(control => { control.tabIndex = control === stop ? 0 : -1; });
  if (keep && stop && !$('twLaneTools').contains(document.activeElement)) stop.focus({ preventScroll: true });
}
/* ── Student groups (owner 2026-12-22; display only) ──
   The board as the department's own weekly sheets (docs/STUDENT-GROUPS.md):
   each group of regular students is one whole week, its lectures, English and
   labs in one table beside the list of its courses, as the programme Excel
   draws it. The server chooses the groups for the whole scenario
   (core/services/timetable_board_groups.py). They are what the students need,
   never who is seated, and nothing here writes.
   `held` is the answer the board is drawn by. It keeps its groups while the
   user moves classes (the weeks and their clashes are always the classes as
   they are now); a newer answer takes its place when another board opens,
   when the user asks (Refresh), or when the sections, limits or students
   changed, which the old groups could not hold. `latest` is the newest answer:
   how many groups would change, and what other boards hold now. */
const GROUP_WORDS = IS_AR ? {
  title: 'مجموعات الطلاب',
  all: 'كل المجموعات',
  intro: 'كل مجموعة أسبوع كامل: شعبة واحدة من كل مقرر يأخذه طلابها المنتظمون في الخطة. الأعداد هي ما يحتاجه الطلاب، لا من وُزِّع في الشعب.',
  term: (program, term) => `${isolatedText(program)} · المستوى ${term}`,
  regular: n => pluralAr(n, { one: 'طالب منتظم واحد', two: 'طالبان منتظمان', few: '{n} طلاب منتظمين', many: '{n} طالباً منتظماً', other: '{n} طالب منتظم' }),
  made: (groups, regular) => `${pluralAr(groups, { one: 'مجموعة واحدة', two: 'مجموعتان', few: '{n} مجموعات', many: '{n} مجموعة', other: '{n} مجموعة' })} · ${regular}`,
  countedOn: (course, limit) => `محسوبة على ${isolatedText(course)}: ${limit} في الشعبة`,
  countedOnElectives: 'محسوبة على مقرراتها الاختيارية معاً',
  countedWith: list => `، مع ${list.join('، ')}`,
  clash: pairs => safeHtml`لقاءان في الوقت نفسه: ${pairs}`,
  clashPair: (a, b, when) => safeHtml`${a} و${b}، ${when}`,
  clashNext: '؛ ',
  sameTime: 'يتعارض مع لقاء آخر في هذه المجموعة',
  clashes: n => pluralAr(n, { one: 'تعارض واحد', two: 'تعارضان', few: '{n} تعارضات', many: '{n} تعارضاً', other: '{n} تعارض' }),
  courses: name => `مقررات ${name}`,
  course: 'المقرر', section: 'الشعبة', students: 'الطلاب', sharedWith: 'مع', comma: '، ',
  notPlaced: 'غير موضوعة',
  other: 'شعب أخرى',
  otherNote: 'ليست في أي من مجموعات هذه اللوحة',
  inNone: 'ليست في أي مجموعة',
  awayLegend: 'مُتقطّعة: لقاء على لوحة أخرى',
  onBoard: board => `على ${board}`,
  board: 'اللوحة',
  openBoard: board => `افتح ${board}`,
  labTimes: 'أوقات المعامل',
  eveningOnly: 'الأوقات المسائية في هذا العمود للمقررات عن بُعد فقط. أفلت اللقاء في عمود آخر.',
  choosing: 'جارٍ اختيار المجموعات…',
  failed: 'تعذّر اختيار مجموعات الطلاب.',
  notAgain: 'تعذّر اختيار المجموعات من جديد؛ تبقى المجموعات السابقة.',
  unknown: 'لا أعداد طلاب محفوظة لهذا الجدول، فلا مجموعات طلاب له.',
  none: 'لا مجموعات لطلاب منتظمين في هذه اللوحة.',
  byLanes: 'تُعرض مسارات البرامج بدلاً منها.',
  wouldChange: n => pluralAr(n, { one: 'مجموعة واحدة ستتغيّر', two: 'مجموعتان ستتغيّران', few: '{n} مجموعات ستتغيّر', many: '{n} مجموعة ستتغيّر', other: '{n} مجموعة ستتغيّر' }),
  refresh: 'تحديث المجموعات',
  chosenAt: time => `اختيرت ${time}`,
} : {
  title: 'Student groups',
  all: 'All groups',
  intro: 'Each group is one full week: one section of every course its regular students take. The numbers are what the students need, not who is seated.',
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
  courses: name => `Courses of ${name}`,
  course: 'Course', section: 'Section', students: 'Students', sharedWith: 'with', comma: ', ',
  notPlaced: 'not placed',
  other: 'Other sections',
  otherNote: 'In none of this board’s groups',
  inNone: 'In no group',
  awayLegend: 'Dashed: a class on another board',
  onBoard: board => `on ${board}`,
  board: 'Board',
  openBoard: board => `Open ${board}`,
  labTimes: 'Lab times',
  eveningOnly: 'The evening times in this column are for online classes only. Drop the class on another column.',
  choosing: 'Choosing the student groups…',
  failed: 'The student groups could not be chosen.',
  notAgain: 'The groups could not be chosen again; the last ones stay.',
  unknown: 'This timetable holds no student numbers, so it has no student groups.',
  none: 'No groups of regular students on this board.',
  byLanes: 'Showing the programme lanes instead.',
  wouldChange: n => `${n} ${n === 1 ? 'group' : 'groups'} would change`,
  refresh: 'Refresh groups',
  chosenAt: time => `Chosen ${time}`,
};
// The read in flight: {scenarioId, promise}.
let studentGroupsRead = null;
function noStudentGroups() {
  return { held: null, latest: null, version: -1, failed: false, renew: false };
}
/* What other boards hold of the open board's courses, by an answer. */
const awayRows = answer => answer?.boards?.[String(TW.loadedBoardId)]?.elsewhere || [];
/* The groups the open board is drawn by, or null (another view, not read yet,
   an empty board, or a board without any). */
function boardStudentGroups() {
  const { held, latest } = TW.studentGroups;
  const levels = TW.groupBy === 'groups' && TW.placements.length ? held?.boards?.[String(TW.loadedBoardId)]?.levels : null;
  return levels?.length ? { levels, elsewhere: awayRows(latest) } : null;
}
/* Nobody is working on the groups drawn (another board opens, or the view was
   just chosen): the newest ones, and the ones a read still brings. */
function renewStudentGroups() {
  const groups = TW.studentGroups;
  groups.held = groups.latest;
  groups.renew = groups.version !== TW.dataVersion;
  TW.groupFocus = null;
}
/* Read the groups, once for each state of the data (one that failed too,
   until the user asks). One read at a time, as choosing them is solver work on
   the server: one that an edit overtook ends first, is taken only when there
   are no groups yet, and the data as they are by then are read next. Never
   drawn under a card being dragged. */
function readStudentGroups({ renew = false } = {}) {
  const scenarioId = TW.scenarioId;
  const version = TW.dataVersion;
  if (!scenarioId || TW.groupBy !== 'groups') return null;
  if (renew) TW.studentGroups.renew = true;
  if (studentGroupsRead?.scenarioId === scenarioId) return studentGroupsRead.promise;
  if (!renew && TW.studentGroups.version === version) return null;
  const read = { scenarioId, promise: null };
  studentGroupsRead = read;
  read.promise = (async () => {
    const data = await twFetch(`/ops/tw/scenarios/${scenarioId}/student-groups/`, { _quiet: true });
    if (TW.dragPlacementId != null) {
      await Promise.race([new Promise(resolve => document.addEventListener('dragend', resolve, { once: true })), _sleep(10000)]);
    }
    if (studentGroupsRead !== read) return undefined;
    studentGroupsRead = null;
    const overtaken = version !== TW.dataVersion;
    if (overtaken && TW.studentGroups.held) return readStudentGroups();
    const redraw = takeStudentGroups(data?.student_groups || null, version);
    // None for this board: its lanes, unless the server could not sort them.
    if (!TW.lanesFailed) readLanesShown();
    if (redraw && TW.loadedBoardId != null && TW.drawnBoardId === TW.loadedBoardId) {
      renderGrid();
      redrawSelection();
    } else renderLaneBar();
    return overtaken ? readStudentGroups() : undefined;
  })();
  renderLaneBar();
  return read.promise;
}
/* The first draw waits for the groups, but not long: a large timetable's take
   some seconds to choose, and the section numbers show until then. */
function firstStudentGroups() {
  const read = TW.studentGroups.latest ? null : readStudentGroups();
  return read && Promise.race([read, _sleep(1500)]);
}
/* Take an answer (null: the groups could not be chosen). Whether the board
   must be drawn again. */
function takeStudentGroups(answer, version) {
  const groups = TW.studentGroups;
  const week = window.TimetableGroupWeek;
  const before = groups.latest;
  const renew = groups.renew || !groups.held;
  Object.assign(groups, { version, failed: !answer, renew: false });
  if (!answer) return !groups.held;
  groups.latest = Object.assign(answer, { at: new Date() });
  if (renew || week.shape(answer) !== week.shape(groups.held)) {
    groups.held = answer;
    return true;
  }
  return JSON.stringify(awayRows(before)) !== JSON.stringify(awayRows(answer));
}
/* The groups to draw are being read (never a check after an edit). */
const studentGroupsAwaited = () => Boolean(studentGroupsRead) && (TW.studentGroups.renew || !TW.studentGroups.held);
/* What the bar says: the groups are being chosen, they could not be chosen
   again, or how many (`moved`) the edits since would change. */
function studentGroupsStatus() {
  const { held, latest, failed } = TW.studentGroups;
  const say = (status, moved = 0) => ({ status, moved });
  if (!TW.placements.length) return say('');
  if (studentGroupsAwaited() || (!held && !failed)) return say(GROUP_WORDS.choosing);
  if (!boardStudentGroups()) return say('');
  if (failed) return say(GROUP_WORDS.notAgain);
  const board = String(TW.loadedBoardId);
  const moved = window.TimetableGroupWeek.changes(held.boards[board], latest.boards[board]);
  return say(moved ? GROUP_WORDS.wouldChange(moved) : '', moved);
}
/* Why the board has no groups to show, '' when it has (or before the first
   answer): the board's own first line, above what it shows instead. */
function studentGroupsInstead() {
  const { held, failed } = TW.studentGroups;
  if (TW.groupBy !== 'groups' || !TW.placements.length || boardStudentGroups()) return '';
  const why = held ? (held.known ? GROUP_WORDS.none : GROUP_WORDS.unknown) : failed ? GROUP_WORDS.failed : '';
  return why && boardLanes() ? `${why} ${GROUP_WORDS.byLanes}` : why;
}
/* The student groups view's first line: what a group is, or why there is
   none (told to assistive technology once, not at every redraw). */
let groupsLineSaid = '';
function studentGroupsLine(gridEl, instead) {
  const line = document.createElement('p');
  line.className = 'tw-groups-intro';
  line.textContent = instead || GROUP_WORDS.intro;
  gridEl.append(line);
  const said = instead && `${TW.loadedBoardId}|${instead}`;
  if (said && said !== groupsLineSaid) announceBoard(instead);
  groupsLineSaid = said;
}
/* The board's weeks, by key (TimetableGroupWeek.weeks): the groups', then the
   other sections'. */
function studentGroupWeeks({ levels, elsewhere }) {
  return new Map(window.TimetableGroupWeek.weeks(levels, TW.placements, elsewhere)
    .map(week => [week.key, week.group ? week : { ...week, name: GROUP_WORDS.other }]));
}
/* The bar's chips: every group, each one alone, the other sections. */
function studentGroupChips(student) {
  const chip = (key, label, inner) => safeHtml`<button type="button" class="tw-lane-pick" data-week-focus="${key}" data-focus-key="week-focus:${key}" aria-pressed="${(TW.groupFocus || '') === key ? 'true' : 'false'}" aria-label="${label}">${inner}</button>`;
  const picks = [...studentGroupWeeks(student)].map(([key, { name, level, group, meetings, clashes }]) => {
    if (!group) {
      const sections = new Set(meetings.map(p => p.term_section_id)).size;
      return chip(key, `${name} · ${LANE_WORDS.sections(sections)}`, safeHtml`${name} <span class="tw-lane-pick-n">${sections}</span>`);
    }
    const label = [isolatedText(name), GROUP_WORDS.regular(group.students), clashes.length ? GROUP_WORDS.clashes(clashes.length) : ''].filter(Boolean).join(' · ');
    return chip(key, label, safeHtml`<span class="tw-lane-chip" data-lane-tone="${laneTone(level.program)}"><span class="tw-lane-dot" aria-hidden="true"></span><bdi>${name}</bdi></span>${clashes.length ? safeHtml` <span class="ux-tone-icon tw-week-pick-clash" data-tone="warning" aria-hidden="true"></span>` : ''}`);
  });
  return safeHtml`${chip('', GROUP_WORDS.all, GROUP_WORDS.all)}${picks}`;
}
/* A level's heading: how many groups its regular students make, and why. */
function studentLevelNode(level) {
  const counted = (level.limit_course ? GROUP_WORDS.countedOn(level.limit_course, level.limit) : GROUP_WORDS.countedOnElectives)
    + (level.counted_with.length ? GROUP_WORDS.countedWith(level.counted_with.map(pair => GROUP_WORDS.term(...pair))) : '');
  const head = document.createElement('h3');
  head.className = 'tw-group-head tw-level-head';
  head.innerHTML = safeHtml`<span class="tw-group-name">${GROUP_WORDS.term(level.program, level.term)}</span><span class="tw-group-meta">${GROUP_WORDS.made(level.groups.length, GROUP_WORDS.regular(level.regular))}</span><span class="tw-lane-note">${counted}</span>`;
  return head;
}
/* A group's courses beside its week: the section it takes of each, how many of
   its students need it, and the groups that share the section. */
function studentCoursesNode(key, { name, group, meetings }, sharers) {
  const rows = group.courses.map(course => {
    const own = meetings.filter(p => p.term_section_id === course.section_id);
    const board = own.length && own.every(p => TW.away.has(p.id)) ? GROUP_WORDS.onBoard(boardLabel(own[0].board_id)) : '';
    const shared = own.length ? (sharers.get(course.section_id) || []).filter(other => other.key !== key).map(other => other.name) : [];
    const title = compactCourseName(course.name);
    const line = words => safeHtml` <span class="tw-week-line">${words}</span>`;
    return safeHtml`<tr data-missing="${own.length ? 'false' : 'true'}"><th scope="row" title="${title}"><span class="tw-week-code"><span class="tw-week-hue" style="--tw-card-hue:${courseColor(course.key)}" aria-hidden="true"></span><bdi>${course.code}</bdi></span>${hasDuplicateCourseCode(course.code) ? line(safeHtml`<bdi>${title}</bdi>`) : ''}</th><td>${own.length ? safeHtml`<bdi>${own[0].section}</bdi>` : GROUP_WORDS.notPlaced}${board ? line(board) : ''}${shared.length ? line(safeHtml`${GROUP_WORDS.sharedWith} ${shared.map((other, i) => safeHtml`${i ? GROUP_WORDS.comma : ''}<bdi class="tw-week-name">${other}</bdi>`)}`) : ''}</td><td class="tnum">${course.students}</td></tr>`;
  });
  const box = document.createElement('div');
  box.className = 'tw-week-courses';
  box.innerHTML = safeHtml`<table><caption class="visually-hidden">${GROUP_WORDS.courses(isolatedText(name))}</caption><thead><tr><th scope="col">${GROUP_WORDS.course}</th><th scope="col">${GROUP_WORDS.section}</th><th scope="col">${GROUP_WORDS.students}</th></tr></thead><tbody>${rows}</tbody></table>`;
  return box;
}
const boardLabel = id => TW.boards.find(board => String(board.id) === String(id))?.label || '';
/* One week of the board, a group's or the other sections': its heading, its
   clashes in words, then the table with the group's courses beside it. */
function drawStudentWeek(gridEl, slots, key, week, sharers) {
  const { name, level, group, meetings, clashes } = week;
  // Under its level's heading; the other sections are no level's.
  const head = document.createElement(group ? 'h4' : 'h3');
  head.className = `tw-group-head tw-week-head${group ? '' : ' tw-level-head'}`;
  head.dataset.group = `week:${key}`;
  head.dataset.what = group ? GROUP_WORDS.regular(group.students) : GROUP_WORDS.otherNote;
  const title = group ? safeHtml`<span class="tw-lane-chip" data-lane-tone="${laneTone(level.program)}"><span class="tw-lane-dot" aria-hidden="true"></span><bdi>${name}</bdi></span>`
    : safeHtml`<span class="tw-group-name">${name}</span>`;
  head.innerHTML = safeHtml`${title}<span class="tw-group-meta">${head.dataset.what}</span>${toneCountsHtml()}`;
  gridEl.append(head);
  if (clashes.length) {
    const what = p => safeHtml`<bdi>${p.course_code} ${p.section}</bdi>`;
    const pairs = clashes.map(({ a, b, day, start, end }, i) => {
      const when = safeHtml`${dayText(day, { long: true })} <bdi dir="ltr">${start}–${end}</bdi>`;
      return safeHtml`${i ? GROUP_WORDS.clashNext : ''}${GROUP_WORDS.clashPair(what(a.p), what(b.p), when)}`;
    });
    const note = document.createElement('p');
    note.className = 'tw-week-clash';
    note.innerHTML = safeHtml`<span class="ux-tone-icon" data-tone="warning" aria-hidden="true"></span><span>${GROUP_WORDS.clash(pairs)}</span>`;
    gridEl.append(note);
  }
  const body = document.createElement('div');
  body.className = 'tw-week';
  const table = document.createElement('div');
  table.className = 'tw-grid-inner';
  _renderSingleGrid(table, slots, meetings, 'tw-grid-table tw-week-grid', `week:${key}`, 'week', {
    label: `${name} · ${TABLE_WORDS.week}`, clashing: new Set(clashes.flatMap(({ a, b }) => [a.p.id, b.p.id])),
  });
  body.append(table);
  if (group) body.append(studentCoursesNode(key, week, sharers));
  gridEl.append(body);
}
/* The board as student groups. Its weeks have the lecture columns, so block
   mode adds the lab times in a table of their own. */
function drawStudentGroups(gridEl, slots, labSlots, student) {
  const weeks = studentGroupWeeks(student);
  const here = new Set(TW.placements);
  TW.away = new Map([...weeks.values()].flatMap(week => week.meetings).filter(p => !here.has(p)).map(p => [p.id, p]));
  if (!weeks.has(TW.groupFocus)) TW.groupFocus = null;
  const sharers = window.TimetableGroupWeek.sharers(TW.studentGroups.held);
  studentGroupsLine(gridEl, '');
  let level = null;
  weeks.forEach((week, key) => {
    if (TW.groupFocus && key !== TW.groupFocus) return;
    if (week.level && week.level !== level) gridEl.append(studentLevelNode(week.level));
    level = week.level;
    drawStudentWeek(gridEl, slots, key, week, sharers);
  });
  if (TW.blockMode && labSlots.length) {
    gridEl.append(gridSubheading(GROUP_WORDS.labTimes, 'lab'));
    _renderSingleGrid(gridEl, labSlots, [], 'tw-grid-table tw-lab-grid', null, 'lab');
  }
}
/* Selection's line: the groups that use the section, on any board. */
function studentGroupsFieldHtml(p) {
  const names = (window.TimetableGroupWeek.sharers(TW.studentGroups.held).get(p.term_section_id) || []).map(group => group.name);
  return safeHtml`<dl class="tw-sel-fields tw-sel-lane"><div class="tw-sel-field tw-sel-field-stack"><dt>${GROUP_WORDS.title}</dt><dd>${names.length ? names.map((name, i) => safeHtml`${i ? ' · ' : ''}<bdi class="tw-sel-groups">${name}</bdi>`) : GROUP_WORDS.inNone}</dd></div></dl>`;
}
/* Selection for a class on another board: what it is, and the way there. */
function awaySelectionHtml(p) {
  const board = boardLabel(p.board_id);
  const field = (label, value) => safeHtml`<div class="tw-sel-field"><dt>${label}</dt><dd>${value}</dd></div>`;
  return safeHtml`<div class="tw-sel-head"><div class="tw-sel-title"><bdi>${p.course_code}</bdi> <bdi>${p.section}</bdi></div>${p.course_name ? safeHtml`<div class="tw-sel-sub">${compactCourseName(p.course_name)}</div>` : ''}</div>
    <dl class="tw-sel-fields">${field(IS_AR ? 'اليوم' : 'Day', dayText(p.day))}${field(IS_AR ? 'الوقت' : 'Time', safeHtml`<bdi>${p.start_time}–${p.end_time}</bdi>`)}${field(IS_AR ? 'القاعة' : 'Room', safeHtml`<bdi>${placementRoomText(p) || (IS_AR ? 'لم تُحدَّد' : 'Not set')}</bdi>`)}${field(GROUP_WORDS.board, board)}</dl>
    ${studentGroupsFieldHtml(p)}
    <p class="tw-sel-help">${REFUSAL.away}</p>
    <div class="tw-sel-actions"><button type="button" class="btn btn-sm btn-neutral" data-focus-key="open-board" data-tw-open-board>${GROUP_WORDS.openBoard(board)}</button></div>`;
}
/* Its board, with the class selected there. */
async function openAwayBoard(p) {
  const scenarioId = TW.scenarioId;
  await selectBoard(p.board_id);
  if (TW.scenarioId !== scenarioId || String(TW.loadedBoardId) !== String(p.board_id)) return;
  const card = highlightWorkspacePlacements([p.id]);
  card?.click();
  card?.focus({ preventScroll: true });
}
/* ── Lanes by hand (PR 2; display only) ──
   A section goes in a lane of this board by L on its card, Selection's
   "Move to lane…" (both open #twLaneDialog) or a drop on a lane heading.
   The server keeps it (BoardSectionArrangement) and nothing else changes:
   the data version stays, so no quality or lens read follows; the held
   lanes take the move at once, and Undo and Redo know it. */
/* ── Groups inside lanes (PR 3; display only) ──
   A lane's sections fall into groups, each one cohort's week: the programme
   Excel's own packing (TimetableLaneGroups, timetable-lane-groups.js), drawn
   in the page so a move by hand regroups at once. A lane shown alone offers
   its groups on the lane bar (one shown alone, its clashes marked, Reset);
   G on a card or Selection's "Move to group…" pins a section to a group, as
   does a drop on a group's chip. The server keeps the pins
   (BoardSectionArrangement.group_no) and nothing else changes. */
const GROUP_MOVE = { placementId: null, current: '' };
/* The most groups a lane may be split into by hand (the server's MAX_GROUP). */
const MAX_GROUP = 30;
/* A lane's groups: its sections' groups (1 = G1), each group's clashes,
   which groups a section is in, and the sections pinned by hand. `unpin`
   packs it as if that section had no pin (where Automatic would put it);
   `pinAs` ([id, group]) as if that section were pinned to that group. */
function packLane(placements, { unpin = null, pinAs = null } = {}) {
  const courses = new Map();
  placements.forEach(p => {
    const key = p.course_key || p.course_code;
    if (!courses.has(key)) courses.set(key, { course: key, code: String(p.course_code || ''), sections: new Map() });
    const sections = courses.get(key).sections;
    if (!sections.has(p.term_section_id)) {
      const pin = p.term_section_id === unpin ? null
        : pinAs && p.term_section_id === pinAs[0] ? pinAs[1]
        : laneRowOf(p)?.group || null;
      sections.set(p.term_section_id, { id: p.term_section_id, label: String(p.section || ''), meetings: [], pin });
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
/* The open board's lane of a placement, with its placements (or null). */
function laneOfPlacement(p) {
  const lanes = boardLanes();
  const lane = lanes ? laneRowOf(p, lanes)?.lane : null;
  return lane ? laneGroups(TW.placements, lanes).find(group => group.lane === lane) || null : null;
}
function openGroupDialog(p, { origin = '' } = {}) {
  const refusal = cardActionRefusal('group', p);
  if (refusal) {
    notify.warning(refusal.text);
    return false;
  }
  const dialog = $('twGroupDialog');
  const lane = laneOfPlacement(p);
  if (!dialog || !lane || !window.UXControls?.dialog || anyDialogOpen()) return false;
  const cohorts = packLane(lane.placements);
  const pin = laneRowOf(p)?.group || null;
  const auto = packLane(lane.placements, { unpin: p.term_section_id }).of.get(p.term_section_id) || [];
  Object.assign(GROUP_MOVE, { placementId: p.id, current: pin ? String(pin) : '' });
  setText($('twGroupTitle'), LANE_WORDS.groupTitle(`\u2066${p.course_code} ${p.section}\u2069`));
  const option = (value, name, hint) => safeHtml`<label class="ux-choice"><input type="radio" name="twGroupChoice" value="${value}" data-focus-key="group-choice:${value}"${value === GROUP_MOVE.current ? ' checked' : ''}><span class="ux-choice-title">${name}</span>${hint ? safeHtml`<span class="ux-choice-desc">${hint}</span>` : ''}</label>`;
  const count = cohorts.groups.length;
  const rows = cohorts.groups.map((_ids, index) => {
    const number = index + 1;
    const clash = cohorts.clashes[index].length;
    return option(String(number), LANE_WORDS.group(number), number === pin ? LANE_WORDS.now : clash ? LANE_WORDS.clashes(clash) : '');
  });
  // "New group" only where the packing keeps it: a pin reaches one group past
  // the others, so a section whose own pin made the last group would be packed
  // back into the groups (saved as G4, shown in G1).
  const fresh = count + 1;
  const kept = (packLane(lane.placements, { pinAs: [p.term_section_id, fresh] }).of.get(p.term_section_id) || []).includes(fresh);
  if (fresh <= MAX_GROUP && kept) rows.push(option(String(fresh), LANE_WORDS.newGroup(fresh), ''));
  rows.push(option('', LANE_WORDS.automatic, LANE_WORDS.groupAuto(auto.map(LANE_WORDS.group).join(' · '))));
  $('twGroupBody').innerHTML = String(safeHtml`<fieldset class="ux-choice-list" data-ux-submit><legend class="ux-field-label">${LANE_WORDS.groupsOf(laneName(lane.lane))}</legend>${rows}</fieldset>`);
  const alert = $('twGroupAlert');
  alert.textContent = '';
  alert.hidden = true;
  syncGroupCommit();
  return window.UXControls.dialog.open(dialog, {
    initialFocus: () => dialog.querySelector('input[name="twGroupChoice"]:checked') || $('twGroupBody'),
    returnFocus: () => resolveOrigin(origin),
  });
}
function syncGroupCommit() {
  const commit = $('twGroupCommit');
  if (!commit) return;
  const choice = document.querySelector('#twGroupBody input[name="twGroupChoice"]:checked');
  const hold = !choice || choice.value === GROUP_MOVE.current;
  commit.toggleAttribute('data-tw-hold', hold);
  commit.disabled = hold || !workspaceCanEdit();
}
/* The held lanes take saved groups: [[term section id, group or null]]. */
function applyGroupLocally(boardId, pairs) {
  [TW.lanes?.boards?.[String(boardId)], TW.lanes?.latest?.[String(boardId)]].forEach(board => {
    if (!board) return;
    pairs.forEach(([tsId, group]) => {
      const id = String(tsId);
      const row = board.sections[id] || { lane: UNSORTED_LANE, reason: 'unseated', mark: '', placed: '', mix: {}, total: 0 };
      board.sections[id] = { ...row, group: group || null };
    });
  });
}
/* Saved groups, shown and said (a save of its own, Reset, Undo or Redo). */
function afterGroupSaved(boardId, pairs, what, { reset = false } = {}) {
  applyGroupLocally(boardId, pairs);
  renderGrid();
  redrawSelection();
  const one = pairs.length === 1 ? pairs[0][1] : undefined;
  const text = reset || pairs.length > 1 ? LANE_WORDS.groupsReset(what) : one ? LANE_WORDS.groupMoved(what, one) : LANE_WORDS.groupBack(what);
  announceBoard(text);
  notify.success(text);
}
/* Pin sections of the open board to groups: [[term section id, group or
   null (the lane's packing)]], in one write. */
async function setSectionGroups(assignments, what, { reset = false } = {}) {
  const boardId = TW.loadedBoardId;
  const token = beginWorkspaceOperation('group');
  if (!token) return false;
  try {
    const data = await twFetch('/ops/tw/section-group/', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ board_id: boardId, assignments: assignments.map(([term_section_id, group]) => ({ term_section_id, group })) }),
      _workspaceToken: token, _changed: () => false,
    });
    if (!data || data.ok === false || TW.scenarioId !== token.scenarioId) return false;
    const changes = (data.changes || []).filter(change => change.changed);
    if (changes.length) {
      TW.undoStack.push({ type: 'group', board_id: boardId, what, reset, changes: changes.map(({ term_section_id, before, after }) => ({ term_section_id, before, after })) });
      TW.redoStack = [];
    }
    afterGroupSaved(boardId, (data.changes || []).map(change => [change.term_section_id, change.after]), what, { reset });
    return true;
  } finally {
    finishWorkspaceOperation(token);
  }
}
/* Reset: the shown lane's pinned sections back to its packing. */
function resetLaneGroups() {
  const lane = boardLanes() && TW.laneFocus ? laneGroups(TW.placements, boardLanes()).find(group => group.lane === TW.laneFocus) : null;
  const pinned = lane ? packLane(lane.placements).pinned : [];
  if (pinned.length) setSectionGroups(pinned.map(id => [id, null]), laneName(lane.lane), { reset: true });
}
/* The group chip a dragged card is over: marked, and named for where it goes. */
function markGroupDrop(chip) {
  document.querySelectorAll('#twLaneBar .is-group-drop').forEach(other => { if (other !== chip) other.classList.remove('is-group-drop'); });
  if (chip) chip.classList.add('is-group-drop');
}

const LANE_MOVE = { placementId: null, current: '' };
/* A section's lanes now: the held sort's row, its hand lane ('' when the
   rule decides) and where the rule puts it. */
function laneState(p) {
  const row = laneRowOf(p);
  const placed = row?.placed || '';
  const auto = row?.auto || (row && !placed ? { lane: row.lane, reason: row.reason } : null);
  return { row, placed, auto };
}
function openLaneDialog(p, { origin = '' } = {}) {
  const refusal = cardActionRefusal('lane', p);
  if (refusal) {
    notify.warning(refusal.text);
    return false;
  }
  const dialog = $('twLaneDialog');
  if (!dialog || !window.UXControls?.dialog || anyDialogOpen()) return false;
  const lanes = boardLanes();
  const { row, placed, auto } = laneState(p);
  Object.assign(LANE_MOVE, { placementId: p.id, current: placed });
  setText($('twLaneTitle'), LANE_WORDS.dialogTitle(`\u2066${p.course_code} ${p.section}\u2069`));
  const why = auto ? laneReasonWords({ ...row, lane: auto.lane, reason: auto.reason }) : '';
  const option = (value, name, tone, hint) => safeHtml`<label class="ux-choice"><input type="radio" name="twLaneChoice" value="${value}" data-focus-key="lane-choice:${value}"${value === placed ? ' checked' : ''}><span class="ux-choice-title">${tone ? safeHtml`<span class="tw-lane-chip" data-lane-tone="${tone}"><span class="tw-lane-dot" aria-hidden="true"></span><bdi>${name}</bdi></span>` : name}</span>${hint ? safeHtml`<span class="ux-choice-desc">${hint}</span>` : ''}</label>`;
  const codes = [...(lanes?.programmes || []), SHARED_LANE];
  if (placed && !codes.includes(placed)) codes.splice(codes.length - 1, 0, placed);
  const rows = codes.map(code => option(code, laneName(code), laneTone(code), code === placed ? LANE_WORDS.now : ''));
  rows.push(option('', LANE_WORDS.automatic, '', auto ? LANE_WORDS.automaticHint(laneName(auto.lane), why) : ''));
  $('twLaneBody').innerHTML = String(safeHtml`<fieldset class="ux-choice-list" data-ux-submit><legend class="ux-field-label">${LANE_WORDS.lanes}</legend>${rows}</fieldset>`);
  const alert = $('twLaneAlert');
  alert.textContent = '';
  alert.hidden = true;
  syncLaneCommit();
  return window.UXControls.dialog.open(dialog, {
    initialFocus: () => dialog.querySelector('input[name="twLaneChoice"]:checked') || $('twLaneBody'),
    returnFocus: () => resolveOrigin(origin),
  });
}
/* Move is on once another lane is chosen (data-tw-hold keeps it off till then). */
function syncLaneCommit() {
  const commit = $('twLaneCommit');
  if (!commit) return;
  const choice = document.querySelector('#twLaneBody input[name="twLaneChoice"]:checked');
  const hold = !choice || choice.value === LANE_MOVE.current;
  commit.toggleAttribute('data-tw-hold', hold);
  commit.disabled = hold || !workspaceCanEdit();
}
/* The held lanes take a saved lane (and the latest answer, so "would
   change lane" stays true to it): a hand lane, or '' for the rule's. */
function applyLaneLocally(boardId, tsId, lane) {
  const id = String(tsId);
  [TW.lanes?.boards?.[String(boardId)], TW.lanes?.latest?.[String(boardId)]].forEach(board => {
    if (!board) return;
    const row = board.sections[id] || { lane: UNSORTED_LANE, reason: 'unseated', mark: '', placed: '', mix: {}, total: 0 };
    const auto = row.auto || (row.placed ? null : { lane: row.lane, reason: row.reason });
    if (lane) {
      board.sections[id] = { ...row, lane, reason: 'placed', placed: lane, auto, group: null };
      if (lane !== SHARED_LANE && !board.programmes.includes(lane)) {
        board.programmes.push(lane);
        board.programmes.sort(compareProgrammes);
      }
    } else if (auto) {
      const { auto: _rule, ...rest } = row;
      board.sections[id] = { ...rest, lane: auto.lane, reason: auto.reason, placed: '', group: null };
    }
  });
}
/* A saved lane, shown and said (a save of its own, Undo or Redo). */
function afterLaneSaved(boardId, tsId, lane, what, { group = null } = {}) {
  applyLaneLocally(boardId, tsId, lane);
  if (group) applyGroupLocally(boardId, [[tsId, group]]);
  renderGrid();
  redrawSelection();
  const row = TW.lanes?.boards?.[String(boardId)]?.sections?.[String(tsId)];
  const text = lane ? LANE_WORDS.moved(what, laneName(lane)) : LANE_WORDS.backToAuto(what, laneName(row?.lane || UNSORTED_LANE));
  announceBoard(text);
  notify.success(text);
}
/* Save a section's lane on the open board ('' = the rule's). True when saved. */
async function setSectionLane(p, lane) {
  const boardId = TW.loadedBoardId;
  const token = beginWorkspaceOperation('lane');
  if (!token) return false;
  try {
    const data = await twFetch('/ops/tw/section-lane/', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ board_id: boardId, term_section_id: p.term_section_id, lane }),
      _workspaceToken: token, _changed: () => false,
    });
    if (!data || data.ok === false || TW.scenarioId !== token.scenarioId) return false;
    const what = `\u2066${p.course_code} ${p.section}\u2069`;
    if (data.changed) {
      TW.undoStack.push({ type: 'lane', board_id: boardId, term_section_id: p.term_section_id, what, old_lane: data.before, new_lane: data.lane, old_group: data.group_before ?? null });
      TW.redoStack = [];
    }
    afterLaneSaved(boardId, p.term_section_id, data.lane, what);
    return true;
  } finally {
    finishWorkspaceOperation(token);
  }
}
/* The lane heading a dragged card is over: marked, and named for where it goes. */
function markLaneDrop(head) {
  document.querySelectorAll('#twGrid .tw-lane-head.is-lane-drop').forEach(other => {
    if (other === head) return;
    other.classList.remove('is-lane-drop');
    delete other.dataset.dropHint;
  });
  if (!head) return;
  head.classList.add('is-lane-drop');
  head.dataset.dropHint = LANE_WORDS.dropHint(laneName(head.dataset.laneDrop));
}

/* Who sits in a section, by programme: a line under the card's room, drawn
   with the DOM (a programme code is data). */
function laneMixNode(row) {
  const line = document.createElement('div');
  line.className = 'tw-card-mix';
  Object.entries(row.mix || {}).forEach(([code, n]) => {
    const item = document.createElement('span');
    item.className = 'tw-mix';
    item.dataset.laneTone = laneTone(code);
    const dot = document.createElement('span');
    dot.className = 'tw-mix-dot';
    dot.setAttribute('aria-hidden', 'true');
    const name = document.createElement('bdi');
    name.textContent = code;
    item.append(dot, name, ` ${n}`);
    line.append(item);
  });
  return line;
}
/* A lane's heading: its programme, its sections (the filter adds its
   matches in place, as for a section group), its students on this board or
   why it is Shared, and its tone counts (written by applyGridView). */
/* A heading's counts of the cards under it that block publishing or warn,
   written in place by applyGridView. */
const toneCountsHtml = () => safeHtml`<span class="tw-lane-tones">${['critical', 'warning'].map(tone => safeHtml`<span class="tw-lane-tone" data-tone="${tone}" hidden><span class="ux-tone-icon" data-tone="${tone}" aria-hidden="true"></span><span class="tw-lane-n">0</span><span class="visually-hidden"> ${TONE_LEAD[tone]}</span></span>`)}</span>`;
function laneHeadNode(group, index, lanes, overlaySections = 0) {
  const head = document.createElement('h3');
  head.className = 'tw-group-head tw-lane-head';
  head.id = `twGroup-${index}`;
  head.dataset.group = group.key;
  head.dataset.lane = group.lane;
  if (group.lane !== UNSORTED_LANE) head.dataset.laneDrop = group.lane;
  const own = LANE_WORDS.sections(new Set(group.placements.map(p => p.term_section_id)).size);
  // The Shared sections drawn here for reference are said apart from the lane's own.
  const what = overlaySections ? `${own} · ${LANE_WORDS.sharedShown(overlaySections)}` : own;
  head.dataset.what = what;
  const students = Number(lanes.students?.[group.lane] || 0);
  const note = group.lane === SHARED_LANE ? LANE_WORDS.sharedNote
    : group.lane === UNSORTED_LANE ? LANE_WORDS.unsortedNote
      : students ? LANE_WORDS.students(students, group.lane) : '';
  head.innerHTML = safeHtml`<span class="tw-lane-chip" data-lane-tone="${laneTone(group.lane)}"><span class="tw-lane-dot" aria-hidden="true"></span><bdi>${laneName(group.lane)}</bdi></span><span class="tw-group-meta">${what}</span>${note ? safeHtml`<span class="tw-lane-note">${note}</span>` : ''}${toneCountsHtml()}`;
  const health = laneHealthNode(group.lane);
  if (health) head.insertBefore(health, head.querySelector('.tw-lane-tones'));
  return head;
}
/* Lane health: the students of a programme lane the seating could not
   register in a course of this board, and in which courses (display only).
   A warning, so it follows the LATEST answer while the cards keep the calm
   sort. */
function laneHealth(lane) {
  if (lane === SHARED_LANE || lane === UNSORTED_LANE || TW.loadedBoardId == null) return null;
  const board = String(TW.loadedBoardId);
  const health = TW.lanes?.latest?.[board]?.health || TW.lanes?.boards?.[board]?.health;
  const entry = health?.[lane];
  return entry && Number(entry.students) > 0 && (entry.courses || []).length ? entry : null;
}
function laneHealthReasons(course) {
  return Object.keys(course.reasons || {}).map(bucket => LANE_WORDS.healthReasons[bucket] || LANE_WORDS.healthReasons.other).join(IS_AR ? '، ' : ', ');
}
/* One course as plain text: CODE: reasons (students). */
function laneHealthCourseText(course) {
  return `⁦${course.code}⁩: ${laneHealthReasons(course)} (${course.students})`;
}
function laneHealthNode(lane) {
  const entry = laneHealth(lane);
  if (!entry) return null;
  const courses = entry.courses;
  const shown = courses.slice(0, 3);
  const rest = courses.slice(3);
  const node = document.createElement('span');
  node.className = 'tw-lane-health';
  node.dataset.tone = 'warning';
  node.title = LANE_WORDS.healthTitle(laneName(lane), entry.students, courses.map(laneHealthCourseText).join(' · '));
  const icon = document.createElement('span');
  icon.className = 'ux-tone-icon';
  icon.dataset.tone = 'warning';
  icon.setAttribute('aria-hidden', 'true');
  const say = document.createElement('span');
  say.className = 'tw-lane-health-say';
  say.textContent = LANE_WORDS.cantRegister(entry.students);
  const list = document.createElement('span');
  list.className = 'tw-lane-health-list';
  shown.forEach((course, i) => {
    if (i) list.append(' · ');
    const code = document.createElement('bdi');
    code.textContent = course.code;
    list.append(code, `: ${laneHealthReasons(course)} (${course.students})`);
  });
  if (rest.length) {
    const more = document.createElement('span');
    more.className = 'tw-lane-health-more';
    more.setAttribute('aria-hidden', 'true');
    more.textContent = ` · ${LANE_WORDS.moreCourses(rest.length)}`;
    const hidden = document.createElement('span');
    hidden.className = 'visually-hidden';
    hidden.textContent = ` · ${rest.map(laneHealthCourseText).join(' · ')}`;
    list.append(more, hidden);
  }
  node.append(icon, say, list);
  return node;
}
/* After a lanes answer: each lane heading shows the latest health, in place
   (the board is not drawn again). */
function syncLaneHealth() {
  document.querySelectorAll('#twGrid .tw-lane-head[data-lane]').forEach(head => {
    const next = laneHealthNode(head.dataset.lane);
    const old = head.querySelector('.tw-lane-health');
    if (old && next) old.replaceWith(next);
    else if (old) old.remove();
    else if (next) head.insertBefore(next, head.querySelector('.tw-lane-tones'));
  });
}
/* Selection's line about the lane (programme mode, a sorted board). */
/* Selection's group line: the groups the section is in, why, and Move to group…. */
function groupFieldHtml(p, row) {
  const cohorts = TW.cohorts.get(row.lane);
  if (!cohorts) return '';
  const numbers = (cohorts.of.get(p.term_section_id) || []).map(LANE_WORDS.group).join(' · ');
  return safeHtml`<div class="tw-sel-field tw-sel-field-stack"><dt>${LANE_WORDS.groupOf}</dt><dd><span class="tw-sel-groups">${numbers}</span> <span class="tw-sel-hint">${row.group ? LANE_WORDS.pinnedGroup(row.group) : LANE_WORDS.packed}</span><span class="tw-sel-lane-act"><button type="button" class="btn btn-sm btn-neutral" data-tw-action="group" data-placement-id="${p.id}" data-focus-key="sel-group">${LANE_WORDS.moveToGroup}</button></span></dd></div>`;
}
function laneFieldHtml(p) {
  const row = laneRowOf(p);
  if (!row) return '';
  return safeHtml`<dl class="tw-sel-fields tw-sel-lane"><div class="tw-sel-field tw-sel-field-stack"><dt>${LANE_WORDS.lane}</dt><dd><span class="tw-lane-chip" data-lane-tone="${laneTone(row.lane)}"><span class="tw-lane-dot" aria-hidden="true"></span><bdi>${laneName(row.lane)}</bdi></span> <span class="tw-sel-hint">${laneReasonWords(row)}</span><span class="tw-sel-lane-act"><button type="button" class="btn btn-sm btn-neutral" data-tw-action="lane" data-placement-id="${p.id}" data-focus-key="sel-lane">${LANE_WORDS.moveTo}</button></span></dd></div>${groupFieldHtml(p, row)}</dl>`;
}

/* A programme or SHARED typed while the lens is from before the last change
   (or none is held): one read with the lens, joined when one is out
   (contract C). A lens that could not be read for this data is asked again
   only by the user (Selection's Refresh). */
function readLensForFilter() {
  if (!TW.scenarioId || !hasLensTokens(filterQuery()) || lensCurrent()) return;
  refreshWorkspaceQuality(true, { lens: true });
}

/* The inspector's own status line (outside the panel it redraws). */
function announceInspector(text) {
  const status = $('twInspectorStatus');
  if (!status) return;
  status.textContent = '';
  status.textContent = text;
}

function sectionLensForPlacement(placement) {
  const sid = placement?.term_section_id == null ? '' : String(placement.term_section_id);
  return TW.planLens.sections[sid] || null;
}

function courseLensForItem(item) {
  return TW.planLens.courses[courseKeyOf(item)] || null;
}

/* The programmes a filter token can name (E5b): the per-plan export's — the
   board programmes, upper-cased, in board order — as the programme view
   lists them; before a view is read, the board programmes this page holds
   (those the lens knows, when a lens without a view is held). */
function programmeTokens() {
  const lens = TW.planLens;
  if (Array.isArray(lens.programme_view?.programmes)) return lens.programme_view.programmes;
  const codes = [];
  (TW.boards || []).forEach(board => String(board.program || '').split(',').forEach(token => {
    const code = token.trim().toUpperCase();
    if (code && !codes.includes(code)) codes.push(code);
  }));
  return lens.loaded ? codes.filter(code => (lens.plans || []).includes(code)) : codes;
}

function planTokenFromSearch(search) {
  const q = String(search || '').trim().toUpperCase();
  if (!q) return '';
  if (q === 'SHARED') return 'SHARED';
  return programmeTokens().includes(q) ? q : '';
}

/* The left list's programme token: does the programme need this course (its
   demand, or the lens's allocation; SHARED, a course shared beyond its
   sections) — a question of its own, not the board's lens (E12). */
function courseMatchesPlanToken(item, token) {
  const courseLens = token ? courseLensForItem(item) : null;
  if (!courseLens) return false;
  if (token === 'SHARED') return !!courseLens.shared_overflow;
  const plans = courseLens.plans || {};
  const allocation = courseLens.allocation || {};
  return Number(plans[token] || 0) > 0 || Number(allocation[token] || 0) > 0;
}

/* The codes two courses share, from the lens's course keys, once per lens. */
const DUPLICATED_CODES = new WeakMap();
function duplicatedCodes() {
  const courses = TW.planLens.courses || {};
  let codes = DUPLICATED_CODES.get(courses);
  if (!codes) {
    const keysByCode = new Map();
    Object.keys(courses).forEach(key => {
      const code = courseColorKey(String(key).split('::')[0]);
      if (!keysByCode.has(code)) keysByCode.set(code, new Set());
      keysByCode.get(code).add(key);
    });
    codes = new Set([...keysByCode].filter(([code, keys]) => code !== '__UNKNOWN__' && keys.size > 1).map(([code]) => code));
    DUPLICATED_CODES.set(courses, codes);
  }
  return codes;
}
const duplicatedCodesKey = () => [...duplicatedCodes()].sort().join(' ');
function hasDuplicateCourseCode(code) {
  const target = courseColorKey(code);
  return target !== '__UNKNOWN__' && duplicatedCodes().has(target);
}

function compactCourseName(name) {
  return String(name || '').replace(/_/g, ' ').replace(/\s+/g, ' ').trim();
}

function activeWorkspaceSearch() {
  return ($('twSearch')?.value || '').trim().toUpperCase();
}

function workspaceSearchTokens() {
  return activeWorkspaceSearch().split(/\s+/).filter(Boolean);
}

function sectionBudgetSearch() {
  const local = ($('twSectionSearch')?.value || '').trim().toUpperCase();
  return local || activeWorkspaceSearch();
}

/* What the text filter reads of a meeting: what its card and Selection show
   (E7) — never the lens's own words (owner, role, allocation), which no card
   shows ("UNALLOCATED" or "core" finds nothing). */
function placementText(p) {
  // The words the user sees ("No room", "Online"), never the placer's marker;
  // the teacher as the card names it (a meeting row can carry a stale name).
  const meetingBits = (p.meetings || [])
    .map(m => [meetingRoomText(m.room, p), m.day, m.start_time, m.end_time].filter(Boolean).join(' '))
    .join(' ');
  return [
    p.course_code,
    p.course_key,
    p.course_name,
    p.section,
    p.department,
    p.day,
    p.start_time,
    p.end_time,
    placementRoomText(p),
    window.TimetableSectionTeacher.teacherOf(p).name,
    meetingBits,
  ].filter(Boolean).join(' ').toUpperCase();
}

/* The filter's tokens (contract D): `programmes` and `shared` are the lens's
   (a programme of the per-plan export's set, programmeTokens, and SHARED),
   the rest is `text`. */
function filterQuery() {
  const query = { programmes: [], shared: false, text: [] };
  workspaceSearchTokens().forEach(token => {
    const plan = planTokenFromSearch(token);
    if (plan === 'SHARED') query.shared = true;
    else if (plan) { if (!query.programmes.includes(plan)) query.programmes.push(plan); }
    else query.text.push(token);
  });
  return query;
}
const filterActive = query => Boolean(query.text.length || query.programmes.length || query.shared);

/* Every text token is in what the meeting shows. */
function textMatch(p, query = filterQuery()) {
  if (!query.text.length) return true;
  const text = placementText(p);
  return query.text.every(token => text.includes(token));
}

/* The lens (contract D): null when it cannot say (no programme or SHARED in
   the filter, no roles, a meeting the roles never saw); otherwise whether a
   per-plan file of the filter's programmes shows the meeting — any role,
   their union. The lens only dims, never folds (§7.1 #5). */
function inLens(p, query = filterQuery(), view = lensView(query).view) {
  const roles = lensRoles(p, query, view);
  return roles === null ? null : roles.length > 0;
}

/* Why a meeting is dimmed: 'filter' (the text), 'lens' (the programmes), both
   or neither. A dimmed card is an ordinary card (it drags, Enter, M, R). */
function placementDims(p, query = filterQuery(), view = lensView(query).view) {
  const dims = [];
  if (!textMatch(p, query)) dims.push('filter');
  if (inLens(p, query, view) === false) dims.push('lens');
  return dims;
}

function budgetMatchesSearch(c, search) {
  if (!search) return true;
  const courseLens = courseLensForItem(c);
  const lensBits = courseLens
    ? Object.entries(courseLens.plans || {})
        .filter(([, count]) => Number(count) > 0)
        .map(([plan, count]) => `${plan} ${count}`)
        .join(' ')
    : '';
  const text = [
    c.course_code,
    c.course_key,
    c.course_name,
    c.department,
    c.programme_term,
    lensBits,
  ].filter(v => v != null).join(' ').toUpperCase();
  return search.split(/\s+/).filter(Boolean).every(token => {
    const planToken = planTokenFromSearch(token);
    return planToken ? courseMatchesPlanToken(c, planToken) : text.includes(token);
  });
}

/* "{n} meetings" after "of": Arabic in the genitive (لقاء واحد، لقاءين، 3 لقاءات). */
const ofMeetings = n => (IS_AR
  ? pluralAr(n, { zero: '0 لقاء', one: 'لقاء واحد', two: 'لقاءين', few: '{n} لقاءات', many: '{n} لقاءً', other: '{n} لقاء' })
  : `${n} ${n === 1 ? 'meeting' : 'meetings'}`);

/* Words beside the filter (E21): the count is the meetings not dimmed of
   all the board's meetings; its title and the field's description add the
   tables folded for no match, then the lens's own words (lensCountWords). */
function searchCountWords(shown, total, folded) {
  if (IS_AR) return `المطابق للتصفية: ${shown} من ${ofMeetings(total)}${folded ? `؛ الجداول المطويّة لعدم وجود مطابق: ${folded}` : ''}.`;
  return `${shown} of ${total} ${total === 1 ? 'meeting matches' : 'meetings match'}${folded ? `; tables folded for no match: ${folded}` : ''}.`;
}
const upperFirst = text => text.charAt(0).toUpperCase() + text.slice(1);
const lowerFirst = text => text.charAt(0).toLowerCase() + text.slice(1);
const LENS_STATE_WORDS = {
  checking: IS_AR ? 'جارٍ التحقق…' : 'checking…',
  updating: IS_AR ? 'جارٍ التحديث…' : 'updating…',
};
/* Why the seating cannot say who sits where: the roles follow the plans'
   allocation and the marks, as the per-plan files do then. */
function seatingUnknownWords(programmes = []) {
  const names = programmes.map(isolatedText);
  if (IS_AR) {
    const lead = 'تعذّر تقييم توزيع الطلاب على الشعب: ';
    if (!names.length) return `${lead}تتبع الشعب توزيع الخطة، كما في الملفات لكل برنامج.`;
    if (names.length === 1) return `${lead}تتبع شعب ${names[0]} توزيع الخطة، كما في ملفه لكل برنامج.`;
    return `${lead}تتبع شعب ${names.join('، ')} توزيع خططها، كما في ملفاتها لكل برنامج.`;
  }
  const lead = 'The seating could not be evaluated: ';
  if (!names.length) return `${lead}sections follow the plan’s allocation, as the per-plan files do.`;
  if (names.length === 1) return `${lead}${names[0]}’s sections follow the plan’s allocation, as its per-plan file does.`;
  return `${lead}the sections of ${names.join(', ')} follow their plans’ allocation, as their per-plan files do.`;
}
/* The lens in the count's title and description (the states of §7.4, 6d):
   each programme's meetings in its timetable, or that its roles are being
   checked or updated, or could not be read; with the seating unknown, why. */
function lensCountWords(query, lv) {
  if (!hasLensTokens(query)) return '';
  const subject = upperFirst(lensParts(query).join(IS_AR ? '، ' : ', '));
  if (lv.state === 'checking' || lv.state === 'updating') return `${subject}: ${LENS_STATE_WORDS[lv.state]}`;
  if (lv.state === 'failed') {
    if (!IS_AR) return `The programme view could not be read; nothing is dimmed for ${lowerFirst(subject)}.`;
    return query.programmes.length === 1 && !query.shared
      ? `تعذّرت قراءة عرض البرامج؛ لم يُبهَت شيء للبرنامج ${subject}.`
      : `تعذّرت قراءة عرض البرامج؛ لم يُبهَت شيء لتصفية البرامج: ${subject}.`;
  }
  const meetings = drawnMeetings();
  const total = meetings.length;
  const counted = programmes => meetings
    .filter(p => lensRoles(p, { programmes, shared: query.shared, text: [] }, lv.view)?.length).length;
  const onlyShared = IS_AR ? ' (الشعب المشتركة فقط)' : ' (shared sections only)';
  const clauses = query.programmes.length
    ? query.programmes.map(plan => `${isolatedText(plan)}${query.shared ? onlyShared : ''}: ${counted([plan])} ${IS_AR ? 'من' : 'of'} ${ofMeetings(total)} ${IS_AR ? 'في جدوله' : 'in its timetable'}`)
    : [`${subject}: ${counted([])} ${IS_AR ? 'من' : 'of'} ${ofMeetings(total)} ${IS_AR ? 'في جداول البرامج' : 'in the programmes’ timetables'}`];
  const words = `${clauses.join(IS_AR ? '؛ ' : '; ')}.`;
  return lv.view.seating_assessed === false ? `${words} ${seatingUnknownWords(query.programmes)}` : words;
}
/* What the per-plan export will hold (E23): the programmes, shared
   sections, the text; or every programme's file. */
function exportScopeWords(query, raw) {
  if (!raw) return IS_AR ? 'ملف XLSX لكل برنامج بأوراق حسب فصل الخطة' : 'One XLSX per programme, sheets by plan term';
  const names = query.programmes.map(isolatedText);
  const parts = [];
  if (names.length) {
    parts.push(IS_AR ? `${names.length === 1 ? 'برنامج' : 'البرامج'} ${names.join('، ')} فقط`
      : `${names.length === 1 ? 'Programme' : 'Programmes'} ${names.join(', ')} only`);
  }
  if (query.shared) parts.push(IS_AR ? 'الشعب المشتركة فقط' : 'Shared sections only');
  if (query.text.length) {
    const text = query.text.join(' ');
    parts.push(IS_AR ? `ما يطابق «${text}» فقط` : `Only what matches "${text}"`);
  }
  return parts.join(' · ');
}
/* Text and attributes written only when they change: a live region is not
   read again, and the board's roving never hears a change it need not. */
function setText(element, text) {
  if (element && element.textContent !== text) element.textContent = text;
}
/* The same, rewriting the element's own text node: no node of the board is
   added or removed (only an empty element gains one). */
function setTextInPlace(element, text) {
  if (!element) return;
  const node = element.firstChild;
  if (node && node.nodeType === Node.TEXT_NODE && !node.nextSibling) {
    if (node.nodeValue !== text) node.nodeValue = text;
  } else {
    setText(element, text);
  }
}
function setAttr(element, name, value) {
  if (value == null || value === '') {
    if (element.hasAttribute(name)) element.removeAttribute(name);
  } else if (element.getAttribute(name) !== value) {
    element.setAttribute(name, value);
  }
}

function updateSearchStatus(lv = null) {
  const input = $('twSearch');
  if (!input) return;
  const q = activeWorkspaceSearch();
  const query = filterQuery();
  setText($('twExportScope'), exportScopeWords(query, q));
  if (!q) {
    setAttr(input, 'title', '');
    setText($('twSearchCount'), '');
    setText($('twSearchNote'), '');
    return;
  }
  const lens = lv || lensView(query);
  const meetings = drawnMeetings();
  const total = meetings.length;
  const shown = meetings.filter(p => !placementDims(p, query, lens.view).length).length;
  // Folded now: a table with no match the user has not opened.
  const folded = document.querySelectorAll('#twGrid .tw-fold-row:not([hidden]) .tw-fold-toggle[aria-expanded="false"]').length;
  const sentence = [searchCountWords(shown, total, folded), lensCountWords(query, lens)].filter(Boolean).join(' ');
  setAttr(input, 'title', sentence);
  setText($('twSearchNote'), sentence);
  setText($('twSearchCount'), IS_AR ? `${shown} من ${total}` : `${shown} of ${total}`);
}

/* What a table holds, in words (its fold, and its name for assistive technology). */
const TABLE_WORDS = {
  lecture: IS_AR ? 'المحاضرات' : 'Lectures',
  english: IS_AR ? 'الإنجليزية' : 'English',
  lab: IS_AR ? 'المعامل' : 'Labs',
  week: IS_AR ? 'الأسبوع' : 'Week',
};
/* "{n} meetings", nominative. */
const meetingsCount = n => (IS_AR
  ? pluralAr(n, { zero: 'لا لقاءات', one: 'لقاء واحد', two: 'لقاءان', few: '{n} لقاءات', many: '{n} لقاءً', other: '{n} لقاء' })
  : `${n} ${n === 1 ? 'meeting' : 'meetings'}`);
const matchesCount = n => (IS_AR
  ? pluralAr(n, { zero: 'لا شيء مطابق', one: 'مطابقة واحدة', two: 'مطابقتان', few: '{n} مطابقات', many: '{n} مطابقةً', other: '{n} مطابقة' })
  : `${n} ${n === 1 ? 'match' : 'matches'}`);
const foldLabel = (kind, n) => `${TABLE_WORDS[kind] || ''} · ${IS_AR ? 'لا شيء مطابق' : 'no match'} · ${meetingsCount(n)}`;

/* A dimmed card's reason: one shared note each (outside #twGrid, so writing
   it never touches the board), named by the card's aria-describedby. */
const DIM_NOTE_IDS = { filter: 'twDimNoteFilter', lens: 'twDimNoteLens' };
/* The lens's tokens in words: each programme isolated, then shared sections. */
const lensParts = query => [...query.programmes.map(isolatedText), ...(query.shared ? [IS_AR ? 'الشعب المشتركة' : 'shared sections'] : [])];
/* Why the lens dims a card: no per-plan file of the filter's programmes
   shows it (with SHARED, none shows it as a shared section). */
function lensNote(query) {
  if (!hasLensTokens(query)) return '';
  const names = query.programmes.map(isolatedText);
  if (query.shared) {
    if (!names.length) return IS_AR ? 'ليست شعبة مشتركة في جدول أي برنامج' : 'Not a shared section in any programme’s timetable';
    if (names.length === 1) return IS_AR ? `ليست شعبة مشتركة في جدول ${names[0]}` : `Not a shared section in ${names[0]}’s timetable`;
    return IS_AR ? `ليست شعبة مشتركة في هذه الجداول: ${names.join('، ')}` : `Not a shared section in these timetables: ${names.join(', ')}`;
  }
  if (names.length === 1) return IS_AR ? `ليست في جدول ${names[0]}` : `Not in ${names[0]}’s timetable`;
  return IS_AR ? `ليست في أيٍّ من جداول: ${names.join('، ')}` : `In none of these timetables: ${names.join(', ')}`;
}
function dimNotes(query) {
  return { filter: IS_AR ? 'خارج التصفية' : 'Outside the filter', lens: lensNote(query) };
}
/* The legend's line for a lens dim: "Dimmed: " and the note. */
const lensLegendWords = note => `${IS_AR ? 'باهتة: ' : 'Dimmed: '}${IS_AR ? note : lowerFirst(note)}`;

/* The filter and the lens over the drawn board, in place (contract D). It
   runs after a draw, a filter change, a tone change and a lens change, and
   writes attributes and text only — never the board's nodes — so a drag, a
   focused card and the keyboard's stop survive it:
   - each card's dim (`data-dim` filter and/or lens, its notes in
     `aria-describedby`, their words in its title, then the lens's role words,
     or "(checking)" for a meeting the roles never saw);
   - each table the text matches nothing in folds: its fold row shows (the
     table's one stop) and its rows hide, unless the user opened it for this
     board and text (TW.foldOpen); the fold's tone counts;
   - each group heading's matches, the legend's dim lines and the count.
   Roving reads its stops again only when a table folded or opened. A caller
   that has the issue model's `byPlacement` passes it (applyCardTones), so a
   tone update builds the model once. */
function applyGridView(byPlacement = buildBoardIssues().byPlacement) {
  const grid = $('twGrid');
  const query = filterQuery();
  const active = filterActive(query);
  const lens = lensView(query);
  const lensOn = hasLensTokens(query);
  // The programmes the board is dimmed for now, from roles it may keep while
  // newer ones are read ('updating').
  TW.lensKeyShown = lens.view ? lensKey(query) : '';
  const scope = `${TW.loadedBoardId ?? ''}|${query.text.join(' ')}`;
  if (scope !== TW.foldScope) {
    TW.foldScope = scope;
    TW.foldOpen.clear();
  }
  const byId = new Map(drawnMeetings().map(p => [String(p.id), p]));
  const notes = dimNotes(query);
  setText($('twDimNoteFilter'), notes.filter);
  setText($('twDimNoteLens'), notes.lens);
  const shownInGroup = new Map();
  // Each group's tone counts, for a lane's heading.
  const tonesInGroup = new Map();
  let moved = false;
  const dimmed = { filter: false, lens: false };
  grid.querySelectorAll('[role="grid"]').forEach(table => {
    const group = table.dataset.group || '-';
    const tones = { critical: 0, warning: 0 };
    let matched = 0;
    table.querySelectorAll('.tw-card[data-placement-id]').forEach(card => {
      const id = card.dataset.placementId;
      const p = byId.get(id);
      const roles = p && lensOn ? lensRoles(p, query, lens.view) : null;
      const dims = p && active ? [...(textMatch(p, query) ? [] : ['filter']), ...(roles && !roles.length ? ['lens'] : [])] : [];
      if (!dims.includes('filter')) matched++;
      // A Shared section drawn for reference is not the lane's own: it dims and
      // folds like any card but is never counted in the lane's heading.
      const own = card.dataset.overlay !== 'shared';
      // A matching overlay card is a visible match: it counts here (the heading
      // and the fold agree), never in the tone counts.
      if (!dims.length) shownInGroup.set(group, (shownInGroup.get(group) || 0) + 1);
      dims.forEach(dim => { dimmed[dim] = true; });
      setAttr(card, 'data-dim', dims.join(' '));
      setAttr(card, 'aria-describedby', dims.map(dim => DIM_NOTE_IDS[dim]).join(' '));
      // What the programmes' files make of it: its roles; unknown while the
      // roles are read (or never saw it); nothing when they could not be read.
      const lensWords = !p || !lensOn ? [] : roles ? roleWords(p, roles) : lens.state === 'failed' ? [] : [LENS_UNKNOWN];
      const title = [card._twToneReason || '', card.dataset.identity || '', ...dims.map(dim => notes[dim]), ...lensWords].filter(Boolean).join(' | ');
      if (card.title !== title) card.title = title;
      const tone = byPlacement.get(id)?.tone;
      if (own && tone in tones) tones[tone]++;
    });
    const sum = tonesInGroup.get(group) || { critical: 0, warning: 0 };
    sum.critical += tones.critical;
    sum.warning += tones.warning;
    tonesInGroup.set(group, sum);
    const fold = [...table.children].find(element => element.classList.contains('tw-fold-row'));
    const body = [...table.children].find(element => element.classList.contains('tw-fold-body'));
    const toggle = fold?.querySelector('.tw-fold-toggle');
    if (!fold || !body || !toggle) return;
    const noMatch = query.text.length > 0 && matched === 0;
    const open = !noMatch || TW.foldOpen.has(toggle.dataset.foldKey);
    if (fold.hidden !== !noMatch) { fold.hidden = !noMatch; moved = true; }
    if (body.hidden !== !open) { body.hidden = !open; moved = true; }
    setAttr(toggle, 'aria-expanded', String(open));
    fold.querySelectorAll('.tw-fold-tone').forEach(mark => {
      const n = tones[mark.dataset.tone] || 0;
      if (mark.hidden !== !n) mark.hidden = !n;
      const count = mark.querySelector('.tw-fold-n')?.firstChild;
      if (count && count.nodeValue !== String(n)) count.nodeValue = String(n);
    });
  });
  grid.querySelectorAll('.tw-group-head[data-group]').forEach(head => {
    const meta = head.querySelector('.tw-group-meta')?.firstChild;
    const text = `${head.dataset.what || ''}${active ? ` · ${matchesCount(shownInGroup.get(head.dataset.group) || 0)}` : ''}`;
    if (meta && meta.nodeValue !== text) meta.nodeValue = text;
    // A lane's heading counts its cards that block publishing or warn.
    const sum = tonesInGroup.get(head.dataset.group) || { critical: 0, warning: 0 };
    head.querySelectorAll('.tw-lane-tone').forEach(mark => {
      const n = sum[mark.dataset.tone] || 0;
      if (mark.hidden !== !n) mark.hidden = !n;
      const count = mark.querySelector('.tw-lane-n')?.firstChild;
      if (count && count.nodeValue !== String(n)) count.nodeValue = String(n);
    });
  });
  // The legend says what each kind of dim means, while a card has it.
  const legend = $('twLegendDim');
  if (legend && legend.hidden !== !dimmed.filter) legend.hidden = !dimmed.filter;
  const legendLens = $('twLegendDimLens');
  if (legendLens) {
    if (legendLens.hidden !== !dimmed.lens) legendLens.hidden = !dimmed.lens;
    if (dimmed.lens) setTextInPlace(legendLens.querySelector('.tw-legend-words'), lensLegendWords(notes.lens));
  }
  if (moved) boardNav?.refresh();
  updateSearchStatus(lens);
}

/* A located card inside a folded table: the fold opens first (as a click on
   its toggle would, remembered for this board and text), so the card can be
   seen and the keyboard's stop can be set on it. */
function openFoldOf(card) {
  const body = card?.closest('.tw-fold-body');
  if (!body || !body.hidden) return false;
  const toggle = body.closest('[role="grid"]')?.querySelector('.tw-fold-toggle');
  body.hidden = false;
  if (toggle) toggle.setAttribute('aria-expanded', 'true');
  if (toggle?.dataset.foldKey) TW.foldOpen.add(toggle.dataset.foldKey);
  (toggle || body).dispatchEvent(new CustomEvent('ux-disclosure', { bubbles: true, detail: { open: true, key: null } }));
  return true;
}

function renderGridWithSlots(slots, labSlots) {
  const gridEl = $('twGrid');
  $('twEmptyState').style.display = 'none';
  gridEl.classList.remove('d-none');
  gridEl.style.display = '';
  gridEl.innerHTML = '';
  // The Shared sections drawn for reference in this draw (With Shared).
  TW.overlayIds = new Set();

  labSlots = labSlots || [];
  // The blocked cells, days and periods every table of this draw shows, and
  // the block buttons already given a Tab stop (one per day or period).
  TW.blockCtx = blockContext([...slots, ...labSlots]);
  TW.blockHeadStops = new Set();
  // Every meeting is drawn: the filter folds and dims in place
  // (applyGridView), so typing never draws the board again.
  const placements = TW.placements;
  // The codes two courses share, as these cards name them (a lens answer
  // that changes them draws the board again, afterLensAnswer).
  TW.drawnDupKey = duplicatedCodesKey();

  // ── The board's groups: its student groups, its programme lanes (grouped by
  //    programme, once the lanes are sorted), else one group per section label ──
  const student = boardStudentGroups();
  const lanes = boardLanes();
  TW.drawnBoardId = TW.loadedBoardId;
  TW.away = new Map();
  TW.cardCopies = new Map();
  let groups;
  if (lanes) {
    groups = laneGroups(placements, lanes);
    TW.cohorts = new Map(groups.map(group => [group.lane, packLane(group.placements)]));
    // A lane shown alone that this board does not have: every lane.
    if (TW.laneFocus && !groups.some(group => group.lane === TW.laneFocus)) TW.laneFocus = null;
  } else {
    const bySec = {};
    placements.forEach(p => {
      const sec = p.section || 'S1';
      if (!bySec[sec]) bySec[sec] = [];
      bySec[sec].push(p);
    });
    // Natural order (S2 before S10), and the group is named by its real label.
    groups = Object.keys(bySec).sort((a, b) => a.localeCompare(b, undefined, { numeric: true, sensitivity: 'base' }))
      .map(secKey => ({ key: secKey, lane: null, placements: bySec[secKey] }));
  }
  const numGroups = groups.length;
  // Under a "Section S2" heading every card is S2: the card names its course
  // only. A board with a single group has no heading, so its cards keep it.
  // A lane or a student group holds several section numbers, so its cards keep
  // theirs.
  if (!lanes) TW.cohorts = new Map();
  TW.cardsShowSection = Boolean(lanes || student) || numGroups <= 1;
  TW.gridLanes = Boolean(lanes);

  // Only the board's first table points at the keys line.
  TW.gridKeysDescribed = false;
  TW.gridTables = 0;
  // Meetings parked under their tables (6e): the legend explains the strip.
  TW.gridParked = 0;
  // If no placements, show empty grid
  if (numGroups === 0) {
    _renderSingleGrid(gridEl, slots, [], 'tw-grid-table', null, 'lecture');
    if (labSlots.length) {
      gridEl.appendChild(gridSubheading(IS_AR ? 'المعامل (100 دقيقة)' : 'Labs (100 min)', 'lab'));
      _renderSingleGrid(gridEl, labSlots, [], 'tw-grid-table tw-lab-grid', null, 'lab');
    }
    applyCardTones();
    boardNav?.refresh();
    renderLaneBar();
    return;
  }

  const instead = studentGroupsInstead();
  if (instead) studentGroupsLine(gridEl, instead);
  if (student) drawStudentGroups(gridEl, slots, labSlots, student);
  else groups.forEach((group, gi) => {
    // One lane shown alone (the lane bar): the others are not drawn.
    if (lanes && TW.laneFocus && group.lane !== TW.laneFocus) return;
    const secKey = group.key;
    // One group of the lane shown alone (the lane bar): its sections only.
    const cohort = lanes && TW.laneGroup && group.lane === TW.laneFocus ? TW.cohorts.get(group.lane)?.groups[TW.laneGroup - 1] : null;
    const groupPlacements = cohort ? group.placements.filter(p => cohort.includes(p.term_section_id)) : group.placements;
    const tsIds = new Set(groupPlacements.map(p => p.term_section_id));
    // With Shared: the Shared sections this lane's students also take, drawn
    // after the lane's own (never filtered by group).
    const overlay = lanes && TW.withShared && group.lane === TW.laneFocus ? sharedOverlay(group.lane, lanes) : [];
    overlay.forEach(p => TW.overlayIds.add(p.term_section_id));
    const allForGroup = [...placements.filter(p => tsIds.has(p.term_section_id)), ...overlay];

    // Separate lecture and lab placements (the grid's lab rule; an English
    // bundle is a lecture here, and goes to its own table below).
    const lecturePlacements = allForGroup.filter(p => !isLabMeeting(p));
    const labPlacements = allForGroup.filter(p => isLabMeeting(p));

    // Group header: the lane, or the section label it really is, and what it
    // holds (the filter's matches are added in place, by applyGridView).
    if (lanes) {
      gridEl.appendChild(laneHeadNode(group, gi, lanes, new Set(overlay.map(p => p.term_section_id)).size));
    } else if (numGroups > 1) {
      const courses = new Set(groupPlacements.map(p => p.course_code));
      const hdr = document.createElement('h3');
      hdr.className = 'tw-group-head';
      hdr.id = `twGroup-${gi}`;
      hdr.dataset.group = secKey;
      const what = IS_AR
        ? pluralAr(courses.size, { one: 'مقرر واحد', two: 'مقرران', few: '{n} مقررات', many: '{n} مقرراً', other: '{n} مقرر' })
        : `${courses.size} ${courses.size === 1 ? 'course' : 'courses'}`;
      hdr.dataset.what = what;
      hdr.innerHTML = `<span class="tw-group-name">${IS_AR ? 'الشعبة' : 'Section'} <bdi>${esc(secKey)}</bdi></span><span class="tw-group-meta">${esc(what)}</span>`;
      gridEl.appendChild(hdr);
    }

    // Lecture grid
    const gridInner = document.createElement('div');
    gridInner.className = 'tw-grid-inner';
    const englishPlacements = lecturePlacements.filter(p => globalThis.TimetableMeetingPolicy?.isEnglish(p));
    _renderSingleGrid(gridInner, slots, lecturePlacements.filter(p => !globalThis.TimetableMeetingPolicy?.isEnglish(p)), 'tw-grid-table', secKey, 'lecture');
    if (englishPlacements.length) {
      const heading = document.createElement('div'); heading.className = 'tw-english-heading';
      heading.textContent = IS_AR ? 'الإنجليزية · لقاءات متصلة لمدة ثلاث ساعات' : 'English · continuous three-hour meetings';
      gridInner.appendChild(heading);
      // Its columns come from its meetings on the grid (a teaching day); one
      // on any other day is off it (the day is checked first) and parked.
      const columns = TimetableMeetingPolicy.gridSlots(englishPlacements.filter(isPlacementOnGrid));
      _renderSingleGrid(gridInner, columns, englishPlacements, 'tw-grid-table tw-english-grid', secKey, 'english');
    }
    gridEl.appendChild(gridInner);

    // Lab grid: when there are lab columns, or a lab to park under it.
    if (labSlots.length || labPlacements.length) {
      gridEl.appendChild(gridSubheading(IS_AR ? 'المعامل' : 'Labs', 'lab'));
      const labInner = document.createElement('div');
      labInner.className = 'tw-grid-inner';
      _renderSingleGrid(labInner, labSlots, labPlacements, 'tw-grid-table tw-lab-grid', secKey, 'lab');
      gridEl.appendChild(labInner);
    }
  });
  if (TW.placements.length) gridEl.insertAdjacentHTML('beforeend', boardLegendHtml({ parked: TW.gridParked > 0 }));
  // New cards take their tones, the filter's view and the selection at once,
  // not at the next redraw.
  markSelection();
  applyCardTones();
  boardNav?.refresh();
  renderLaneBar();
  // The Shared sections drawn for reference may have changed: Selection's
  // buttons follow them.
  syncSelectionActions();
}

/* A table's name for assistive technology: what it holds, and its lane, or
   its section group when the board has several. */
function gridLabel(secKey, kind) {
  const what = TABLE_WORDS[kind] || '';
  if (String(secKey || '').startsWith('lane:')) return `${laneName(String(secKey).slice(5))} · ${what}`;
  return secKey && TW.cardsShowSection === false ? `${IS_AR ? 'الشعبة' : 'Section'} ${secKey} · ${what}` : what;
}
const DAY_NAMES_EN = ['Sunday', 'Monday', 'Tuesday', 'Wednesday', 'Thursday'];
const minutesOf = time => { const [h, m] = String(time || '0:0').split(':').map(Number); return h * 60 + m; };

/* ── Where a meeting is drawn (design record §7.2 item 6, 6e; E14) ──
   One cell key for the renderer and the grid's rule, read as the server reads
   a stored time (timetable_slot_config._TIME, _minutes and _hhmm): H:MM or
   HH:MM, seconds allowed, hours 0–23 — "9:00" and "09:00:00" are 09:00 —
   and anything else is no time; the day upper-cased to three letters ("sun"
   is SUN). A meeting with no cell is parked under its table, never lost.
   The time rule is the slot module's `minutes` (loaded before this script),
   which the slot dialog's lengths read too (6f): one client copy. */
function timeMinutes(value) {
  return window.TimetableSlotConfig.minutes(value);
}
function hhmm(value) {
  const minutes = timeMinutes(value);
  return minutes == null ? null : `${String(Math.floor(minutes / 60)).padStart(2, '0')}:${String(minutes % 60).padStart(2, '0')}`;
}
const dayKey = day => String(day || '').toUpperCase().slice(0, 3);
/* `DAY|HH:MM`, or null for a start that is no time (it matches no column). */
function cellKey(day, start) {
  const time = hhmm(start);
  return time ? `${dayKey(day)}|${time}` : null;
}
/* The grid's lab rule (timetable_slot_config.is_lab_meeting): more than 80
   minutes. An English bundle is never a lab: it has its own table. */
function isLabMeeting(p) {
  if (globalThis.TimetableMeetingPolicy?.isEnglish(p)) return false;
  const start = timeMinutes(p.start_time);
  const end = timeMinutes(p.end_time);
  return start != null && end != null && end - start > 80;
}

/* A day in words: the grid's five, then Friday and Saturday, where a meeting
   off the grid can fall (6e). `long` gives English its full names (Arabic has
   one form). Any other value is no day the page knows: '' (the caller shows
   the value itself, isolated). */
const WEEK = ['SUN', 'MON', 'TUE', 'WED', 'THU', 'FRI', 'SAT'];
const WEEK_SHORT = [...DAY_LABELS, ...(IS_AR ? ['الجمعة', 'السبت'] : ['Fri', 'Sat'])];
const WEEK_LONG = IS_AR ? WEEK_SHORT : [...DAY_NAMES_EN, 'Friday', 'Saturday'];
function dayWord(day, { long = false } = {}) {
  const index = WEEK.indexOf(dayKey(day));
  return index < 0 ? '' : (long ? WEEK_LONG : WEEK_SHORT)[index];
}
/* The same as plain text: an unknown value isolated, none a dash. */
const dayText = (day, options) => dayWord(day, options) || (String(day || '').trim() ? isolatedText(String(day).trim()) : '—');
/* As HTML: an unknown value escaped in its own <bdi>. */
const dayHtml = (day, options) => {
  const word = dayWord(day, options);
  if (word) return esc(word);
  return String(day || '').trim() ? `<bdi>${esc(String(day).trim())}</bdi>` : '—';
};

/* The words of the parking strip (6e): a table's meetings whose day or start
   no column of their kind has. */
const PARK_WORDS = IS_AR ? {
  head: 'خارج الشبكة', headMore: ' — خارج أعمدة الجدول', underTable: 'أسفل جدوله',
  legend: 'أسفل الجدول: لقاءاته خارج الأعمدة (المفتاح M ينقل أحدها إلى الجدول)',
} : {
  head: 'Off grid', headMore: ' — outside the grid’s columns', underTable: 'under its table',
  legend: 'Under a table: its meetings outside the columns (M moves one onto the grid)',
};
/* The strip's order: by day (SUN…SAT, then any other value by its text),
   then start (a start that is no time last), then course, then id (a strip
   is one section group's, so its cards share their section label). */
const PARK_NO_TIME = 24 * 60;
function parkOrder(a, b) {
  const day = p => { const i = WEEK.indexOf(dayKey(p.day)); return i < 0 ? WEEK.length : i; };
  const start = p => timeMinutes(p.start_time) ?? PARK_NO_TIME;
  return day(a) - day(b)
    || (day(a) === WEEK.length ? String(a.day || '').localeCompare(String(b.day || '')) : 0)
    || start(a) - start(b)
    || String(a.course_code || '').localeCompare(String(b.course_code || ''), undefined, { numeric: true })
    || Number(a.id) - Number(b.id);
}

function gridSubheading(text, kind) {
  const heading = document.createElement('div');
  heading.className = `tw-subhead tw-subhead-${kind}`;
  heading.textContent = text;
  return heading;
}

/* One table of the board: an ARIA grid (design record §7.3, 5a) whose rows
   are `.ux-grid-row` (display: contents) on the CSS grid. The keyboard moves
   over its cards, and over the empty cells, with UXControls.roving.
   Its first row is its fold (§7.2 item 6, 6c; contract D), hidden until the
   filter's text matches nothing in the table; the header, the day rows and,
   when any of its meetings has no cell, the parking strip (6e) follow in a
   `display: contents` rowgroup the fold hides. Every meeting is drawn once:
   in its cell, or in the strip.
   `week` ({label, clashing}): the table is a student group's whole week. Each
   class is in the lecture column it shares most time with and says its own
   time when it is not the column's; a three-hour English class spans the
   columns it covers, one cell with whatever else meets there; the cards in
   `clashing` (placement ids) wear the clash mark. */
function _renderSingleGrid(container, slots, placements, className, secKey, kind = 'lecture', week = null) {
  // Transposed: columns = time slots, rows = days. The column count is the one
  // layout fact the stylesheet cannot know; everything else is in its classes
  // (a table with no column, drawn only for its strip, still lays out one).
  const numSlots = slots.length;
  const blockCtx = TW.blockCtx || blockContext([...scenarioLectureSlots(), ...scenarioLabSlots()]);
  const table = document.createElement('div');
  table.className = className;
  table.style.setProperty('--tw-slots', String(Math.max(numSlots, 1)));
  table.setAttribute('role', 'grid');
  table.setAttribute('aria-label', week?.label || gridLabel(secKey, kind));
  if (!TW.gridKeysDescribed) {
    table.setAttribute('aria-describedby', 'twGridKeys');
    TW.gridKeysDescribed = true;
  }
  const group = secKey || '-';
  table.dataset.group = group;
  table.dataset.kind = kind;
  // The fold: one gridcell holding the global disclosure toggle (a roving
  // stop, so never a Tab stop of its own), then its tone counts, each a
  // count beside its icon with the words for assistive technology; the
  // counts are written in place by applyGridView.
  TW.gridTables = (TW.gridTables || 0) + 1;
  const bodyId = `twFoldBody-${TW.gridTables}`;
  const fold = document.createElement('div');
  fold.className = 'ux-grid-row tw-fold-row';
  fold.setAttribute('role', 'row');
  fold.hidden = true;
  const foldCell = document.createElement('div');
  foldCell.className = 'tw-fold-cell';
  foldCell.setAttribute('role', 'gridcell');
  // It spans the table: the day column and every slot.
  foldCell.setAttribute('aria-colspan', String(numSlots + 1));
  const toggle = document.createElement('button');
  toggle.type = 'button';
  toggle.className = 'ux-disclosure-toggle tw-fold-toggle';
  toggle.tabIndex = -1;
  toggle.setAttribute('aria-expanded', 'false');
  toggle.setAttribute('aria-controls', bodyId);
  toggle.dataset.foldKey = `${group}|${kind}`;
  toggle.dataset.focusKey = `fold:${group}|${kind}`;
  toggle.innerHTML = '<span class="ux-disclosure-label"></span><span class="tw-fold-tones">'
    + ['critical', 'warning'].map(tone => `<span class="tw-fold-tone" data-tone="${tone}" hidden><span class="ux-tone-icon" data-tone="${tone}" aria-hidden="true"></span><span class="visually-hidden">${TONE_LEAD[tone]}: </span><span class="tw-fold-n">0</span></span>`).join('')
    + '</span><span class="ux-disclosure-chevron" aria-hidden="true"></span>';
  foldCell.appendChild(toggle);
  fold.appendChild(foldCell);
  table.appendChild(fold);
  const body = document.createElement('div');
  body.className = 'tw-fold-body';
  body.setAttribute('role', 'rowgroup');
  body.id = bodyId;
  table.appendChild(body);
  const row = () => {
    const element = document.createElement('div');
    element.className = 'ux-grid-row';
    element.setAttribute('role', 'row');
    body.appendChild(element);
    return element;
  };

  // One sticky header row: the slot's number above its times.
  const head = row();
  const corner = document.createElement('div');
  corner.className = 'tw-grid-header tw-grid-corner';
  corner.setAttribute('role', 'columnheader');
  corner.innerHTML = `<span class="visually-hidden">${IS_AR ? 'اليوم' : 'Day'}</span>`;
  head.appendChild(corner);
  slots.forEach((s, i) => {
    const hdr = document.createElement('div');
    hdr.className = 'tw-grid-header';
    hdr.setAttribute('role', 'columnheader');
    hdr.setAttribute('aria-label', `${IS_AR ? 'الفترة' : 'Slot'} ${i + 1}${IS_AR ? '،' : ','} \u2066${s.start}–${s.end}\u2069`);
    hdr.innerHTML = `<span class="tw-slot-no">${i + 1}</span><bdi class="tw-slot-time">${esc(s.start)}–${esc(s.end)}</bdi>`;
    // The English table's columns come from its meetings: no period of their own.
    if (kind !== 'english') decorateBlockHead(hdr, { start: s.start, end: s.end }, blockCtx);
    head.appendChild(hdr);
  });

  // Where each meeting goes (E14): the first column whose cell key is its
  // own (two columns with one start draw it once); a meeting with no such
  // cell — its day is no teaching day, or no column of this table starts at
  // its time — is parked in the strip under the table (6e).
  const firstColumn = new Map();
  DAYS.forEach(day => slots.forEach((slot, index) => {
    const key = cellKey(day, slot.start);
    if (key && !firstColumn.has(key)) firstColumn.set(key, index);
  }));
  const inCell = new Map();
  const parked = [];
  // A week: the columns each day's English classes cover (cells drawn as
  // one), and what a class says beyond its cell.
  const covers = new Map(DAYS.map(day => [day, []]));
  const cardOptions = p => {
    if (!week) return {};
    const column = slots[TimetableGroupWeek.column(slots, p.start_time, p.end_time)];
    const spans = globalThis.TimetableMeetingPolicy?.isEnglish(p) && TimetableGroupWeek.englishColumns(slots, p.start_time, p.end_time);
    return { ownTime: !spans && (hhmm(p.start_time) !== hhmm(column?.start) || hhmm(p.end_time) !== hhmm(column?.end)), clash: week.clashing.has(p.id) };
  };
  placements.forEach(p => {
    let key = cellKey(p.day, p.start_time);
    if (week) {
      const spans = globalThis.TimetableMeetingPolicy?.isEnglish(p) ? TimetableGroupWeek.englishColumns(slots, p.start_time, p.end_time) : null;
      const at = spans ? spans[0] : TimetableGroupWeek.column(slots, p.start_time, p.end_time);
      key = at < 0 ? null : `${dayKey(p.day)}|${at}`;
      if (key && spans) covers.get(dayKey(p.day))?.push(spans);
    }
    if (week ? !key || !covers.has(dayKey(p.day)) : !firstColumn.has(key)) { parked.push(p); return; }
    if (!inCell.has(key)) inCell.set(key, []);
    inCell.get(key).push(p);
  });

  // Day rows
  DAYS.forEach((day, di) => {
    const line = row();
    const merged = week ? TimetableGroupWeek.joined(covers.get(day)) : [];
    // Day label
    const lbl = document.createElement('div');
    lbl.className = 'tw-grid-slot-label';
    lbl.setAttribute('role', 'rowheader');
    if (!IS_AR) lbl.setAttribute('aria-label', DAY_NAMES_EN[di]);
    lbl.textContent = DAY_LABELS[di];
    decorateBlockHead(lbl, { day }, blockCtx);
    line.appendChild(lbl);

    // Slot cells
    slots.forEach((slot, index) => {
      // A column an earlier one's cell covers (a week's English class).
      const range = merged.find(([from, to]) => from <= index && index <= to) || [index, index];
      if (index > range[0]) return;
      const parts = slots.slice(range[0], range[1] + 1);
      const cell = document.createElement('div');
      cell.className = 'tw-cell';
      cell.setAttribute('role', 'gridcell');
      if (parts.length > 1) {
        cell.setAttribute('aria-colspan', String(parts.length));
        cell.style.setProperty('--tw-span', String(parts.length));
        cell.dataset.parts = JSON.stringify(parts.map(part => [part.start, part.end]));
      }
      cell.dataset.day = day;
      cell.dataset.start = slot.start;
      cell.dataset.end = slot.end;
      cell.dataset.uxCol = String(minutesOf(slot.start));
      cell.dataset.focusKey = `cell:${secKey || '-'}:${kind}|${day}|${slot.start}`;

      cell.addEventListener('dragover', onDragOver);
      cell.addEventListener('dragleave', onDragLeave);
      cell.addEventListener('drop', onDrop);

      // The meetings this cell holds.
      const key = cellKey(day, slot.start);
      const cellPlacements = week ? parts.flatMap((_part, i) => inCell.get(`${day}|${index + i}`) || []).sort(parkOrder)
        : key && firstColumn.get(key) === index ? (inCell.get(key) || []) : [];

      if (cellPlacements.length === 1) {
        const p = cellPlacements[0];
        const card = createPlacementCard(p, cardOptions(p));
        cell.appendChild(card);
      } else if (cellPlacements.length > 1) {
        // Sections sharing a time are not a clash by themselves (parallel
        // sections for other cohorts): the model tones what the server calls one.
        // Each says where it is in the stack (the keyboard walks it with ↑/↓).
        cellPlacements.forEach((p, i) => {
          const card = createPlacementCard(p, cardOptions(p));
          card.insertAdjacentHTML('beforeend', `<span class="visually-hidden">${IS_AR
            ? `(${i + 1} من ${cellPlacements.length} في هذا الوقت)`
            : `(${i + 1} of ${cellPlacements.length} at this time)`}</span>`);
          cell.appendChild(card);
        });
      }

      // A blocked cell (scenario.blocked_slots, keyed by its raw day and
      // start, as the engines key it) is hatched. In block mode a click on an
      // empty cell blocks or unblocks it (Enter: the board's activate); its
      // hover toggle does so in any mode, a cell with meetings included.
      const blockedPart = part => blockCtx.blocked.has(`${day}|${part.start}`);
      if (parts.some(blockedPart)) {
        cell.classList.add('tw-cell-blocked');
        if (!cellPlacements.length) cell.title = BLOCK_WORDS.cellBlocked;
      }
      // A cell over several columns has each one's toggle, at that column.
      parts.forEach((part, i) => {
        const toggle = addBlockToggle(cell, { kind: 'cell', day, start: part.start, end: part.end }, blockedPart(part));
        toggle?.style.setProperty('--tw-after', String(parts.length - 1 - i));
      });
      if (!cellPlacements.length) {
        cell.addEventListener('click', event => {
          // The toggle's own click has blocked it already.
          if (!TW.blockMode || event.target.closest?.('.tw-block-toggle')) return;
          event.stopPropagation();
          toggleBlockedCell(day, slot.start);
        });
      }

      line.appendChild(cell);
    });
  });

  // The parking strip (6e, E13): the table's last row, only when it holds a
  // meeting; one gridcell per meeting (ordered by day, then start), each a
  // `tw-cell` container for the card's anatomy and placed in time
  // (`data-ux-col`), so ↓ from the last day lands on the nearest and ←/→ walk
  // the strip. It is no drop target: a card leaves it by a drop on a cell or
  // by M (Move).
  if (parked.length) {
    const strip = row();
    strip.classList.add('tw-park-row');
    const stripHead = document.createElement('div');
    stripHead.className = 'tw-grid-slot-label tw-park-head';
    stripHead.setAttribute('role', 'rowheader');
    stripHead.innerHTML = `${esc(PARK_WORDS.head)}<span class="visually-hidden">${esc(PARK_WORDS.headMore)}</span>`;
    strip.appendChild(stripHead);
    const park = document.createElement('div');
    park.className = 'tw-park';
    parked.sort(parkOrder).forEach(p => {
      const cell = document.createElement('div');
      cell.className = 'tw-park-cell';
      cell.setAttribute('role', 'gridcell');
      cell.dataset.uxCol = String(timeMinutes(p.start_time) ?? PARK_NO_TIME);
      cell.dataset.focusKey = `park:${secKey || '-'}:${kind}|${p.id}`;
      cell.appendChild(createPlacementCard(p, { ...cardOptions(p), parked: true }));
      park.appendChild(cell);
    });
    strip.appendChild(park);
    TW.gridParked = (TW.gridParked || 0) + parked.length;
  }

  // What the fold says it holds: the meetings drawn in this table.
  toggle.querySelector('.ux-disclosure-label').textContent = foldLabel(kind, body.querySelectorAll('.tw-card').length);
  container.appendChild(table);
}

/* A placement's room in words, never the placer's "UNASSIGNED" marker. */
function placementRoomText(p) {
  if (globalThis.TimetableMeetingPolicy?.isEnglish(p)) return TimetableMeetingPolicy.roomLabel(p, IS_AR);
  if (p.is_online) return IS_AR ? 'عن بُعد' : 'Online';
  // The placer's marker on a section that needs no room is not a missing room.
  if (p.room_state === 'unassigned' || p.room === 'UNASSIGNED') return p.needs_room === false ? '' : (IS_AR ? 'بلا قاعة' : 'No room');
  if (p.room_state === 'unset' || !String(p.room || '').trim()) return '';
  return p.room;
}
function meetingRoomText(room, p = null) {
  if (p?.is_online) return IS_AR ? 'عن بُعد' : 'Online';
  if (room === 'UNASSIGNED') return p?.needs_room === false ? '—' : (IS_AR ? 'بلا قاعة' : 'No room');
  return String(room || '').trim() || '—';
}

/* A card. A parked one (6e) shows its day and time, since no row or column
   says them: `{parked: true}` puts them on a line of their own, which the
   card's words for assistive technology then need not repeat. `ownTime` does
   the same for the time alone (a student group's week, whose column has
   another), and `clash` marks a class that meets at the same time as another
   of its group. A class TW.away holds is another board's: it is drawn for the
   whole week's sake and changed on its own board. */
function createPlacementCard(p, { parked = false, ownTime = false, clash = false } = {}) {
  const card = document.createElement('div');
  card.className = 'tw-card';
  card.setAttribute('role', 'button');
  // One stop each for the meeting's cards (a student group each).
  const copy = (TW.cardCopies.get(p.id) || 0) + 1;
  TW.cardCopies.set(p.id, copy);
  card.dataset.focusKey = `placement:${p.id}${copy > 1 ? `@${copy}` : ''}`;
  // Another scenario owns a shared section's time and room: the server refuses
  // its move, so it does not drag (Remove still works).
  // A Shared section drawn in a programme lane (With Shared) is for reference.
  const overlay = Boolean(TW.overlayIds?.has(p.term_section_id));
  const away = TW.away.has(p.id);
  const movable = !overlay && !away && !p.is_locked && !p.shared_with_other_scenario;
  card.draggable = workspaceCanEdit() && movable;
  card.dataset.twDraggable = 'true';
  card.dataset.twMovable = String(movable);
  card.dataset.placementId = p.id;
  // The course's hue, not a fill: light mode shows the pastel, dark mode mixes
  // it into the card surface so the board is not a wall of light tiles.
  card.style.setProperty('--tw-card-hue', courseColor(p.course_key || p.course_code));
  card.dataset.courseKey = courseColorKey(p.course_key || p.course_code);
  if (p.is_locked) card.classList.add('locked');
  if (overlay || away) {
    card.classList.add('is-overlay');
    card.dataset.overlay = away ? 'away' : 'shared';
  }
  if (clash) card.classList.add('is-week-clash');

  // One teacher per section, by the shared rule (a section still to be
  // decided shows none: its meeting row may carry a stale name).
  const teacherInfo = window.TimetableSectionTeacher.teacherOf(p);
  const teacher = teacherInfo.state === 'named' ? teacherInfo.name : '';
  const courseName = compactCourseName(p.course_name);
  const showCourseName = courseName && hasDuplicateCourseCode(p.course_code);
  // Its identity; applyCardTones() puts the reason for a tone in front of it.
  card.dataset.identity = [p.course_key, courseName].filter(Boolean).join(' | ');
  card.title = card.dataset.identity;
  // Anatomy (design record §7.2, PR 3), within the ~70 px a 96 px slot leaves:
  //   head  code (never shrinks) · section (gives way first)
  //   meta  room (a short word) · teacher (only where the card is wide enough)
  //         then the marks: tone (set by applyCardTones), lock, shared.
  // Capacity is in Selection, not on the card.
  const english = globalThis.TimetableMeetingPolicy?.isEnglish(p);
  const room = placementRoomText(p);
  const lockWords = IS_AR ? 'الوقت مقفل؛ القاعة قابلة للتغيير' : 'Time locked; its room can change';
  const sharedWords = IS_AR ? 'يملكها سيناريو آخر' : 'Another scenario owns it';
  const marks = `<span class="tw-card-tone ux-tone-icon" role="img" hidden></span>`
    + (clash ? `<span class="ux-icon" data-icon="week-clash" role="img" aria-label="${esc(GROUP_WORDS.sameTime)}" title="${esc(GROUP_WORDS.sameTime)}"></span>` : '')
    + (p.is_locked ? `<span class="ux-icon" data-icon="lock" role="img" aria-label="${lockWords}" title="${lockWords}"></span>` : '')
    + (p.shared_with_other_scenario ? `<span class="ux-icon" data-icon="shared" role="img" aria-label="${sharedWords}" title="${sharedWords}"></span>` : '');
  const roomState = p.room_state === 'unassigned' && p.needs_room !== false ? 'unassigned' : '';
  const when = `${dayText(p.day, { long: true })} \u2066${p.start_time}–${p.end_time}\u2069`;
  // Parked: the day in the line's own direction and the time left to right,
  // as Selection, Issues and Move write a meeting's time.
  const whenLine = parked || ownTime
    ? `<div class="tw-card-when">${parked ? `${dayHtml(p.day)} ` : ''}<bdi dir="ltr">${esc(p.start_time)}–${esc(p.end_time)}</bdi></div>` : '';
  card.innerHTML = `
    <div class="cc"><span class="tw-card-code">${esc(p.course_code)}</span>${TW.cardsShowSection === false ? '' : `<bdi class="tw-card-section">${esc(p.section)}</bdi>`}</div>
    ${whenLine}${english ? `<div class="tw-pattern-label">${esc(TimetableMeetingPolicy.label(p, IS_AR))}</div>` : ''}
    ${showCourseName ? `<div class="tw-card-name" dir="auto">${esc(courseName)}</div>` : ''}
    <div class="ci">${room ? `<bdi class="tw-card-room"${roomState ? ` data-room-state="${roomState}"` : ''}>${esc(room)}</bdi>` : ''}${teacher ? `<bdi class="tw-card-teacher">${esc(teacher)}</bdi>` : ''}<span class="tw-card-marks">${marks}</span></div>
    ${parked ? '' : `<span class="visually-hidden">${esc(when)}</span>`}
  `;
  // Programme lanes: who sits there, under the room, when the lane holds a
  // mix (every Shared section, and a programme's section seating others).
  const laneRow = TW.gridLanes ? laneRowOf(p) : null;
  if (laneRow && laneRow.total > 0 && (laneRow.lane === SHARED_LANE || Object.keys(laneRow.mix || {}).length > 1)) {
    card.querySelector('.ci')?.after(laneMixNode(laneRow));
  }
  if (laneRow?.placed) {
    const hand = document.createElement('span');
    hand.className = 'ux-icon tw-card-hand';
    hand.dataset.icon = 'placed';
    hand.setAttribute('role', 'img');
    hand.setAttribute('aria-label', LANE_WORDS.reasons.placed());
    hand.title = LANE_WORDS.reasons.placed();
    card.querySelector('.tw-card-marks')?.append(hand);
  }
  if (overlay || away) {
    // Said in words, never by the dashed border alone.
    const tag = document.createElement('span');
    tag.className = 'tw-card-overlay';
    tag.textContent = away ? GROUP_WORDS.onBoard(boardLabel(p.board_id)) : LANE_WORDS.shared;
    card.querySelector('.cc')?.after(tag);
  }
  const cohorts = laneRow && !overlay ? TW.cohorts.get(laneRow.lane) : null;
  const inGroups = cohorts?.of.get(p.term_section_id) || [];
  if (cohorts && cohorts.groups.length > 1 && inGroups.length) {
    const tag = document.createElement('span');
    tag.className = 'tw-card-groups';
    tag.textContent = inGroups.map(LANE_WORDS.group).join(' · ');
    if (laneRow.group) {
      tag.dataset.pinned = 'true';
      tag.title = LANE_WORDS.pinnedGroup(laneRow.group);
    }
    card.querySelector('.cc')?.append(tag);
  }

  card.addEventListener('dragstart', (e) => {
    if (!workspaceCanEdit() || !movable) { e.preventDefault(); return; }
    e.dataTransfer.setData('text/plain', JSON.stringify({type:'move', placement_id: p.id}));
    e.dataTransfer.effectAllowed = 'move';
    TW.dragPlacementId = p.id;
  });
  card.addEventListener('dragend', () => { TW.dragPlacementId = null; markLaneDrop(null); });

  // A click selects the section and shows everything about it in the
  // inspector (which also opens if it was collapsed).
  card.addEventListener('click', () => {
    TW.selectedPlacementId = p.id;
    markSelection();
    document.querySelectorAll('.tw-right .tw-panel-tab').forEach(t => {
      t.classList.toggle('active', t.dataset.tab === 'selection');
    });
    renderRightPanel('selection');
    window.dispatchEvent(new CustomEvent('tw:pane-request', { detail: { pane: 'right', open: true } }));
  });
  return card;
}

/* The selected card (and its name for assistive technology), in every student
   group that has it, and an echo on the other meetings of the same course:
   where else this course sits. */
function markSelection() {
  const id = String(TW.selectedPlacementId);
  const selected = document.querySelector(`#twGrid .tw-card[data-placement-id="${id}"]`);
  const course = selected?.dataset.courseKey || null;
  document.querySelectorAll('#twGrid .tw-card').forEach(card => {
    const isSelected = card.dataset.placementId === id;
    card.classList.toggle('is-selected', isSelected);
    if (isSelected) card.setAttribute('aria-current', 'true'); else card.removeAttribute('aria-current');
    card.classList.toggle('is-same-course', Boolean(course) && !isSelected && card.dataset.courseKey === course);
  });
}

/* What the marks on the board mean: one line after the last table; the
   parking strip's item only while a table has one (6e). */
function boardLegendHtml({ parked = false } = {}) {
  const item = (swatch, words) => `<span class="ux-legend-item">${swatch}<span>${words}</span></span>`;
  const swatch = name => `<span class="ux-legend-swatch" data-swatch="${name}" aria-hidden="true"></span>`;
  const icon = (attr, value) => `<span class="${attr === 'tone' ? 'ux-tone-icon' : 'ux-icon'}" data-${attr}="${value}" aria-hidden="true"></span>`;
  return `<div class="ux-legend tw-legend" id="twLegend" role="note" aria-labelledby="twLegendTitle">`
    + `<span class="ux-legend-title" id="twLegendTitle">${IS_AR ? 'دليل الرموز' : 'Legend'}</span>`
    + item(swatch('critical') + icon('tone', 'critical'), TONE_LEAD.critical)
    + item(swatch('warning') + icon('tone', 'warning'), TONE_LEAD.warning)
    + item(icon('icon', 'lock'), IS_AR ? 'الوقت مقفل؛ القاعة قابلة للتغيير' : 'Time locked; its room can change')
    + item(icon('icon', 'shared'), IS_AR ? 'يملكها سيناريو آخر' : 'Another scenario owns it')
    + item(swatch('selected'), IS_AR ? 'الشعبة المحددة' : 'The selected section')
    + item(swatch('same'), IS_AR ? 'لقاءات المقرر نفسه الأخرى' : 'The same course’s other meetings')
    + (parked ? `<span class="ux-legend-item" id="twLegendPark">${swatch('park')}<span>${esc(PARK_WORDS.legend)}</span></span>` : '')
    // Shown by applyGridView while the text, or the programmes, dim a card
    // (the programmes' words written in place as the filter changes).
    + `<span class="ux-legend-item" id="twLegendDim" hidden>${swatch('dim')}<span>${IS_AR ? 'باهتة: خارج التصفية' : 'Dimmed: outside the filter'}</span></span>`
    + `<span class="ux-legend-item" id="twLegendDimLens" hidden>${swatch('dim')}<span class="tw-legend-words">${esc(lensLegendWords(lensNote(filterQuery())))}</span></span>`
    + `<span class="ux-legend-item">${IS_AR ? 'اللون يساعد على إيجاد المقرر' : 'Colour helps find a course'}</span>`
    // Student groups: the mark on two classes at once, and another board's class.
    + (document.querySelector('#twGrid .is-week-clash') ? String(safeHtml`<span class="ux-legend-item" id="twLegendWeekClash"><span class="ux-icon" data-icon="week-clash" aria-hidden="true"></span><span>${GROUP_WORDS.sameTime}</span></span>`) : '')
    + (TW.away.size ? String(safeHtml`<span class="ux-legend-item" id="twLegendAway"><span class="ux-legend-swatch tw-overlay-swatch" aria-hidden="true"></span><span>${GROUP_WORDS.awayLegend}</span></span>`) : '')
    // Programme lanes: what the line under a card's room says.
    + (TW.overlayIds?.size ? String(safeHtml`<span class="ux-legend-item" id="twLegendOverlay"><span class="ux-legend-swatch tw-overlay-swatch" aria-hidden="true"></span><span>${LANE_WORDS.overlayLegend}</span></span>`) : '')
    + (TW.gridLanes ? String(safeHtml`<span class="ux-legend-item" id="twLegendMix"><span class="tw-mix-dot" data-lane-tone="1" aria-hidden="true"></span><span>${LANE_WORDS.mixLegend}</span></span>`) : '')
    + `</div>`;
}

function renderUnplacedList() {
  const list = $('twSectionList');
  const search = sectionBudgetSearch();
  if (TW.unplacedSearch !== search) { TW.unplacedSearch = search; TW.unplacedVisibleLimit = 100; }
  const visibleLimit = TW.unplacedVisibleLimit || 100;
  list.innerHTML = '';

  let items = TW.unplacedSections;
  if (search) {
    items = items.filter(s =>
      (s.course_code || '').toUpperCase().includes(search) ||
      (s.course_name || '').toUpperCase().includes(search) ||
      (s.section || '').toUpperCase().includes(search)
    );
  }

  if (!items.length) {
    list.innerHTML = `<p class="tw-pane-empty">${IS_AR ? 'لا توجد شعب متاحة تطابق البحث.' : 'No available sections match the filter.'}</p>`;
    setLeftCount(0);
    return;
  }

  const unplacedGrid = listGrid('twLeftTitle', true);
  list.appendChild(unplacedGrid);
  items.slice(0, visibleLimit).forEach(s => {
    const div = listRow(unplacedGrid, `ts:${s.term_section_id}`);
    div.className = 'tw-section-item';
    div.draggable = workspaceCanEdit();
    div.dataset.twDraggable = 'true';
    const instructor = (s.meetings && s.meetings[0]) ? s.meetings[0].instructor : '';
    const meetingInfo = (s.meetings || []).map(m => `${m.day} ${m.start_time}-${m.end_time}`).join(', ');
    div.innerHTML = `
      <span class="code">${esc(s.course_code)} ${esc(s.section)}</span>
      <span class="meta ux-meta">${[instructor, s.available_capacity ? (IS_AR ? `سعة ${s.available_capacity}` : `cap ${s.available_capacity}`) : ''].filter(Boolean).map(part => `<span>${esc(part)}</span>`).join('')}</span>
      <span class="meta">${esc(meetingInfo)}</span>
    `;
    if (globalThis.TimetableMeetingPolicy?.isEnglish(s)) {
      const choose = document.createElement('button'); choose.type = 'button'; choose.className = 'tw-pattern-action'; choose.dataset.twMutation = '';
      choose.disabled = !workspaceCanEdit(); choose.textContent = IS_AR ? 'اختر النمط الأسبوعي' : 'Choose weekly pattern';
      choose.tabIndex = -1;
      div._twEnglish = () => chooseEnglishWorkspacePattern({ ...s, type: 'create', section_label: s.section });
      choose.addEventListener('click', () => div._twEnglish());
      div.appendChild(choose);
    }
    div.addEventListener('dragstart', (e) => {
      if (!workspaceCanEdit()) { e.preventDefault(); return; }
      const firstMeeting = (s.meetings && s.meetings[0]) || {};
      e.dataTransfer.setData('text/plain', JSON.stringify({
        type: 'create',
        course_code: s.course_code,
        course_key: s.course_key,
        course_number: s.course_number,
        section_label: s.section,
        term_section_id: s.term_section_id,
        default_day: firstMeeting.day || '',
        default_start: firstMeeting.start_time || '',
        default_end: firstMeeting.end_time || '',
        default_room: firstMeeting.room || '',
      }));
      e.dataTransfer.effectAllowed = 'copy';
    });
  });
  if (items.length > visibleLimit) {
    const more = document.createElement('button');
    more.type = 'button'; more.className = 'btn btn-sm btn-neutral tw-show-more';
    more.textContent = IS_AR ? `عرض المزيد (${visibleLimit}/${items.length})` : `Show more (${visibleLimit}/${items.length})`;
    more.addEventListener('click', () => {
      // The keyboard goes on at the first row it had not seen.
      listNav?.active(`ts:${items[visibleLimit].term_section_id}`, { focus: true });
      TW.unplacedVisibleLimit = visibleLimit + 100;
      renderUnplacedList();
      listNav?.element()?.focus({ preventScroll: true });
    });
    list.appendChild(more);
  }
  listNav?.refresh();
  setLeftCount(items.length);
}

/* The left pane's count: what is still to be placed. Shown in its header and
   on its collapsed rail, so a hidden list never hides unfinished work. */
function setLeftCount(count) {
  const text = Number.isFinite(count) && count > 0 ? count.toLocaleString('en-US') : '';
  if ($('twLeftCount')) $('twLeftCount').textContent = text;
  if ($('twLeftRailCount')) $('twLeftRailCount').textContent = text;
}

/* Fixed English patterns are chosen as one section action. */
async function chooseEnglishWorkspacePattern(payload) {
  if (!workspaceCanEdit() || TW.englishPicker) return null;
  const policy = globalThis.TimetableMeetingPolicy;
  const placement = payload.type === 'move' ? TW.placements.find(row => row.id === payload.placement_id) : null;
  const source = placement || payload;
  if (isOverlayPlacement(placement)) { notify.warning(REFUSAL.overlay); return null; }
  if (!policy?.isEnglish(source)) return null;
  const scenarioId = TW.scenarioId, boardId = TW.boardId;
  // M on a card (5e): the keyboard comes back to the board after the chooser.
  const fromBoard = Boolean(placement) && $('twGrid').contains(document.activeElement);
  TW.englishPicker = true;
  try {
    const bundle = placement ? TW.placements.filter(row => row.term_section_id === placement.term_section_id) : [];
    if (bundle.some(row => row.is_locked)) { notify.warning(IS_AR ? 'افتح قفل الشعبة قبل تغيير النمط.' : 'Unlock the section before changing its pattern.'); return null; }
    const choices = placement
      ? await twFetch(`/ops/tw/placements/${placement.id}/slot-candidates/`)
      : await twFetch(`/ops/tw/boards/${boardId}/planned-slot-candidates/?${new URLSearchParams({ course_code: source.course_code, course_key: source.course_key || source.course_code, section_label: source.section_label || 'S1' })}`);
    if (!choices) return null;
    const current = choices.section_policy?.current_pattern_id || policy.identify(bundle);
    if (placement && !current) { notify.warning(IS_AR ? 'هذا الجدول المحفوظ لا يستخدم نمط الإنجليزية الجديد.' : 'This saved section does not use the new English pattern.'); return null; }
    const selected = await policy.choose(source.course_code, { arabic: IS_AR, candidates: choices.candidates || [], currentPatternId: current });
    // The chooser gives the keyboard back to the node it was opened from;
    // a card the board drew again meanwhile is no longer there, and the
    // board's own stop takes it (D16b).
    const active = document.activeElement;
    if (fromBoard && (!active || active === document.body || !active.isConnected)) boardNav?.restore();
    if (!selected || TW.scenarioId !== scenarioId || TW.boardId !== boardId || !workspaceCanEdit()) return null;
    if (selected.pattern_id === current) return null;
    const token = beginWorkspaceOperation(placement ? 'switch-pattern' : 'create-pattern');
    if (!token) return null;
    try {
      const path = placement ? `/ops/tw/placements/${placement.id}/switch-pattern/`
        : `/ops/tw/placements/${payload.type === 'create' ? 'create' : 'create-planned'}/`;
      const body = placement ? { pattern_id: selected.pattern_id } : {
        board_id: boardId, term_section_id: payload.term_section_id, course_code: source.course_code,
        course_key: source.course_key || source.course_code, course_name: source.course_name || source.course_code,
        section_label: source.section_label, capacity: source.max_per_section || 40, pattern_id: selected.pattern_id,
        meetings: selected.meetings.map(row => ({ ...row, room: payload.default_room || '' })),
      };
      // A refusal is twFetch's toast; a label placed meanwhile (B1) also has
      // the list read again, so it names the next free label.
      let refused = '';
      const data = await twFetch(path, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body), _workspaceToken: token,
        _onError: answer => { refused = answer?.error?.code || ''; return false; } });
      if (!data || data.ok === false) {
        if (refused === 'SECTION_LABEL_IN_USE' && TW.scenarioId === scenarioId) loadBudget();
        return null;
      }
      const rows = data.placements || [data.placement].filter(Boolean);
      if (placement) TW.undoStack.push({ type: 'pattern', placement_id: placement.id,
        old_pattern_id: data.before_section_policy?.current_pattern_id || current, new_pattern_id: selected.pattern_id,
        before_placements: policy.snapshot(data.before_placements || bundle), placements: policy.snapshot(rows) });
      else TW.undoStack.push({ type: 'create', placement_id: data.placement.id, board_id: boardId,
        term_section_id: data.placement.term_section_id, day: rows[0].day, start_time: rows[0].start_time,
        end_time: rows[0].end_time, room: rows[0].room || '', meetings: policy.snapshot(rows) });
      TW.redoStack = []; notifyInstructorClashBackstop(data);
      // The switch recreates the section's rows: the board's stop goes to
      // the new row of the meeting's day on this board (the keyboard with
      // it, when it was on the old card).
      if (placement) {
        const here = rows.filter(row => String(row.board_id ?? boardId) === String(boardId));
        const next = here.find(row => row.day === placement.day) || here[0] || rows[0];
        if (next?.id != null) boardNav?.active(`placement:${next.id}`);
      }
      await selectBoard(boardId); updateUndoRedoButtons();
      notify.success(IS_AR ? 'تم حفظ نمط الشعبة كاملاً.' : 'Full section pattern saved.');
      return data;
    } finally { finishWorkspaceOperation(token); }
  } finally { TW.englishPicker = false; }
}

/* ── Drag & Drop ── */
function onDragOver(e) {
  if (!workspaceCanEdit()) return;
  e.preventDefault();
  e.currentTarget.classList.add('drop-valid');
}

function onDragLeave(e) {
  e.currentTarget.classList.remove('drop-valid', 'drop-warning', 'drop-critical');
}

// See page-timetable-workspace-split.js for the rationale: `validation` is
// board-scoped and free-text-instructor keyed, so a cross-board instructor
// double-booking is invisible to it. Scoped to the section just touched.
function notifyInstructorClashBackstop(data) {
  const words = instructorBackstopWords(data);
  if (words) notify.warning(words);
}
function instructorBackstopWords(data) {
  const b = (data && data.instructor_clash_backstop) || {};
  if (!b.checked) return '';
  const rows = b.involving_this_section || [];
  if (!rows.length) return '';
  return IS_AR
    ? `تعارض للمحاضر: ${rows.length} حصة متداخلة عبر اللوحات`
    : `Instructor double-booked — ${rows.length} overlapping session(s) across boards`;
}

/* ── After an edit (design record §7.3.2 D, 5e) ──
   What a move left behind, read from the board's one issue model once the
   board has been read again (selectBoard), so the report says what the card's
   ring and Issues say: the edit's words, then the worst lead and the kinds of
   every fresh critical or warning row about these placements (a row from a
   check older than the edit is not counted; info never is). Drag and the
   Move dialog share it. A dialog's report goes where dialogSay puts words —
   the alert line of the helper dialog open by then, named when that dialog
   is about another meeting — and the instructor backstop with it (a toast
   behind a modal is never seen); otherwise each is a toast, as before. */
function editReport(verbWords, ids, hint = '') {
  const wanted = (ids || []).map(String);
  const rows = buildBoardIssues().rows.filter(row => !row.pending && !row.quiet && row.tone !== 'info' && row.tone !== 'registration' && row.ids.some(id => wanted.includes(id)));
  const worst = rows.some(row => row.tone === 'critical') ? 'critical' : rows.length ? 'warning' : '';
  let text = verbWords;
  if (worst) text += ` · ${TONE_LEAD[worst]}: ${[...new Set(rows.map(row => row.kind))].map(issueKindLabel).join(', ')}`;
  // A room hint only beside a room problem this report names.
  if (hint && rows.some(row => String(row.kind).startsWith('room'))) text += ` · ${hint}`;
  return { text, tone: worst ? 'warning' : 'success' };
}
function reportEdit(verbWords, ids, { dialog = null, about = null, hint = '', data = null } = {}) {
  const said = editReport(verbWords, ids, hint);
  const backstop = instructorBackstopWords(data);
  if (dialog && sayingDialog(dialog, said.text)) {
    dialogSay(dialog, backstop ? `${said.text} · ${backstop}` : said.text, backstop ? 'warning' : said.tone, about);
    return;
  }
  notify[said.tone](said.text);
  if (backstop) notify.warning(backstop);
}
/* "Moved to Monday 13:00–14:15." — the time isolated (plain text). */
function movedWords(day, start, end) {
  const name = (IS_AR ? DAY_LABELS : DAY_NAMES_EN)[DAYS.indexOf(String(day || '').toUpperCase())] || day || '';
  return IS_AR ? `نُقلت إلى ${name} ${isolatedText(`${start}–${end}`)}.` : `Moved to ${name} ${isolatedText(`${start}–${end}`)}.`;
}

/* One move of one meeting, for drag and the Move dialog alike: the body is
   exactly {day, start_time, end_time} (no room: the meeting keeps its room),
   and a saved move is undone by the same entry whichever sent it, holding
   the raw times the board had before. With a dialog the failure is its own
   {code} (dialogWrite: nothing toasted); without one twFetch says it, as a
   drop always did. */
async function commitPlacementMove(id, { day, start_time, end_time }, { dialog = null } = {}) {
  const before = TW.placements.find(row => row.id === id);
  const url = `/ops/tw/placements/${id}/move/`;
  const body = { day, start_time, end_time };
  let result;
  if (dialog) result = await dialogWrite(dialog, url, body);
  else {
    const data = await twFetch(url, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) });
    result = data ? { data } : { code: 'FAILED' };
  }
  if (result.code) return result;
  TW.undoStack.push({ type: 'move', placement_id: id,
    old_day: before ? before.day : '', old_start: before ? before.start_time : '', old_end: before ? before.end_time : '',
    new_day: day, new_start: start_time, new_end: end_time });
  TW.redoStack = [];
  return result;
}

/* "Placed AI222 S2." — the course and the label isolated (plain text). */
function placedWords(code, label) {
  return IS_AR ? `وُضعت ${isolatedText(code)} ${isolatedText(label)}.` : `Placed ${isolatedText(code)} ${isolatedText(label)}.`;
}
/* The body of a planned section's create: the course (code, key and name),
   the label, the seats and every meeting as {day, start_time, end_time}. */
function plannedCreateBody(request, boardId, label, meetings) {
  return {
    board_id: boardId, course_code: request.course_code, course_key: request.course_key, course_name: request.course_name,
    section_label: label, capacity: request.capacity,
    meetings: meetings.map(({ day, start, end }) => ({ day, start_time: start, end_time: end })),
  };
}
/* One create of a planned section (5f), for the Place dialog and a drop
   alike: one body (plannedCreateBody), and one undo entry, `section_create`,
   holding the ids the server made, the body sent and the meetings as the
   server stored them (raw days and times), so Undo removes every meeting
   and Redo creates them all again (D23). With a dialog every failure is its
   own {code, status} (dialogWrite: nothing toasted); without one the
   server's "complete pattern" refusal is the caller's to say (a drop then
   opens Place…), and any other is twFetch's toast, as a drop always did;
   either way the refusal's code is the answer's {code} (a label already
   placed: the drop reads the budget again, B1). */
async function commitPlannedCreate(body, { dialog = null } = {}) {
  const url = '/ops/tw/placements/create-planned/';
  let result;
  if (dialog) result = await dialogWrite(dialog, url, body);
  else {
    let code = '';
    const data = await twFetch(url, {
      method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body),
      _onError: answer => {
        code = answer?.error?.code || '';
        return code === 'FULL_SECTION_PATTERN_REQUIRED';
      },
    });
    result = data ? { data } : { code: code || 'FAILED' };
  }
  if (result.code) return result;
  const rows = result.data.placements?.length ? result.data.placements : [result.data.placement].filter(Boolean);
  TW.undoStack.push({ type: 'section_create', placement_ids: rows.map(row => row.id), board_id: body.board_id, payload: body,
    meetings: globalThis.TimetableMeetingPolicy.snapshot(rows) });
  TW.redoStack = [];
  return { ...result, rows };
}

/* The column of a cell under the pointer: its own, or in a cell over several
   (a student group's English class) the one the card was dropped on. */
function droppedColumn(e, cell) {
  const own = { start: cell.dataset.start, end: cell.dataset.end };
  if (!cell.dataset.parts) return own;
  const parts = JSON.parse(cell.dataset.parts);
  const box = cell.getBoundingClientRect();
  const across = box.width ? (e.clientX - box.left) / box.width : 0;
  const at = getComputedStyle(cell).direction === 'rtl' ? 1 - across : across;
  const [start, end] = parts[Math.min(parts.length - 1, Math.max(0, Math.floor(at * parts.length)))];
  return { start, end };
}
/* What a drop on a student group's week means for a class of this length: its
   columns are the lectures', so a lab goes to the lab time drawn there. Several
   when more than one is: its own time first, then the nearest. An evening window
   is for online classes: only one already in a window may take it
   (offeredColumns), so there is none when the column holds nothing else. */
function weekDropTimes(column, start, end) {
  const [from, to] = [timeMinutes(start), timeMinutes(end)];
  if (from == null || to == null || to - from <= 80) return [column];
  const slots = scenarioLectureSlots();
  const labs = scenarioLabSlots().filter(slot => !slot.policy_only);
  const drawn = window.TimetableGroupWeek.labTimes(slots, labs, slots.findIndex(slot => slot.start === column.start && slot.end === column.end));
  const offered = window.TimetableSlotConfig.offeredColumns(labs, start);
  const own = slot => Number(timeMinutes(slot.start) === from);
  return drawn.length ? drawn.filter(slot => offered.includes(slot)).sort((a, b) => own(b) - own(a)) : [column];
}
async function onDrop(e) {
  e.preventDefault();
  if (!workspaceCanEdit()) return;
  const boardAtStart = TW.boardId;
  const scenarioAtStart = TW.scenarioId;
  const cell = e.currentTarget;
  cell.classList.remove('drop-valid', 'drop-warning', 'drop-critical');

  let payload;
  try { payload = JSON.parse(e.dataTransfer.getData('text/plain')); } catch { return; }

  const day = cell.dataset.day;
  let { start: startTime, end: endTime } = droppedColumn(e, cell);
  const source = payload.type === 'move' ? TW.placements.find(row => row.id === payload.placement_id) : payload;
  if (globalThis.TimetableMeetingPolicy?.isEnglish(source)) {
    await chooseEnglishWorkspacePattern(payload);
    return;
  }
  const onWeek = cell.closest('[role="grid"]')?.dataset.kind === 'week';
  if (onWeek && source && payload.type !== 'create_planned') {
    // Let go in the column it is drawn in, or on its own time: nothing to move.
    const here = payload.type === 'move' && dayKey(source.day) === day;
    const slots = scenarioLectureSlots();
    const drawn = here ? slots[window.TimetableGroupWeek.column(slots, source.start_time, source.end_time)] : null;
    if (drawn && drawn.start === startTime && drawn.end === endTime) return;
    const times = weekDropTimes({ start: startTime, end: endTime }, source.start_time || source.default_start, source.end_time || source.default_end);
    if (!times.length) { notify.warning(GROUP_WORDS.eveningOnly); return; }
    if (here && times.some(time => hhmm(time.start) === hhmm(source.start_time) && hhmm(time.end) === hhmm(source.end_time))) return;
    if (payload.type === 'move' && times.length > 1) {
      openMoveDialog(source, { origin: cardStop(source.id), prefer: times.map(time => `${day}|${time.start}`) });
      return;
    }
    ({ start: startTime, end: endTime } = times[0]);
  }

  if (payload.type === 'create_planned') {
    // A planned section is created with its whole weekly pattern
    // (create_planned_section_placements refuses less). A course that meets
    // more than once a week opens Place… on the dropped time (5f, D22c):
    // the patterns that include it, nothing sent. One that meets once is
    // placed here, through the dialog's own commit and report; the server's
    // "complete pattern" refusal (an older budget row) opens Place… the
    // same way, the budget read again.
    const request = placeRequestOf(payload);
    const place = () => openPlaceDialog(request, {
      origin: `place:${request.course_key}|${request.section_label}`, includes: { day, start: startTime, end: endTime },
    });
    // On a group's week too: its columns do not say how long the class is.
    if (request.required > 1 || onWeek) {
      place();
      return;
    }
    const created = await commitPlannedCreate(plannedCreateBody(request, boardAtStart, request.section_label, [{ day, start: startTime, end: endTime }]));
    if (created.code === 'FULL_SECTION_PATTERN_REQUIRED') {
      loadBudget();
      place();
      return;
    }
    // The label was placed meanwhile (another tab, split view): twFetch said
    // so, with the free label; the list names it once the budget is read again.
    if (created.code === 'SECTION_LABEL_IN_USE' && TW.scenarioId === scenarioAtStart) {
      loadBudget();
      return;
    }
    if (created.code || TW.scenarioId !== scenarioAtStart) return;
    await selectBoard(TW.boardId);
    updateUndoRedoButtons();
    reportEdit(placedWords(request.course_code, request.section_label), created.rows.map(row => row.id), { data: created.data });
    return;
  } else if (payload.type === 'create') {
    // A refusal is twFetch's toast. Another section of the course holding
    // this section's label (B1) also has the list read again, as a planned
    // drop does, so it shows the labels as they are now.
    let refused = '';
    const data = await twFetch('/ops/tw/placements/create/', {
      method: 'POST',
      headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({
        board_id: boardAtStart,
        term_section_id: payload.term_section_id,
        day: day,
        start_time: startTime,
        end_time: endTime,
        room: payload.default_room || '',
      }),
      _onError: answer => { refused = answer?.error?.code || ''; return false; },
    });
    if (!data) {
      if (refused === 'SECTION_LABEL_IN_USE' && TW.scenarioId === scenarioAtStart) loadBudget();
      return;
    }
    TW.undoStack.push({ type: 'create', placement_id: data.placement.id,
      board_id: boardAtStart, term_section_id: payload.term_section_id,
      day: day, start_time: startTime, end_time: endTime, room: payload.default_room || '' });
    TW.redoStack = [];
    // Its report reads the board's issue model, as every placement's does (D24).
    if (TW.scenarioId !== scenarioAtStart) return;
    await selectBoard(TW.boardId);
    updateUndoRedoButtons();
    reportEdit(placedWords(payload.course_code, payload.section_label), [data.placement.id], { data });
    return;
  } else if (payload.type === 'move') {
    // One write and one report for every move of a meeting (5e): one body,
    // one undo shape, and a report read from the board once it has been
    // read again.
    const moved = await commitPlacementMove(payload.placement_id, { day, start_time: startTime, end_time: endTime });
    if (moved.code || TW.scenarioId !== scenarioAtStart) return;
    await selectBoard(TW.boardId);
    updateUndoRedoButtons();
    reportEdit(movedWords(day, startTime, endTime), [payload.placement_id], { data: moved.data });
    return;
  }

  // Refresh board
  if (TW.scenarioId !== scenarioAtStart) return;
  await selectBoard(TW.boardId);
  updateUndoRedoButtons();
}

/* ── Undo / Redo ── */
function updateUndoRedoButtons() {
  syncWorkspaceControls();
}

/* History retains the original action in both stacks. Recreated rows receive
 * their new ID without losing the board/section/time data for another cycle. */
async function applyHistoryAction(action, undo, token, refused = () => {}) {
  // A refusal is twFetch's toast (in the page's words for a rule it knows,
  // B1); `refused` hears its code, so the caller can read again what it names.
  const post = body => ({ method: 'POST', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body), _workspaceToken: token,
    _onError: answer => { refused(answer?.error?.code || ''); return false; } });
  if (action.type === 'pattern') {
    return twFetch(`/ops/tw/placements/${action.placement_id}/switch-pattern/`, post({
      pattern_id: undo ? action.old_pattern_id : action.new_pattern_id,
      placements: undo ? action.before_placements : action.placements,
    }));
  }
  if (action.type === 'move') {
    const prefix = undo ? 'old' : 'new';
    return twFetch(`/ops/tw/placements/${action.placement_id}/move/`, post({
      day: action[`${prefix}_day`], start_time: action[`${prefix}_start`], end_time: action[`${prefix}_end`],
    }));
  }
  // A planned section's create (5f): undone meeting by meeting, last first;
  // redone by creating it again with every meeting (the ids remapped).
  if (action.type === 'section_create') {
    if (undo) return undoSectionCreate(action, post);
    return twFetch('/ops/tw/placements/create-planned/', post({ ...action.payload,
      meetings: (action.meetings || []).map(({ day, start_time, end_time }) => ({ day, start_time, end_time })) }));
  }
  // A room change goes back and forth by its room alone: no time is ever
  // sent, so it stays room-only and a time lock holds.
  if (action.type === 'room') {
    return twFetch(`/ops/tw/placements/${action.placement_id}/move/`, post({ room: undo ? action.old_room : action.new_room }));
  }
  // A lane put by hand (display only): back and forth by its lane alone;
  // the data version stays, so nothing is read again.
  // Groups by hand: back to each section's group before (a Reset had
  // several), or again to the one group; one call, all or none.
  if (action.type === 'group') {
    const targets = action.changes.map(change => [change.term_section_id, undo ? change.before : change.after]);
    const answer = await twFetch('/ops/tw/section-group/', { ...post({ board_id: action.board_id,
      assignments: targets.map(([term_section_id, group]) => ({ term_section_id, group })) }), _changed: () => false });
    return answer && answer.ok !== false ? { ...answer, targets } : answer;
  }
  // Max students for one section: back and forth by its number alone (null =
  // the course's own); a real edit, so the board and its quality are read again.
  if (action.type === 'capacity') {
    return twFetch('/ops/tw/section-capacity/', post({ term_section_id: action.term_section_id,
      max_students: undo ? action.old_value : action.new_value }));
  }
  if (action.type === 'lane') {
    const answer = await twFetch('/ops/tw/section-lane/', { ...post({ board_id: action.board_id,
      term_section_id: action.term_section_id, lane: undo ? action.old_lane : action.new_lane }), _changed: () => false });
    // Undo also gives back the group pin the move cleared.
    if (!answer || answer.ok === false || !undo || !action.old_group) return answer;
    const pinned = await twFetch('/ops/tw/section-group/', { ...post({ board_id: action.board_id,
      assignments: [{ term_section_id: action.term_section_id, group: action.old_group }] }), _changed: () => false });
    return pinned && pinned.ok !== false ? { ...answer, group: action.old_group } : pinned;
  }
  if (!['create', 'remove'].includes(action.type)) return null;
  const recreate = (action.type === 'create') !== undo;
  return recreate
    ? twFetch('/ops/tw/placements/create/', post({ board_id: action.board_id,
      term_section_id: action.term_section_id, day: action.day, start_time: action.start_time,
      end_time: action.end_time, room: action.room || '', ...(action.meetings ? { meetings: action.meetings } : {}) }))
    : twFetch(`/ops/tw/placements/${action.placement_id}/remove/`, post({}));
}
/* Undo of a section's create (D23): each meeting removed, the last made
   first; a meeting a removal already took with it (a policy bundle answers
   every meeting it removed) is skipped. A removal refused stops there: the
   entry keeps the meetings not yet removed, and the answer is {partial}
   when some went (the board is then read again), else null. */
async function undoSectionCreate(action, post) {
  const ids = [...(action.placement_ids || [])];
  const gone = new Set();
  for (const id of [...ids].reverse()) {
    if (gone.has(String(id))) continue;
    const data = await twFetch(`/ops/tw/placements/${id}/remove/`, post({}));
    if (!data || data.ok === false) {
      action.placement_ids = ids.filter(left => !gone.has(String(left)));
      return gone.size ? { ok: false, partial: true } : null;
    }
    gone.add(String(id));
    (data.removed_placements || []).forEach(row => gone.add(String(row.id)));
  }
  return { ok: true };
}
async function runHistoryAction(undo) {
  if (!workspaceCanEdit()) return;
  const from = undo ? TW.undoStack : TW.redoStack;
  const to = undo ? TW.redoStack : TW.undoStack;
  const action = from.at(-1);
  if (!action) return;
  const token = beginWorkspaceOperation(undo ? 'undo' : 'redo');
  if (!token) return;
  try {
    let refusal = '';
    const data = await applyHistoryAction(action, undo, token, code => { refusal = code; });
    if (!data || data.ok === false || TW.scenarioId !== token.scenarioId) {
      // Part of a section's create undone: the entry stays with what is
      // left, and the board shows what went (D23).
      if (data?.partial && TW.scenarioId === token.scenarioId) await selectBoard(TW.boardId);
      // A section put back (Redo of a create, Undo of a Remove) whose label
      // another section took meanwhile (B1): the entry stays, and the list
      // names the labels as they are now.
      else if (refusal === 'SECTION_LABEL_IN_USE' && TW.scenarioId === token.scenarioId) loadBudget();
      return;
    }
    from.pop();
    if (action.meetings && data.placements) globalThis.TimetableMeetingPolicy?.remapHistory([action, ...TW.undoStack, ...TW.redoStack], action.meetings, data.placements);
    to.push(action.type === 'section_create' ? action : { ...action, placement_id: data.placement?.id || action.placement_id });
    if (action.type === 'lane') afterLaneSaved(action.board_id, action.term_section_id, data.lane, action.what, { group: data.group || null });
    else if (action.type === 'group') afterGroupSaved(action.board_id, data.targets, action.what, { reset: action.reset });
    else if (action.type === 'capacity') await readBoardAfterCapacity();
    else await selectBoard(TW.boardId);
  } finally {
    finishWorkspaceOperation(token);
  }
}
$('twUndo').addEventListener('click', () => runHistoryAction(true));
$('twRedo').addEventListener('click', () => runHistoryAction(false));

// A card dragged onto a lane heading goes into that lane (display only).
const laneDropHead = event => (TW.dragPlacementId == null ? null : event.target.closest?.('#twGrid [data-lane-drop]'));
$('twGrid').addEventListener('dragover', event => {
  const head = laneDropHead(event);
  if (!head) return;
  event.preventDefault();
  if (event.dataTransfer) event.dataTransfer.dropEffect = 'move';
  markLaneDrop(head);
});
$('twGrid').addEventListener('dragleave', event => {
  const head = laneDropHead(event);
  if (head && !head.contains(event.relatedTarget)) markLaneDrop(null);
});
$('twGrid').addEventListener('drop', event => {
  const head = laneDropHead(event);
  if (!head) return;
  event.preventDefault();
  const p = TW.placements.find(row => row.id === TW.dragPlacementId);
  TW.dragPlacementId = null;
  markLaneDrop(null);
  if (!p || laneRowOf(p)?.lane === head.dataset.laneDrop) return;
  const refusal = cardActionRefusal('lane', p);
  if (refusal) notify.warning(refusal.text);
  else setSectionLane(p, head.dataset.laneDrop);
});
// A drag that does not start from a board card (a planned section from the
// list) never carries a card left by a drag whose end was not seen (its
// card drawn again mid-drag).
document.addEventListener('dragstart', event => {
  if (event.target.closest?.('#twGrid .tw-card')) return;
  TW.dragPlacementId = null;
  markLaneDrop(null);
}, true);
$('twLaneBody')?.addEventListener('change', syncLaneCommit);
$('twGroupBody')?.addEventListener('change', syncGroupCommit);
$('twGroupForm')?.addEventListener('submit', async event => {
  event.preventDefault();
  const choice = document.querySelector('#twGroupBody input[name="twGroupChoice"]:checked');
  const p = TW.placements.find(row => row.id === GROUP_MOVE.placementId);
  if (!choice || !p || $('twGroupCommit').disabled) return;
  if (await setSectionGroups([[p.term_section_id, choice.value ? Number(choice.value) : null]], `\u2066${p.course_code} ${p.section}\u2069`)) {
    window.UXControls.dialog.close($('twGroupDialog'), 'done');
  } else {
    const alert = $('twGroupAlert');
    alert.textContent = LANE_WORDS.groupSaveFailed;
    alert.hidden = false;
  }
});
// A card dragged onto a group's chip goes into that group (display only).
const groupDropChip = event => {
  if (TW.dragPlacementId == null) return null;
  const chip = event.target.closest?.('#twLaneBar [data-group-pick]');
  const p = TW.placements.find(row => row.id === TW.dragPlacementId);
  return chip && Number(chip.dataset.groupPick) > 0 && p && laneRowOf(p)?.lane === TW.laneFocus ? chip : null;
};
$('twLaneBar')?.addEventListener('dragover', event => {
  const chip = groupDropChip(event);
  if (!chip) return;
  event.preventDefault();
  if (event.dataTransfer) event.dataTransfer.dropEffect = 'move';
  markGroupDrop(chip);
});
$('twLaneBar')?.addEventListener('dragleave', event => {
  const chip = groupDropChip(event);
  if (chip && !chip.contains(event.relatedTarget)) markGroupDrop(null);
});
$('twLaneBar')?.addEventListener('drop', event => {
  const chip = groupDropChip(event);
  if (!chip) return;
  event.preventDefault();
  const p = TW.placements.find(row => row.id === TW.dragPlacementId);
  TW.dragPlacementId = null;
  markGroupDrop(null);
  const number = Number(chip.dataset.groupPick);
  if ((laneRowOf(p)?.group || null) === number) return;
  const refusal = cardActionRefusal('group', p);
  if (refusal) notify.warning(refusal.text);
  else setSectionGroups([[p.term_section_id, number]], `\u2066${p.course_code} ${p.section}\u2069`);
});
/* ── Max students for ONE section (a real engine input: seating puts at most
   this many students in it). Selection's row and #twCapacityDialog. ── */
const CAP_WORDS = IS_AR ? {
  label: 'الحد الأقصى للطلاب',
  course: 'افتراضي المقرر',
  section: 'محدد لهذه الشعبة',
  change: 'تغيير…',
  registrarCapacity: 'سعة التسجيل',
  notOwned: 'شعبة من جدول المسجّل: لا يُضبط حدها هنا',
  shared: 'شعبة يستخدمها جدول آخر أيضاً: لا يُضبط حدها',
  title: what => `الحد الأقصى للطلاب · ${what}`,
  useDefault: number => `استخدم افتراضي المقرر (${number})`,
  invalid: 'أدخل عدداً صحيحاً من 1 إلى 500.',
  saveFailed: 'تعذّر حفظ العدد؛ بقي كما كان.',
  saved: (what, number) => `${what}: الحد الأقصى ${number} طالباً`,
  backToCourse: (what, number) => `${what}: عاد إلى افتراضي المقرر (${number})`,
} : {
  label: 'Max students',
  course: 'course default',
  section: 'set for this section',
  change: 'Change…',
  registrarCapacity: 'Registrar capacity',
  notOwned: "Registrar's section: its limit is not set here",
  shared: "Another timetable also uses this section: its limit can't be set",
  title: what => `Max students · ${what}`,
  useDefault: number => `Use the course default (${number})`,
  invalid: 'Enter a whole number from 1 to 500.',
  saveFailed: 'The number could not be saved; it stays as it was.',
  saved: (what, number) => `${what}: max ${number} students`,
  backToCourse: (what, number) => `${what}: back to the course default (${number})`,
};
// The server's refusals, said inside the dialog (a toast sits behind a modal).
const CAP_REFUSALS = {
  INVALID_MAX_STUDENTS: CAP_WORDS.invalid,
  SECTION_NOT_SCENARIO_OWNED: CAP_WORDS.notOwned,
  SCENARIO_PUBLISHED: REFUSAL.published,
  PLACEMENT_EXTERNALLY_OWNED: REFUSAL.external,
  SCENARIO_BUSY: REFUSAL.busy,
};
const CAP = { placementId: null };
const hasCapacity = p => Number.isInteger(p?.max_students) && Number.isInteger(p?.course_max_students);
/* Selection's row: the number seating uses, where it comes from, Change…. */
// One seat limit: where the board's scenario owns the section it is "Max
// students" (and the old budget "Capacity" row is not drawn); a registrar-owned
// or shared section keeps the old row, relabelled, and cannot be changed here.
const capacityEditable = p => hasCapacity(p) && p.max_students_editable !== false;
function capacityFieldHtml(p) {
  if (!hasCapacity(p)) return '';
  const source = p.max_students_source === 'section' ? CAP_WORDS.section : CAP_WORDS.course;
  if (!capacityEditable(p)) {
    return safeHtml`<dl class="tw-sel-fields tw-sel-cap"><div class="tw-sel-field tw-sel-field-stack" data-tw-capacity><dt>${CAP_WORDS.label}</dt><dd><span class="tw-sel-cap-n tnum">${p.max_students}</span> <span class="tw-sel-hint">${source}</span><span class="tw-sel-hint tw-sel-cap-note" data-tw-capacity-note>${p.max_students_lock === 'shared' ? CAP_WORDS.shared : CAP_WORDS.notOwned}</span></dd></div></dl>`;
  }
  return safeHtml`<dl class="tw-sel-fields tw-sel-cap"><div class="tw-sel-field tw-sel-field-stack" data-tw-capacity><dt>${CAP_WORDS.label}</dt><dd><span class="tw-sel-cap-n tnum">${p.max_students}</span> <span class="tw-sel-hint">${source}</span><span class="tw-sel-lane-act"><button type="button" class="btn btn-sm btn-neutral" data-tw-action="capacity" data-tw-mutation data-placement-id="${p.id}" data-focus-key="capacity">${CAP_WORDS.change}</button></span></dd></div></dl>`;
}
// Arabic-Indic digits are digits too; anything but 1..500 is not a number here.
function parseCapacity(text) {
  const plain = String(text || '').trim().replace(/[\u0660-\u0669]/g, ch => String(ch.charCodeAt(0) - 0x660));
  if (!/^\d{1,3}$/.test(plain)) return null;
  const number = Number(plain);
  return number >= 1 && number <= 500 ? number : null;
}
const capacityOwn = p => (p.max_students_source === 'section' ? p.max_students : null);
function syncCapacityDialog() {
  const input = $('twCapacityInput');
  const useCourse = $('twCapacityDefault').checked;
  input.disabled = useCourse;
  // The typed number is kept while the course default shows, and comes back.
  if (useCourse) {
    const p = TW.placements.find(row => row.id === CAP.placementId);
    if (p) {
      if (CAP.typed == null) CAP.typed = input.value;
      input.value = String(p.course_max_students);
    }
  } else if (CAP.typed != null) {
    input.value = CAP.typed;
    CAP.typed = null;
  }
}
function capacitySay(text) {
  const alert = $('twCapacityAlert');
  alert.textContent = text;
  alert.hidden = !text;
  if (text) $('twCapacityInput').setAttribute('aria-invalid', 'true'); else $('twCapacityInput').removeAttribute('aria-invalid');
}
function openCapacityDialog(p, { origin = '' } = {}) {
  const refusal = cardActionRefusal('capacity', p);
  if (refusal) {
    notify.warning(refusal.text);
    return false;
  }
  const dialog = $('twCapacityDialog');
  if (!dialog || !window.UXControls?.dialog || anyDialogOpen() || !hasCapacity(p)) return false;
  CAP.placementId = p.id;
  setText($('twCapacityTitle'), CAP_WORDS.title(`\u2066${p.course_code} ${p.section}\u2069`));
  setText($('twCapacityDefaultText'), CAP_WORDS.useDefault(p.course_max_students));
  CAP.typed = null;
  $('twCapacityInput').value = String(p.max_students);
  $('twCapacityDefault').checked = p.max_students_source !== 'section';
  syncCapacityDialog();
  capacitySay('');
  return window.UXControls.dialog.open(dialog, {
    initialFocus: () => ($('twCapacityDefault').checked ? $('twCapacityDefault') : $('twCapacityInput')),
    returnFocus: () => resolveOrigin(origin),
  });
}
/* Save a section's number (null = the course's own). {} when saved, else
   {code}: the server's refusal, or 'failed'. The board and its quality are
   read again after a change, like any real edit. */
async function setSectionCapacity(p, value) {
  const token = beginWorkspaceOperation('capacity');
  if (!token) return { code: 'busy' };
  let failure = '';
  let data = null;
  try {
    data = await twFetch('/ops/tw/section-capacity/', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ term_section_id: p.term_section_id, max_students: value }),
      _workspaceToken: token, _changed: body => Boolean(body?.changed),
      _onError: body => { failure = body?.error?.code || 'failed'; return true; },
    });
    if (!data || data.ok === false) return { code: failure || 'failed' };
    if (TW.scenarioId !== token.scenarioId) return {};
    if (data.changed) {
      TW.undoStack.push({ type: 'capacity', term_section_id: p.term_section_id, old_value: capacityOwn(p), new_value: data.max_students_source === 'section' ? data.max_students : null });
      TW.redoStack = [];
    }
  } finally {
    finishWorkspaceOperation(token);
  }
  const what = `\u2066${p.course_code} ${p.section}\u2069`;
  if (data.changed) {
    TW.placements.forEach(row => {
      if (row.term_section_id === p.term_section_id) Object.assign(row, { max_students: data.max_students, max_students_source: data.max_students_source, course_max_students: data.course_max_students });
    });
    const text = data.max_students_source === 'section' ? CAP_WORDS.saved(what, data.max_students) : CAP_WORDS.backToCourse(what, data.course_max_students);
    notify.success(text);
    announceBoard(text);
    await readBoardAfterCapacity();
  }
  return {};
}
/* The seating changed: the board, the quality and the programme mix (with the
   lanes' health) are read again, the quality read first so the board's own
   read joins it instead of asking twice. */
async function readBoardAfterCapacity() {
  const seating = refreshPlanLens();
  await selectBoard(TW.boardId);
  await seating;
  updateUndoRedoButtons();
}
$('twCapacityDefault')?.addEventListener('change', () => {
  syncCapacityDialog();
  if (!$('twCapacityDefault').checked) $('twCapacityInput').focus();
  capacitySay('');
});
$('twCapacityInput')?.addEventListener('input', () => capacitySay(''));
$('twCapacityForm')?.addEventListener('submit', async event => {
  event.preventDefault();
  const p = TW.placements.find(row => row.id === CAP.placementId);
  if (!p || $('twCapacityCommit').disabled) return;
  const useCourse = $('twCapacityDefault').checked;
  const value = useCourse ? null : parseCapacity($('twCapacityInput').value);
  if (!useCourse && value === null) {
    capacitySay(CAP_WORDS.invalid);
    $('twCapacityInput').focus();
    return;
  }
  // The number it already has: nothing to write.
  if (value === capacityOwn(p)) {
    window.UXControls.dialog.close($('twCapacityDialog'), 'done');
    return;
  }
  const result = await setSectionCapacity(p, value);
  if (!result.code) window.UXControls.dialog.close($('twCapacityDialog'), 'done');
  else capacitySay(CAP_REFUSALS[result.code] || CAP_WORDS.saveFailed);
});
$('twLaneForm')?.addEventListener('submit', async event => {
  event.preventDefault();
  const choice = document.querySelector('#twLaneBody input[name="twLaneChoice"]:checked');
  const p = TW.placements.find(row => row.id === LANE_MOVE.placementId);
  if (!choice || !p || $('twLaneCommit').disabled) return;
  if (await setSectionLane(p, choice.value)) window.UXControls.dialog.close($('twLaneDialog'), 'done');
  else {
    const alert = $('twLaneAlert');
    alert.textContent = LANE_WORDS.saveFailed;
    alert.hidden = false;
  }
});

// The lane bar (programme lanes; display only): Group by, a lane shown
// alone, Re-sort. One listener each, delegated, however often it is drawn.
$('twLaneBar')?.addEventListener('change', event => {
  if (event.target?.name === 'twGroupBy') setGroupBy(event.target.value);
});
$('twLaneBar')?.addEventListener('click', event => {
  if (event.target.closest?.('[data-with-shared]')) {
    setWithShared(!TW.withShared);
    return;
  }
  const groupPick = event.target.closest?.('[data-group-pick]');
  if (groupPick) {
    TW.laneGroup = Number(groupPick.dataset.groupPick) || null;
    renderGrid();
    return;
  }
  if (event.target.closest?.('.tw-group-reset')) {
    resetLaneGroups();
    return;
  }
  const pick = event.target.closest?.('[data-lane-focus]');
  if (pick) {
    TW.laneFocus = pick.dataset.laneFocus || null;
    TW.laneGroup = null;
    renderGrid();
    return;
  }
  const week = event.target.closest?.('[data-week-focus]');
  if (week) {
    TW.groupFocus = week.dataset.weekFocus || null;
    renderGrid();
    return;
  }
  const resort = event.target.closest?.('#twLaneResort');
  if (!resort || resort.getAttribute('aria-disabled') === 'true') return;
  if (TW.groupBy === 'groups') readStudentGroups({ renew: true });
  else resortLanes();
});
$('twLaneTools')?.addEventListener('keydown', event => {
  if (event.altKey || event.ctrlKey || event.metaKey || !['ArrowLeft', 'ArrowRight', 'Home', 'End'].includes(event.key)) return;
  const stops = laneToolStops();
  const at = stops.indexOf(event.target.closest?.(LANE_TOOL));
  if (at < 0) return;
  event.preventDefault();
  const step = (event.key === 'ArrowRight' ? 1 : -1) * (getComputedStyle($('twLaneTools')).direction === 'rtl' ? -1 : 1);
  const next = event.key === 'Home' ? 0 : event.key === 'End' ? stops.length - 1 : (at + step + stops.length) % stops.length;
  stops[next].focus();
});
$('twLaneTools')?.addEventListener('focusin', event => {
  const control = event.target.closest?.(LANE_TOOL);
  if (!control) return;
  TW.laneToolKey = laneToolKey(control);
  syncLaneTools();
});

/* ── Change room (design record §7.3, 5c) ──
   One meeting's room, chosen in #twRoomDialog from the rooms the server
   lists for it at its own time. No time is ever sent, so the change is
   room-only and a time lock holds. A room that fits (type, gender, seats) can
   be chosen even while another section holds it at that time: that saves a
   room clash, which Issues then shows (owner ruling 2026-10-20); one outside
   the board's programme rooms saves a "Room unsuitable" warning, and the
   dialog says so before and after. A room that does not fit is listed with
   its reason and cannot be chosen. Which room is which, and its words, are
   TimetableRoomChoice's, shared with split view.
   Since 5c-audit the rooms are read with ?audit=1: an answer that carries
   the quality audit's answer for the meeting is judged by it (D20c as
   amended): the dialog then says, before a save, the rows Issues will list
   after it; a room short of the audit's seats is a choosable warning, and
   the wrong gender or type is refused (the owner's answer to Q1). Without
   it, or when the quality check cannot judge the scenario's rooms, the
   legacy rule holds exactly as before (the latter with a note). */
const isolatedText = text => `\u2066${text}\u2069`;
const ROOM_WORDS = IS_AR ? {
  change: 'تغيير…', choose: 'اختيار…', changeLabel: 'تغيير القاعة', chooseLabel: 'اختيار قاعة',
  title: 'تغيير القاعة',
  thisMeeting: 'هذا اللقاء فقط؛ تحتفظ لقاءات الشعبة الأخرى بقاعاتها.',
  locked: 'الوقت مقفل؛ القاعة قابلة للتغيير',
  current: 'القاعة الحالية:', notSet: 'لم تُحدَّد',
  timeClashes: n => `أيّاً كانت القاعة، يبقى في وقته ${pluralAr(n, { one: 'تعارض واحد', two: 'تعارضان', few: '{n} تعارضات', many: '{n} تعارضاً', other: '{n} تعارض' })}.`,
  filter: 'تصفية القاعات', filterHint: 'رمز القاعة أو المبنى', noMatch: 'لا توجد قاعة تطابق التصفية.',
  free: n => `متاحة ومناسبة (${n})`,
  flagged: n => `متاحة لكنها تُضعف الجودة (${n})`,
  outside: n => `متاحة لكنها خارج قاعات برامج هذه اللوحة (${n})`,
  inUse: n => `مناسبة لكنها مستخدمة في هذا الوقت (${n})`,
  misfits: n => `قاعات غير مناسبة (${n})`,
  flaggedHint: 'اختيار إحداها يحفظ التحذير المذكور في سطرها، ويظهر بعدها في «المشاكل».',
  outsideHint: 'اختيار إحداها يحفظ تحذير «القاعة غير مناسبة» الذي يظهر بعدها في «المشاكل».',
  inUseHint: 'اختيار إحداها يحفظ تعارض قاعة يظهر بعدها في «المشاكل».',
  unassessedNote: 'لا يستطيع فحص الجودة الحكم على قاعات هذا اللقاء؛ صُنّفت القاعات حسب النوع والجنس والمقاعد فقط.',
  usedBy: (who, board, when) => `تستخدمها ${who} (${board}) في ${when}`,
  more: n => pluralAr(n, { one: 'وشعبة أخرى', two: 'وشعبتان أخريان', few: 'و{n} شعب أخرى', many: 'و{n} شعبةً أخرى', other: 'و{n} شعبة أخرى' }),
  moreJoin: '؛ ', listJoin: '، ',
  loading: 'جارٍ البحث عن قاعات لهذا اللقاء…', failed: 'تعذّرت قراءة القاعات.',
  serverBusy: 'الخادم مشغول؛ أعد المحاولة بعد قليل.', retry: 'إعادة المحاولة',
  empty: 'لا توجد قاعات مسجّلة.', noneFit: 'لا توجد قاعة مناسبة لهذا اللقاء.',
  truncated: (shown, total) => `تُعرض أنسب ${shown} قاعة من أصل ${total}.`,
  stale: 'تغيّر هذا اللقاء منذ قراءة قاعاته.', checkAgain: 'إعادة التحقق',
  chooseNote: 'اختر قاعة.', currentNote: 'هذه هي القاعة الحالية.',
  progress: c => `جارٍ تعيين القاعة ${c}…`,
  assigned: c => `عُيّنت القاعة ${c}.`,
  assignedInUse: (c, who) => `عُيّنت القاعة ${c}، ويستخدمها في هذا الوقت أيضاً: ${who}.`,
  assignedOutside: c => `عُيّنت القاعة ${c}، وستعرضها «المشاكل» غير مناسبة لبرامج هذه اللوحة.`,
  outsideToo: 'وستعرضها «المشاكل» أيضاً غير مناسبة لبرامج هذه اللوحة.',
  assignedFlagged: (c, k) => `عُيّنت القاعة ${c}، وستعرض «المشاكل»: ${k}.`,
  flaggedToo: k => `وستعرض «المشاكل» أيضاً: ${k}.`,
  kindList: kinds => kinds.map(kind => `«${kind}»`).join('، '),
  alsoChanged: n => `وتغيّرت أيضاً في ${pluralAr(n, { one: 'لوحة أخرى', two: 'لوحتين أخريين', few: '{n} لوحات أخرى', many: '{n} لوحةً أخرى', other: '{n} لوحة أخرى' })}.`,
  gone: 'لم يعد هذا اللقاء في اللوحة.', notChanged: 'لم تتغيّر القاعة.',
} : {
  change: 'Change…', choose: 'Choose…', changeLabel: 'Change room', chooseLabel: 'Choose a room',
  title: 'Change room',
  thisMeeting: "this meeting only; the section's other meetings keep their rooms.",
  locked: 'Time locked; its room can change',
  current: 'Current room:', notSet: 'Not set',
  timeClashes: n => `Whatever the room, its time keeps ${n === 1 ? '1 clash' : `${n} clashes`}.`,
  filter: 'Filter rooms', filterHint: 'Room code or building', noMatch: 'No room matches the filter.',
  free: n => `Free and fits (${n})`,
  flagged: n => `Free, but lowers quality (${n})`,
  outside: n => `Free, but outside this board's programme rooms (${n})`,
  inUse: n => `Fits, but in use at this time (${n})`,
  misfits: n => `Rooms that do not fit (${n})`,
  flaggedHint: 'Choosing one saves the warning on its row, which Issues then shows.',
  outsideHint: 'Choosing one saves a “Room unsuitable” warning, which Issues then shows.',
  inUseHint: 'Choosing one saves a room clash, which Issues then shows.',
  unassessedNote: 'The quality check cannot judge rooms for this meeting; rooms are grouped by type, gender and seats only.',
  usedBy: (who, board, when) => `Used by ${who} (${board}) at ${when}`,
  more: n => (n === 1 ? 'and 1 more' : `and ${n} more`),
  moreJoin: '; ', listJoin: ', ',
  loading: 'Finding rooms for this meeting…', failed: 'The rooms could not be read.',
  serverBusy: 'The server is busy; try again in a moment.', retry: 'Try again',
  empty: 'No rooms are on record.', noneFit: 'No room fits this meeting.',
  truncated: (shown, total) => `Showing the best ${shown} of ${total} rooms.`,
  stale: 'This meeting changed since its rooms were read.', checkAgain: 'Check again',
  chooseNote: 'Choose a room.', currentNote: 'This is the current room.',
  progress: c => `Assigning room ${c}…`,
  assigned: c => `Room ${c} assigned.`,
  assignedInUse: (c, who, n) => `Room ${c} assigned; ${who} also ${n === 1 ? 'uses' : 'use'} it at this time.`,
  assignedOutside: c => `Room ${c} assigned; Issues will show it as unsuitable for this board's programmes.`,
  outsideToo: "Issues will also show it as unsuitable for this board's programmes.",
  assignedFlagged: (c, k) => `Room ${c} assigned; Issues will show ${k}.`,
  flaggedToo: k => `Issues will also show ${k}.`,
  kindList: kinds => kinds.map(kind => `“${kind}”`).join(', '),
  alsoChanged: n => `It also changed on ${n === 1 ? '1 other board' : `${n} other boards`}.`,
  gone: 'This meeting is no longer on the board.', notChanged: 'The room was not changed.',
};

/* The dialog's session: the meeting it is about, what it read, what is
   chosen. Each open starts a new session (`token`) and each read a new
   `read`, so a late answer or commit never lands in a later session.
   `version` is the data version the rooms were asked at (null before they
   are asked for, -1 once the meeting was off the board); `picked`, whether
   the user has chosen a row of them; `held`, the page's own hold a commit
   met, said in the alert line until it ends. `target` is what the rooms
   are judged against and `unassessed` whether to say the quality check
   cannot judge them (roomJudgement), both fixed when the answer arrives, so
   a quality check answering later never re-sorts a list a room was chosen
   from. */
const ROOM = {
  token: 0, read: 0, placementId: null, scenarioId: null, boardId: null, origin: '', snapshot: null,
  state: 'loading', answer: null, target: null, unassessed: false, failure: null, choice: '', picked: false, version: null, pending: false,
  blocked: '', held: '', filter: '', view: '', drawn: null,
};
const roomDialogOpen = () => Boolean(window.UXControls?.dialog?.isOpen($('twRoomDialog')));

/* The meeting as the open board has it now; null once it is not there (the
   scenario or the board changed, or it was removed). */
function roomPlacement() {
  if (TW.scenarioId !== ROOM.scenarioId || TW.boardId !== ROOM.boardId || TW.loadedBoardId !== ROOM.boardId) return null;
  return TW.placements.find(row => row.id === ROOM.placementId) || null;
}
const roomDataKey = () => [TW.scenarioId, TW.boardId, TW.loadedBoardId, TW.placements, TW.dataVersion];
/* The rooms asked for (or answered) before the data last moved: a write
   landed since (contract E's data version), or the meeting left the board
   (a scenario reload, which moves no version: `version` is then -1). */
const roomReadOutdated = () => ROOM.version != null && ROOM.version !== TW.dataVersion;

function announceRoom(text) {
  const status = $('twRoomStatus');
  if (!status) return;
  status.textContent = '';
  status.textContent = text;
}

/* Selection's Room button: none where the section needs no room; drawn off,
   with its reason in #twSelActionNote, while the gate holds it. Opening only
   reads, so a write in flight never holds it. */
function roomActionHtml(p) {
  const refusal = cardActionRefusal('room', p);
  if (refusal && NOT_APPLICABLE.has(refusal.code)) return '';
  const set = p.room_state ? p.room_state === 'assigned' : Boolean(String(p.room || '').trim()) && p.room !== 'UNASSIGNED';
  return ` <button type="button" class="btn btn-sm btn-neutral tw-sel-inline" data-tw-action="room" data-focus-key="room" data-placement-id="${p.id}"`
    + ` aria-haspopup="dialog" aria-label="${esc(set ? ROOM_WORDS.changeLabel : ROOM_WORDS.chooseLabel)}"`
    + `${refusal ? ' disabled data-tw-hold aria-describedby="twSelActionNote"' : ''}>${esc(set ? ROOM_WORDS.change : ROOM_WORDS.choose)}</button>`;
}

/* Selection's action buttons follow the gate in place (a job starting, a
   board loading), and the note says each reason holding them once. */
function syncSelectionActions() {
  const body = $('twRightBody');
  if (!body) return;
  const reasons = [];
  // Lock, Remove and the English pattern have no gate of their own: an overlay
  // card (only) holds them, in the overlay's words.
  body.querySelectorAll('[data-focus-key="lock"], [data-focus-key="remove"], [data-focus-key="pattern"]').forEach(button => {
    const id = /(\d+)\D*$/.exec(button.getAttribute('onclick') || '');
    const p = id ? TW.placements.find(row => String(row.id) === id[1]) : null;
    const held = isOverlayPlacement(p);
    button.toggleAttribute('data-tw-hold', held);
    button.disabled = held || !workspaceCanEdit();
    if (held) {
      button.setAttribute('aria-describedby', 'twSelActionNote');
      if (!reasons.includes(REFUSAL.overlay)) reasons.push(REFUSAL.overlay);
    } else if (button.getAttribute('aria-describedby') === 'twSelActionNote') button.removeAttribute('aria-describedby');
  });
  body.querySelectorAll('[data-tw-action]').forEach(button => {
    const p = TW.placements.find(row => String(row.id) === button.dataset.placementId);
    const refusal = p ? cardActionRefusal(button.dataset.twAction, p) : { code: 'loading', text: REFUSAL.loading };
    button.disabled = Boolean(refusal);
    button.toggleAttribute('data-tw-hold', Boolean(refusal));
    if (refusal) {
      button.setAttribute('aria-describedby', 'twSelActionNote');
      if (!reasons.includes(refusal.text)) reasons.push(refusal.text);
    } else {
      button.removeAttribute('aria-describedby');
    }
  });
  const note = $('twSelActionNote');
  if (!note) return;
  const text = reasons.join(' ');
  if (note.textContent !== text) note.textContent = text;
  note.hidden = !text;
}

// One listener for Selection's actions, however often the panel is drawn.
$('twRightBody').addEventListener('click', event => {
  const button = event.target.closest && event.target.closest('[data-tw-action]');
  if (!button || button.disabled) return;
  const kind = button.dataset.twAction;
  const p = TW.placements.find(row => String(row.id) === button.dataset.placementId);
  if (p && typeof TW.keyActions?.[kind] === 'function') TW.keyActions[kind](p, { origin: `sel:${kind}:${p.id}` });
});

/* Opened from a card (R) or from Selection; `origin` names where the
   keyboard goes back to at close. The gate first, then the open guard. */
function openRoomDialog(p, { origin = '' } = {}) {
  const refusal = cardActionRefusal('room', p);
  if (refusal) {
    notify.warning(refusal.text);
    return false;
  }
  const dialog = $('twRoomDialog');
  if (!dialog || !window.TimetableRoomChoice || !window.UXControls?.dialog || anyDialogOpen()) return false;
  Object.assign(ROOM, {
    token: ROOM.token + 1, placementId: p.id, scenarioId: TW.scenarioId, boardId: TW.boardId, origin, snapshot: p,
    state: 'loading', answer: null, target: null, unassessed: false, failure: null, choice: '', picked: false, version: null, pending: false,
    blocked: '', held: '', filter: '', drawn: null,
  });
  const alert = $('twRoomAlert');
  if (alert) { alert.textContent = ''; alert.hidden = true; }
  // What it is about, for the words a write of another meeting says in it.
  dialog.dataset.twAbout = `placement:${p.id}`;
  drawRoomDialog();
  if (!window.UXControls.dialog.open(dialog, { initialFocus: () => $('twRoomBody'), returnFocus: () => resolveOrigin(origin) })) return false;
  readRoomCandidates();
  return true;
}

/* How an answer's rooms are judged (5c-audit): by the quality audit when
   the answer carries its answer for the meeting (target.audit.assessed) and
   the quality check has not said it cannot judge the scenario's rooms
   (TW.quality.rooms.assessed false, a fault in another meeting the answer
   cannot see); else by the legacy rule, with a target that carries no
   audit. `unassessed`: the answer asked the audit and it does not apply,
   which the dialog says; an answer that never asked (a server before
   5c-audit) is drawn exactly as before. */
function roomJudgement(answer) {
  const target = answer?.target || {};
  const audit = target.audit;
  if (audit === undefined) return { target, unassessed: false };
  if (audit?.assessed === true && TW.quality?.rooms?.assessed !== false) return { target, unassessed: false };
  const legacy = { ...target };
  delete legacy.audit;
  return { target: legacy, unassessed: true };
}

/* The rooms at the meeting's own time (no slot is sent), with what the
   quality audit will say of each once saved (?audit=1), drawn if the answer
   is still this session's and its latest read. The keyboard then goes from
   the body to the chosen row, or the first one, unless the user has moved it
   (a row it waited on while the list loaded comes back to it). */
async function readRoomCandidates({ fresh = false } = {}) {
  const session = ROOM.token;
  const read = ++ROOM.read;
  Object.assign(ROOM, { state: 'loading', answer: null, target: null, unassessed: false, failure: null, choice: '', version: TW.dataVersion });
  announceRoom(ROOM_WORDS.loading);
  drawRoomDialog();
  const id = ROOM.placementId;
  const answer = await previewRead(`room|${id}`, `/ops/tw/placements/${id}/room-candidates/?audit=1`, { fresh });
  if (session !== ROOM.token || read !== ROOM.read || !roomDialogOpen()) return;
  if (answer.data) {
    Object.assign(ROOM, { state: 'ready', answer: answer.data, ...roomJudgement(answer.data) });
  } else {
    Object.assign(ROOM, { state: 'error', failure: answer });
    announceRoom(roomFailureWords(answer));
  }
  drawRoomDialog();
  const body = $('twRoomBody');
  if (document.activeElement === body) {
    const radios = [...body.querySelectorAll('input[name="twRoomChoice"]')];
    (radios.find(radio => radio.checked) || radios[0])?.focus({ preventScroll: true });
  }
}

function roomFailureWords(failure) {
  if (failure?.code === 'NOT_FOUND') return ROOM_WORDS.gone;
  return failure?.code === 'SERVER_BUSY' || failure?.status === 503 ? ROOM_WORDS.serverBusy : ROOM_WORDS.failed;
}

/* The rooms in their groups, in the server's order, judged against `target`
   (roomJudgement): free; free but lowering quality (judged by the audit:
   too small, unsuitable or leaving the class split, as Issues will list
   it); free but outside the board's programme rooms (the legacy rule's
   only such group); in use at this time; and those that do not fit. A code
   listed twice (an M and an F room) is one row, the first; the placer's
   UNASSIGNED marker is not a room. */
function roomGroups(answer, target, p) {
  const RC = window.TimetableRoomChoice;
  const groups = { free: [], flagged: [], outside: [], inUse: [], misfit: [] };
  const seen = new Set();
  (answer?.candidates || []).forEach(room => {
    const key = RC.codeKey(room?.room_code);
    if (!key || key === 'UNASSIGNED' || seen.has(key)) return;
    seen.add(key);
    const verdict = RC.verdict(room, p, target);
    groups[verdict.group].push({ room, verdict });
  });
  return groups;
}

/* The current room is chosen at first when it can be chosen (Assign holds
   on it until another is chosen); until the user chooses, the choice follows
   the current room as the board has it. */
function initialRoomChoice(answer, target) {
  const p = roomPlacement();
  if (!p) return '';
  const RC = window.TimetableRoomChoice;
  const current = RC.codeKey(p.room);
  const { free, flagged, outside, inUse } = roomGroups(answer, target, p);
  const row = [...free, ...flagged, ...outside, ...inUse].find(item => RC.codeKey(item.room.room_code) === current);
  return row ? String(row.room.room_code).trim() : '';
}

/* What the dialog shows: the read, unless the meeting is gone, the data
   moved after a room was chosen from it or the meeting moved since its rooms
   were read (stale), or it needs no room after all (stale flags). */
function roomDialogView() {
  const live = roomPlacement();
  const p = live || ROOM.snapshot;
  if (!live) return { state: 'gone', p };
  if (ROOM.state !== 'ready') return { state: ROOM.state, p };
  if (roomReadOutdated()) return { state: 'stale', p };
  const target = ROOM.answer?.target || {};
  if (target.is_online) return { state: 'online', p };
  if (target.no_room_required) return { state: 'noRoom', p };
  const same = String(target.day || '').toUpperCase() === String(p.day || '').toUpperCase()
    && String(target.start || '') === String(p.start_time || '') && String(target.end || '') === String(p.end_time || '');
  return { state: same ? 'ready' : 'stale', p };
}

/* Who holds a room at this time: the first class, then how many more (a
   class on several boards at once is one). */
function roomOccupantsHtml(entries) {
  const seen = new Set();
  const classes = (entries || []).filter(entry => {
    const key = String(entry?.term_section_id ?? entry?.section ?? entry?.placement_id);
    if (seen.has(key)) return false;
    seen.add(key);
    return true;
  });
  const first = classes[0];
  if (!first) return '';
  const lead = ROOM_WORDS.usedBy(`<bdi>${esc(first.section || '')}</bdi>`, `<bdi>${esc(first.board_label || '')}</bdi>`,
    `<bdi dir="ltr">${esc(first.start || '')}–${esc(first.end || '')}</bdi>`);
  return classes.length > 1 ? `${lead}${ROOM_WORDS.moreJoin}${esc(ROOM_WORDS.more(classes.length - 1))}` : lead;
}

function roomSubHtml(p) {
  const day = (IS_AR ? DAY_LABELS : DAY_NAMES_EN)[DAYS.indexOf(p.day)] || p.day || '';
  const parts = [`${esc(day)} <bdi dir="ltr">${esc(p.start_time)}–${esc(p.end_time)}</bdi>`];
  // Only this meeting changes: the section's other meetings keep their rooms.
  if ((p.meetings || []).length > 1) parts.push(esc(ROOM_WORDS.thisMeeting));
  if (p.is_locked) parts.push(esc(ROOM_WORDS.locked));
  return parts.join(' · ');
}

/* The body, in order: the current room (judged by the audit, with what
   Issues say of it now); the time's own clashes, which stay whatever the
   room; the audit's notes about the meeting, or that the quality check
   cannot judge its rooms; the filter; the rooms that can be chosen (free,
   then free but lowering quality, or, by the legacy rule, free but outside
   the board's programme rooms, then in use), each group that saves an
   issue saying which; the rooms that do not fit, closed unless nothing
   fits; and how many the server left out. Every other state is one
   line (and its way on); the filter stays while the rooms load, so the
   keyboard in it stays there when they are read again. */
function roomDialogHtml(view) {
  const W = ROOM_WORDS;
  const p = view.p;
  const line = (text, extra = '') => `<p class="ux-choice-status"${extra}>${esc(text)}</p>`;
  const filter = `<div class="ux-field"><label class="ux-field-label" for="twRoomFilter">${esc(W.filter)}</label>`
    + `<input type="search" id="twRoomFilter" class="tw-search" dir="auto" autocomplete="off" aria-controls="twRoomChoices"`
    + ` placeholder="${esc(W.filterHint)}" value="${esc(ROOM.filter)}"></div>`;
  // The current room; judged by the audit, what Issues say of it now.
  const current = now => `<p class="tw-room-current">${esc(W.current)} <bdi>${esc(placementRoomText(p) || W.notSet)}</bdi>`
    + `${now ? ` <span class="tw-room-verdict" data-tone="${now.tone}">· ${esc(now.words)}</span>` : ''}</p>`;
  let html = current(null);
  if (view.state === 'loading') return `${html}${filter}${line(W.loading)}<div class="ux-choice-list" id="twRoomChoices" aria-busy="true"></div>`;
  if (view.state === 'gone') return html + line(W.gone);
  if (view.state === 'online' || view.state === 'noRoom') return html + line(REFUSAL[view.state]);
  if (view.state === 'stale') {
    return html + line(W.stale)
      + `<p class="tw-room-action"><button type="button" class="btn btn-sm btn-neutral" data-tw-room-recheck data-focus-key="room-recheck">${esc(W.checkAgain)}</button></p>`;
  }
  if (view.state === 'error') {
    return html + line(roomFailureWords(ROOM.failure)) + (ROOM.failure?.code === 'NOT_FOUND' ? ''
      : `<p class="tw-room-action"><button type="button" class="btn btn-sm btn-neutral" data-tw-room-retry data-focus-key="room-retry">${esc(W.retry)}</button></p>`);
  }
  const RC = window.TimetableRoomChoice;
  const answer = ROOM.answer || {};
  const target = ROOM.target || {};
  const groups = roomGroups(answer, target, p);
  const currentRow = (answer.candidates || []).find(room => RC.codeKey(room?.room_code) === RC.codeKey(p.room));
  html = current(RC.currentVerdict(target, p, currentRow));
  // Student and teacher clashes belong to the time: no room changes them.
  const clashes = Number(answer.candidates?.[0]?.validation?.critical_count) || 0;
  if (clashes > 0) html += `<p class="tw-room-note">${esc(W.timeClashes(clashes))}</p>`;
  const choosable = groups.free.length + groups.flagged.length + groups.outside.length + groups.inUse.length;
  if (!choosable && !groups.misfit.length) return html + line(W.empty);
  // What the audit says of the meeting (a copy staying in its room, a board
  // with no programme, seats assumed), or that the quality check cannot
  // judge its rooms.
  RC.auditNotes(target, IS_AR).forEach(note => { html += `<p class="tw-room-note" data-tone="${note.tone}">${esc(note.text)}</p>`; });
  if (ROOM.unassessed) html += `<p class="tw-room-note" data-tone="info">${esc(W.unassessedNote)}</p>`;
  const chosen = RC.codeKey(ROOM.choice);
  const filterText = room => [room.room_code, room.building, room.wing].map(value => String(value ?? '').trim()).join(' ').toUpperCase();
  let index = 0;
  const row = ({ room, verdict }) => {
    const id = `twRoomRow${index++}`;
    const code = String(room.room_code).trim();
    const use = verdict.group === 'inUse' ? roomOccupantsHtml(room.occupied_by) : '';
    return `<label class="ux-choice" data-tone="${verdict.tone}" data-filter="${esc(filterText(room))}">`
      + `<input type="radio" name="twRoomChoice" value="${esc(code)}" data-focus-key="room-choice:${esc(RC.codeKey(code))}"`
      + ` aria-labelledby="${id}-code" aria-describedby="${id}-verdict ${id}-facts${use ? ` ${id}-use` : ''}"${RC.codeKey(code) === chosen ? ' checked' : ''}>`
      + `<span class="ux-choice-title"><span class="ux-tone-icon" data-tone="${verdict.tone}" aria-hidden="true"></span>`
      + `<bdi id="${id}-code">${esc(code)}</bdi><span class="tw-room-verdict" id="${id}-verdict">${esc(verdict.words)}</span></span>`
      + `<span class="ux-choice-desc" id="${id}-facts">${RC.factsHtml(room, target, IS_AR)}</span>`
      + (use ? `<span class="ux-choice-status" id="${id}-use">${use}</span>` : '')
      + '</label>';
  };
  // A room that does not fit is a row with its reason, never a radio.
  const misfit = ({ room }) => {
    const reasons = RC.misfitReasons(room, target, IS_AR);
    return `<div class="ux-choice ux-choice-static" data-filter="${esc(filterText(room))}">`
      + `<span class="ux-choice-title"><bdi>${esc(String(room.room_code).trim())}</bdi></span>`
      + (reasons.length ? `<span class="ux-choice-desc">${esc(reasons.join(' · '))}</span>` : '')
      + `<span class="ux-choice-desc">${RC.factsHtml(room, target, IS_AR)}</span></div>`;
  };
  const group = (key, legend, hint, rows) => `<fieldset class="ux-choice-list tw-room-group" data-ux-submit data-group="${key}"`
    + `${hint ? ` aria-describedby="twRoomHint-${key}"` : ''}><legend class="ux-field-label">${esc(legend)}</legend>`
    + `${hint ? `<p class="ux-field-hint" id="twRoomHint-${key}">${esc(hint)}</p>` : ''}${rows.map(row).join('')}</fieldset>`;
  html += filter;
  html += '<div class="tw-room-choices" id="twRoomChoices">';
  if (!choosable) html += line(W.noneFit);
  if (groups.free.length) html += group('free', W.free(groups.free.length), '', groups.free);
  if (groups.flagged.length) html += group('flagged', W.flagged(groups.flagged.length), W.flaggedHint, groups.flagged);
  if (groups.outside.length) html += group('outside', W.outside(groups.outside.length), W.outsideHint, groups.outside);
  if (groups.inUse.length) html += group('inUse', W.inUse(groups.inUse.length), W.inUseHint, groups.inUse);
  html += `${line(W.noMatch, ' id="twRoomNoMatch" hidden')}</div>`;
  if (groups.misfit.length) {
    const open = !choosable || Boolean(window.UXControls?.disclosure?.isOpen('tw-room:misfits', false));
    html += `<div class="tw-room-misfits"><button type="button" class="ux-disclosure-toggle" data-ux-disclosure="tw-room:misfits" aria-expanded="${open}" aria-controls="twRoomMisfits">`
      + `<span class="ux-disclosure-label">${esc(W.misfits(groups.misfit.length))}</span><span class="ux-disclosure-chevron" aria-hidden="true"></span></button>`
      + `<div class="ux-choice-list" id="twRoomMisfits"${open ? '' : ' hidden'}>${groups.misfit.map(misfit).join('')}</div></div>`;
  }
  // The server lists the best rooms only (and the current room past them).
  const total = Number(answer.summary?.total) || 0;
  const listed = (answer.candidates || []).length;
  if (total > listed) html += line(W.truncated(listed, total));
  return html;
}

const setDialogHead = (id, html) => {
  const element = $(id);
  if (element && element._twHtml !== html) { element.innerHTML = html; element._twHtml = html; }
};
/* The whole dialog from ROOM and the board, through the global redraw: the
   same content leaves the nodes (and the keyboard) alone. */
function drawRoomDialog() {
  const body = $('twRoomBody');
  if (!body || ROOM.placementId == null) return;
  const view = roomDialogView();
  ROOM.view = view.state;
  if (!ROOM.picked) ROOM.choice = initialRoomChoice(ROOM.answer, ROOM.target);
  setDialogHead('twRoomTitle', `${esc(ROOM_WORDS.title)} · <bdi>${esc(view.p.course_code)}</bdi> <bdi>${esc(view.p.section)}</bdi>`);
  setDialogHead('twRoomSub', roomSubHtml(view.p));
  const html = roomDialogHtml(view);
  if (window.UXControls?.redraw) window.UXControls.redraw(body, html);
  else body.innerHTML = html;
  // The same markup leaves the rows alone, a row the filter hid unchecked:
  // the rows take the choice again (the filter then drops it if hidden).
  const RC = window.TimetableRoomChoice;
  const chosen = RC.codeKey(ROOM.choice);
  body.querySelectorAll('input[name="twRoomChoice"]').forEach(radio => { radio.checked = RC.codeKey(radio.value) === chosen; });
  // The keyboard on a row while the dialog (not the user) chooses goes with
  // its choice.
  if (!ROOM.picked && document.activeElement?.matches('#twRoomBody input[name="twRoomChoice"]')) {
    body.querySelector('input[name="twRoomChoice"]:checked')?.focus({ preventScroll: true });
  }
  ROOM.drawn = roomDataKey();
  applyRoomFilter();
  syncRoomDialog();
}

/* Assign and its note, in place: cheap, as it runs with every control sync.
   New board data draws the dialog first (the meeting may have moved or gone).
   Assign is held until a room other than the current one is chosen from a
   fresh list, and while a commit is pending or was refused for good; it is
   off while the page cannot write (busy comes back on by itself). */
function syncRoomDialog() {
  if (!roomDialogOpen()) return;
  // Shown as gone (a scenario reload takes every meeting off the board for a
  // moment): rooms read, or still to be read, before it left are out of date
  // if it comes back.
  if (ROOM.view === 'gone') ROOM.version = -1;
  // Rooms asked for before the data last moved are asked for again at once
  // while no row of them has been chosen (the list loads and comes back by
  // itself) and the meeting is on the board; a choice made from them waits
  // for Check again (stale). A commit always follows a choice.
  if (roomReadOutdated() && !ROOM.picked && roomPlacement()) {
    readRoomCandidates();
    return;
  }
  // The page's own hold a commit met is said in the alert line until it ends.
  if (ROOM.held && writeHold() !== ROOM.held) {
    ROOM.held = '';
    dialogSay($('twRoomDialog'), '');
  }
  if (!ROOM.drawn || roomDataKey().some((value, i) => value !== ROOM.drawn[i])) {
    drawRoomDialog();
    return;
  }
  const RC = window.TimetableRoomChoice;
  const p = roomPlacement();
  const chosen = RC.codeKey(ROOM.choice);
  const current = p ? RC.codeKey(p.room) : '';
  const held = ROOM.view !== 'ready' || !chosen || chosen === current || ROOM.pending || Boolean(ROOM.blocked);
  const assign = $('twRoomAssign');
  assign.toggleAttribute('data-tw-hold', held);
  assign.disabled = held || !workspaceCanEdit();
  const hold = writeHold();
  const note = ROOM.pending ? ROOM_WORDS.progress(isolatedText(ROOM.choice))
    : hold ? REFUSAL[hold]
      : ROOM.view !== 'ready' || ROOM.blocked ? ''
        : !chosen ? ROOM_WORDS.chooseNote
          : chosen === current ? ROOM_WORDS.currentNote : '';
  const line = $('twRoomNote');
  if (line.textContent !== note) line.textContent = note;
  // The lists are busy while the commit is out; the status lines are not.
  $('twRoomDialog').querySelectorAll('.ux-choice-list[data-ux-submit]').forEach(list => {
    if (ROOM.pending) list.setAttribute('aria-busy', 'true');
    else list.removeAttribute('aria-busy');
  });
}

/* The filter hides rows in place by code, building or wing (no redraw). A
   chosen row it hides is no longer chosen. */
function applyRoomFilter() {
  const body = $('twRoomBody');
  if (!body) return;
  const needle = ROOM.filter.trim().toUpperCase();
  let shown = 0;
  body.querySelectorAll('[data-filter]').forEach(row => {
    row.hidden = Boolean(needle) && !row.dataset.filter.includes(needle);
    if (!row.hidden) shown++;
  });
  body.querySelectorAll('.tw-room-group').forEach(group => { group.hidden = !group.querySelector('.ux-choice:not([hidden])'); });
  const none = $('twRoomNoMatch');
  if (none) none.hidden = !needle || shown > 0;
  const chosen = body.querySelector('input[name="twRoomChoice"]:checked');
  if (chosen && chosen.closest('[hidden]')) {
    chosen.checked = false;
    // Nothing is chosen now, by the user or the dialog: rooms read before
    // the data moved are read again by themselves, as before any choice.
    Object.assign(ROOM, { choice: '', picked: false });
    syncRoomDialog();
  }
}

/* The meeting changed since its rooms were read: read the board, then its
   rooms (fresh), the choice made from the old ones dropped. A meeting gone
   from the board by then is read once it is back. */
async function checkRoomAgain() {
  const session = ROOM.token;
  Object.assign(ROOM, { state: 'loading', version: null, picked: false });
  drawRoomDialog();
  if (TW.boardId) await selectBoard(TW.boardId);
  if (session !== ROOM.token || !roomDialogOpen()) return;
  if (!roomPlacement()) { drawRoomDialog(); return; }
  readRoomCandidates({ fresh: true });
}

/* What a saved change came to, read after the board: the room, who else uses
   it at this time (a clash is saved, not refused), the rows Issues will list
   for it (judged by the audit: "Room too small", "Room unsuitable", by
   their names; by the legacy rule: unsuitable, outside the board's
   programme rooms), and the other boards where the same class changed with
   it. Any of them makes it a warning, as the row's verdict said. `target`
   is what the row was judged against. */
function roomAssignedWords(p, choice, chosenRow, data, target) {
  const changed = (data?.placements || []).map(row => String(row.id));
  const others = changed.filter(id => id !== String(p.id)).length;
  const users = [...new Set((chosenRow?.occupied_by || [])
    .filter(entry => !changed.includes(String(entry.placement_id)))
    .map(entry => String(entry.section || '').trim()).filter(Boolean))];
  const RC = window.TimetableRoomChoice;
  const room = isolatedText(choice);
  const inUse = users.length ? ROOM_WORDS.assignedInUse(room, users.map(isolatedText).join(ROOM_WORDS.listJoin), users.length) : '';
  let text;
  let flagged;
  if (RC.auditOf(chosenRow, target)) {
    const kinds = RC.issueKinds(chosenRow, target).map(issueKindLabel);
    const list = ROOM_WORDS.kindList(kinds);
    flagged = kinds.length > 0;
    text = inUse || (flagged ? ROOM_WORDS.assignedFlagged(room, list) : ROOM_WORDS.assigned(room));
    if (inUse && flagged) text += ` ${ROOM_WORDS.flaggedToo(list)}`;
  } else {
    flagged = RC.outsidePool(chosenRow);
    text = inUse || (flagged ? ROOM_WORDS.assignedOutside(room) : ROOM_WORDS.assigned(room));
    if (inUse && flagged) text += ` ${ROOM_WORDS.outsideToo}`;
  }
  if (others) text += ` ${ROOM_WORDS.alsoChanged(others)}`;
  return { text, tone: users.length || flagged ? 'warning' : 'success' };
}

/* Assign: the room alone is sent (the lock holds). A refusal stays in the
   dialog; one that asking again cannot change (another scenario's section,
   published, gone) holds Assign. On success the dialog closes, the board's
   tab stop moves to the card, the board is read again, and then the toast.
   Escape while the write is out closes the dialog; the write still ends,
   and says how: as a toast, or in the dialog open by then (R again: a toast
   would sit behind it), where a refusal of the same meeting holds Assign,
   and words about this meeting in a dialog about another one name it. */
const ROOM_FINAL_REFUSALS = ['PLACEMENT_EXTERNALLY_OWNED', 'SCENARIO_PUBLISHED', 'NOT_FOUND'];
async function commitRoom() {
  const dialog = $('twRoomDialog');
  const p = roomPlacement();
  if (!roomDialogOpen() || !p || ROOM.pending || ROOM.view !== 'ready' || ROOM.blocked) return;
  const RC = window.TimetableRoomChoice;
  const choice = ROOM.choice;
  if (!RC.codeKey(choice) || RC.codeKey(choice) === RC.codeKey(p.room)) return;
  const chosenRow = (ROOM.answer?.candidates || []).find(room => RC.codeKey(room.room_code) === RC.codeKey(choice));
  const judgedBy = ROOM.target;
  const session = ROOM.token;
  const scenarioAtStart = TW.scenarioId;
  const oldRoom = p.room ?? '';
  const about = { key: `placement:${p.id}`, name: `${isolatedText(p.course_code)} ${isolatedText(p.section)}` };
  ROOM.pending = true;
  dialogSay(dialog, '');
  announceRoom(ROOM_WORDS.progress(isolatedText(choice)));
  syncRoomDialog();
  const result = await dialogWrite(dialog, `/ops/tw/placements/${p.id}/move/`, { room: choice });
  const here = session === ROOM.token;
  if (here) ROOM.pending = false;
  if (result.code) {
    const words = {
      PLACEMENT_EXTERNALLY_OWNED: REFUSAL.external, SCENARIO_PUBLISHED: REFUSAL.published, NOT_FOUND: ROOM_WORDS.gone,
      SCENARIO_BUSY: REFUSAL.busy, published: REFUSAL.published, job: REFUSAL.job, busy: REFUSAL.busy,
    }[result.code] || ROOM_WORDS.notChanged;
    // The meeting this session is about (a later one too, opened while the
    // write was out): a refusal asking again cannot change holds Assign.
    if (ROOM.placementId === p.id && ROOM_FINAL_REFUSALS.includes(result.code)) ROOM.blocked = result.code;
    // The page's own hold (dialogWrite's check, answered before any await):
    // it ends by itself, and its words go with it.
    if (['published', 'job', 'busy'].includes(result.code)) ROOM.held = result.code;
    dialogSay(dialog, words, 'warning', about);
    syncRoomDialog();
    return;
  }
  TW.undoStack.push({ type: 'room', placement_id: p.id, old_room: oldRoom, new_room: choice });
  TW.redoStack = [];
  if (here) window.UXControls.dialog.close(dialog, 'close');
  boardNav?.active(cardStop(p.id));
  if (TW.scenarioId === scenarioAtStart) await selectBoard(TW.boardId);
  updateUndoRedoButtons();
  const said = roomAssignedWords(p, choice, chosenRow, result.data, judgedBy);
  dialogSay(dialog, said.text, said.tone, about);
}

(function wireRoomDialog() {
  const dialog = $('twRoomDialog');
  if (!dialog) return;
  // A <form method="dialog"> closes itself on submit: the page commits, and
  // closes it once the room is saved.
  $('twRoomForm').addEventListener('submit', event => {
    event.preventDefault();
    commitRoom();
  });
  dialog.addEventListener('change', event => {
    if (event.target.name !== 'twRoomChoice') return;
    Object.assign(ROOM, { choice: event.target.value, picked: true });
    syncRoomDialog();
  });
  dialog.addEventListener('input', event => {
    if (event.target.id !== 'twRoomFilter') return;
    ROOM.filter = event.target.value;
    applyRoomFilter();
  });
  // In the filter, Enter takes the one row left (never a submit), and Escape
  // with text clears it, the dialog staying open.
  dialog.addEventListener('keydown', event => {
    const field = event.target;
    if (field.id !== 'twRoomFilter' || event.isComposing) return;
    if (event.key === 'Enter') {
      event.preventDefault();
      const shown = [...dialog.querySelectorAll('input[name="twRoomChoice"]')].filter(radio => !radio.closest('[hidden]'));
      if (shown.length !== 1) return;
      if (!shown[0].checked) {
        shown[0].checked = true;
        shown[0].dispatchEvent(new Event('change', { bubbles: true }));
      }
      shown[0].focus();
    } else if (event.key === 'Escape' && field.value) {
      event.preventDefault();
      event.stopPropagation();
      field.value = '';
      ROOM.filter = '';
      applyRoomFilter();
    }
  });
  dialog.addEventListener('click', event => {
    if (!event.target.closest) return;
    if (event.target.closest('[data-tw-room-retry]')) readRoomCandidates({ fresh: true });
    else if (event.target.closest('[data-tw-room-recheck]')) checkRoomAgain();
  });
})();

/* ── Move (design record §7.3, 5e) ──
   One meeting to another time on the grid, in #twMoveDialog, from M on a
   card or Selection's Move…: the times the server offers a manual move
   (/slot-candidates/?verdict=1&offer=manual), in the order of its verdict —
   what the publish check will say once the move is saved — with the
   meeting's own time as the reference ("Now"). The meeting keeps its room:
   the body is exactly {day, start_time, end_time}, as a drop sends
   (commitPlacementMove), so a room clash at a time is part of that time's
   verdict, and the report then points at R. A time lock or another
   scenario's section refuses before anything is read; an English section
   goes to its pattern chooser (its move preview is a place verdict, blind to
   what leaving the old pattern does). */
const MOVE_WORDS = IS_AR ? {
  action: 'نقل…', title: 'نقل',
  onlyThis: 'هذا اللقاء فقط:', othersStay: 'تبقى لقاءات الشعبة الأخرى في أماكنها.',
  roomStays: c => `وتبقى قاعته ${c}.`, online: 'وهو عن بُعد ولا يحتاج إلى قاعة.', noRoomYet: 'وليست له قاعة بعد.',
  now: 'الآن', legend: 'أوقات أخرى في الجدول، الأفضل أولاً',
  loading: 'جارٍ البحث عن الأوقات…', empty: 'لا يوجد وقت آخر من هذا النوع في الجدول.', failed: 'تعذّر تحميل الأوقات.',
  stale: 'تغيّر الجدول منذ قراءة هذه الأوقات.',
  noClash: 'لا تعارض', ownSection: 'لقاء آخر لهذه الشعبة في هذا الوقت.',
  blockedNoPair: n => pluralAr(n, { one: 'لا يجد طالب واحد شعبتين بلا تعارض', two: 'لا يجد طالبان شعبتين بلا تعارض', few: 'لا يجد {n} طلاب شعبتين بلا تعارض', many: 'لا يجد {n} طالباً شعبتين بلا تعارض', other: 'لا يجد {n} طالب شعبتين بلا تعارض' }),
  more: n => pluralAr(n, { one: 'وبند آخر', two: 'وبندان آخران', few: 'و{n} بنود أخرى', many: 'و{n} بنداً آخر', other: 'و{n} بند آخر' }),
  chosen: text => `المختار: ${text}`,
  progress: 'جارٍ النقل…',
  changed: 'تغيّرت هذه الشعبة أثناء فتح القائمة. لم يُنقل شيء.', notSaved: 'لم يُحفظ النقل.',
  roomHint: 'اضغط R على البطاقة لتغيير قاعتها.', findingPatterns: 'جارٍ البحث عن الأنماط…',
} : {
  action: 'Move…', title: 'Move',
  onlyThis: 'This meeting only:', othersStay: "The section's other meetings stay where they are.",
  roomStays: c => `Its room stays ${c}.`, online: 'It is online and needs no room.', noRoomYet: 'It has no room yet.',
  now: 'Now', legend: 'Other times on the grid, best first',
  loading: 'Finding times…', empty: 'No other time of this kind is on the grid.', failed: 'The times could not be loaded.',
  stale: 'The timetable changed since these times were read.',
  noClash: 'No clash found', ownSection: 'Another meeting of this section is at this time.',
  blockedNoPair: n => `leaves ${n === 1 ? '1 student' : `${n} students`} with no clash-free pair of sections`,
  more: n => (n === 1 ? 'and 1 more' : `and ${n} more`),
  chosen: text => `Chosen: ${text}`,
  progress: 'Moving…',
  changed: 'This section changed while the list was open. Nothing was moved.', notSaved: 'The move was not saved.',
  roomHint: 'Press R on the card to change its room.', findingPatterns: 'Finding patterns…',
};
// The same words as the room dialog's where the two say the same thing.
Object.assign(MOVE_WORDS, { serverBusy: ROOM_WORDS.serverBusy, retry: ROOM_WORDS.retry, gone: ROOM_WORDS.gone, checkAgain: ROOM_WORDS.checkAgain });

/* The dialog's session, as the room dialog's: the meeting, what it read and
   what is chosen. `snapshot` is what its times were read for (null until
   they arrive); `seen`, the meeting as it was last on the board (its title
   once it is gone); `words`, what the status line says about the list. */
const MOVE = {
  token: 0, read: 0, placementId: null, scenarioId: null, boardId: null, origin: '', snapshot: null, seen: null,
  state: 'loading', answer: null, failure: null, choice: '', picked: false, version: null, pending: false,
  blocked: '', held: '', view: '', words: '', drawn: null, prefer: [],
};
function moveDialogOpen() {
  return Boolean(window.UXControls?.dialog?.isOpen($('twMoveDialog')));
}
function movePlacement() {
  if (TW.scenarioId !== MOVE.scenarioId || TW.boardId !== MOVE.boardId || TW.loadedBoardId !== MOVE.boardId) return null;
  return TW.placements.find(row => row.id === MOVE.placementId) || null;
}
const moveDataKey = () => [TW.scenarioId, TW.boardId, TW.loadedBoardId, TW.placements, TW.dataVersion];
const moveReadOutdated = () => MOVE.version != null && MOVE.version !== TW.dataVersion;
/* What the times were read for, taken as they arrive: the meeting's day,
   start and end as the server had them (the answer's own placement: the
   board may not have caught up with a write yet), with the scenario, the
   board and the meeting's lock and claim as the page has them. */
function moveSnapshotOf(p, read = {}) {
  return { scenarioId: TW.scenarioId, boardId: TW.boardId, id: p.id, day: String(read.day || p.day || '').toUpperCase(),
    start: String(read.start || p.start_time || ''), end: String(read.end || p.end_time || ''),
    locked: Boolean(p.is_locked), shared: Boolean(p.shared_with_other_scenario) };
}
/* Whether the meeting is not, now, what its times were read for: another
   scenario or board, the meeting gone, another day, start or end, or a lock
   or another scenario's claim since. A commit stops on any of them. */
function moveSnapshotChanged() {
  const s = MOVE.snapshot;
  if (!s || TW.scenarioId !== s.scenarioId || TW.boardId !== s.boardId || TW.loadedBoardId !== s.boardId) return true;
  const p = TW.placements.find(row => row.id === s.id);
  if (!p) return true;
  return String(p.day || '').toUpperCase() !== s.day || p.start_time !== s.start || p.end_time !== s.end
    || Boolean(p.is_locked) !== s.locked || Boolean(p.shared_with_other_scenario) !== s.shared;
}
/* The gate's refusals that belong to the meeting itself (a lock, another
   scenario's section), as they stand now. */
function moveRefusal(p) {
  const refusal = p ? cardActionRefusal('move', p) : '';
  return refusal && ['external', 'locked'].includes(refusal.code) ? refusal : null;
}
// Full names in English; Friday and Saturday too (a parked meeting, 6e).
const moveDayWord = day => dayText(day, { long: true });
const moveKey = candidate => `${candidate.day}|${candidate.start}`;
const moveChoosable = candidate => !candidate.verdict?.own_section_meeting;
/* The candidates in the verdict's order (verdict_rank), not the legacy one. */
function rankedMoves(answer) {
  const rank = candidate => (Number.isFinite(Number(candidate.verdict_rank)) && candidate.verdict_rank !== null ? Number(candidate.verdict_rank) : Infinity);
  return (answer?.candidates || []).map((candidate, index) => ({ candidate, index }))
    .sort((a, b) => (rank(a.candidate) - rank(b.candidate)) || (a.index - b.index))
    .map(entry => entry.candidate);
}
function chosenMove() {
  if (!MOVE.choice) return null;
  return rankedMoves(MOVE.answer).find(candidate => moveChoosable(candidate) && moveKey(candidate) === MOVE.choice) || null;
}

/* A verdict in words: its lead and the kinds it names (context kinds only
   when it holds nothing worse), or "No clash found". */
function moveVerdictWords(verdict) {
  if (!verdict) return '';
  if (verdict.severity === 'ok') return MOVE_WORDS.noClash;
  const items = (verdict.items || []).filter(item => ISSUE_KINDS[item.issue_kind]);
  const weighed = items.filter(item => item.severity !== 'info');
  const kinds = [...new Set((weighed.length ? weighed : items).map(item => item.issue_kind))];
  const lead = TONE_LEAD[verdict.severity] || '';
  return kinds.length ? `${lead}: ${kinds.map(issueKindLabel).join(', ')}` : lead;
}
/* One item of a verdict as a line (HTML): what it is, who or what it meets,
   where (a board other than `boardId` named), when, and how many students
   it costs. Move's lines and Place's (5f) alike. */
/* "This time is outside Dr A's teaching times", the name isolated (no Arabic
   verb is inflected: an instructor has no recorded gender). */
const teacherRuleHtml = name => {
  const who = name ? `<bdi>${esc(name)}</bdi>` : '';
  if (IS_AR) return who ? `هذا الوقت خارج أوقات تدريس ${who}` : 'هذا الوقت خارج أوقات تدريس المدرّس';
  return who ? `This time is outside ${who}’s teaching times` : 'This time is outside the teacher’s teaching times';
};
function moveDetailHtml(item, boardId = MOVE.boardId) {
  const label = esc(issueKindLabel(item.issue_kind));
  if (item.issue_kind === 'blocked') return label;
  if (item.issue_kind === 'teacherRule') return `${label}: ${teacherRuleHtml(item.teacher)}`;
  const other = item.other || {};
  const course = `<bdi>${esc([other.course_code, other.section].filter(Boolean).join(' '))}</bdi>`;
  const board = other.board_label ? ` (<bdi>${esc(other.board_label)}</bdi>)` : '';
  const elsewhere = other.board_id != null && String(other.board_id) !== String(boardId) ? board : '';
  const when = other.day ? `${esc(dayName(other.day))} <bdi dir="ltr">${esc(other.start || '')}–${esc(other.end || '')}</bdi>` : '';
  const count = n => (n === null || n === undefined || !Number.isFinite(Number(n)) ? '' : Number(n));
  const parts = [];
  if (item.issue_kind === 'instructor' || item.issue_kind === 'instructorElsewhere') {
    parts.push(`${item.teacher ? `<bdi>${esc(item.teacher)}</bdi> — ` : ''}${course}${elsewhere}`, when);
  } else if (item.issue_kind === 'room' || item.issue_kind === 'roomElsewhere') {
    parts.push(`${item.room ? `<bdi>${esc(item.room)}</bdi> — ` : ''}${course}${elsewhere}`, when);
  } else if (item.issue_kind === 'crossBoard' || item.issue_kind === 'crossBoardMinor') {
    const students = count(item.students);
    parts.push(`${course}${board}`, when, students === '' ? '' : esc(studentsNeedBoth(students)));
  } else {
    // time and softOverlap; an H15 effect counts the students it leaves
    // with no clash-free pair.
    const effect = item.source === 'h15_effect';
    const students = count(effect ? item.blocked_students : item.students);
    parts.push(`${course}${elsewhere}`, when, students === '' ? '' : esc(effect ? MOVE_WORDS.blockedNoPair(students) : studentsNeedBoth(students)));
  }
  return `${label}: ${parts.filter(Boolean).join(' · ')}`;
}
/* At most three lines, then how many more the verdict holds. `lead(item)`
   opens a line (Place's: the meeting it belongs to). */
function moveLines(verdict, id, { boardId = MOVE.boardId, lead = () => '' } = {}) {
  const items = (verdict?.items || []).filter(item => ISSUE_KINDS[item.issue_kind]);
  const shown = items.slice(0, 3);
  const lines = shown.map((item, index) => ({ id: `${id}-d${index}`, html: `${lead(item)}${moveDetailHtml(item, boardId)}` }));
  const rest = items.length - shown.length + (Number(verdict?.more) || 0);
  if (rest > 0) lines.push({ id: `${id}-more`, html: esc(MOVE_WORDS.more(rest)) });
  return lines;
}
const moveLinesHtml = lines => lines.map(line => `<span class="ux-choice-desc" id="${line.id}">${line.html}</span>`).join('');
const moveToneIcon = tone => (tone ? `<span class="ux-tone-icon" data-tone="${esc(tone)}" aria-hidden="true"></span>` : '');

function moveSubHtml(p) {
  const W = MOVE_WORDS;
  const when = `${esc(moveDayWord(p.day))} <bdi dir="ltr">${esc(p.start_time)}–${esc(p.end_time)}</bdi>`;
  // "This meeting only" where the section has other meetings to stay put.
  const parts = [(p.meetings || []).length > 1 ? `${esc(W.onlyThis)} ${when}. ${esc(W.othersStay)}` : `${when}.`];
  const noRoom = p.room_state === 'unassigned' || p.room_state === 'unset' || p.room === 'UNASSIGNED' || !String(p.room || '').trim();
  if (p.is_online) parts.push(esc(W.online));
  else if (p.needs_room !== false) parts.push(noRoom ? esc(W.noRoomYet) : W.roomStays(`<bdi>${esc(p.room)}</bdi>`));
  return parts.join(' ');
}

/* What the dialog shows: the meeting gone, refused now (a lock or another
   scenario's claim since it opened), the read's state, or its times — stale
   once the data moved (a write since they were asked for) or the meeting is
   not what they were read for. */
function moveDialogView() {
  const live = movePlacement();
  if (live) MOVE.seen = live;
  const p = live || MOVE.seen;
  if (!live) return { state: 'gone', p };
  const refusal = moveRefusal(live);
  if (refusal) return { state: 'refused', p, refusal };
  if (MOVE.state !== 'ready') return { state: MOVE.state, p };
  if (moveReadOutdated() || moveSnapshotChanged()) return { state: 'stale', p };
  return { state: (MOVE.answer?.candidates || []).length ? 'ready' : 'empty', p };
}
const moveGoneFailure = failure => failure?.code === 'NOT_FOUND' || failure?.status === 404;
function moveFailureWords(failure) {
  if (moveGoneFailure(failure)) return MOVE_WORDS.gone;
  return failure?.code === 'SERVER_BUSY' || failure?.status === 503 ? MOVE_WORDS.serverBusy : MOVE_WORDS.failed;
}
function moveViewWords(view) {
  return {
    loading: MOVE_WORDS.loading, error: moveFailureWords(MOVE.failure), gone: MOVE_WORDS.gone, refused: view.refusal?.text || '',
    stale: MOVE_WORDS.stale, empty: MOVE_WORDS.empty,
  }[view.state] || '';
}

/* The body: "Now" (the meeting's own time and its verdict), then the other
   times, best first; a time where the section already meets is a row with
   its reason, never a radio. Every other state is its words in the status
   line (above the body), with its way on here. */
function moveDialogHtml(view) {
  const W = MOVE_WORDS;
  if (view.state === 'loading') return '<div class="ux-choice-list" id="twMoveChoices" aria-busy="true"></div>';
  if (view.state === 'stale') {
    return `<p class="tw-move-action"><button type="button" class="btn btn-sm btn-neutral" data-tw-move-recheck data-focus-key="move-recheck">${esc(W.checkAgain)}</button></p>`;
  }
  if (view.state === 'error') {
    return moveGoneFailure(MOVE.failure) ? ''
      : `<p class="tw-move-action"><button type="button" class="btn btn-sm btn-neutral" data-tw-move-retry data-focus-key="move-retry">${esc(W.retry)}</button></p>`;
  }
  if (view.state !== 'ready' && view.state !== 'empty') return '';
  const p = view.p;
  const now = MOVE.answer?.current_verdict || null;
  const nowLines = moveLines(now, 'twMoveNow');
  let html = `<div class="ux-choice ux-choice-static tw-move-now"${now ? ` data-tone="${esc(now.severity)}"` : ''}>`
    + `<span class="ux-choice-title">${moveToneIcon(now?.severity)}<span>${esc(W.now)}</span>`
    + `<span>${esc(moveDayWord(p.day))} <bdi dir="ltr">${esc(p.start_time)}–${esc(p.end_time)}</bdi></span>`
    + `<span class="tw-move-verdict">${esc(moveVerdictWords(now))}</span></span>${moveLinesHtml(nowLines)}</div>`;
  if (view.state === 'empty') return html;
  const rows = rankedMoves(MOVE.answer).map((candidate, index) => {
    const id = `twMoveRow${index}`;
    const key = moveKey(candidate);
    const time = `${esc(moveDayWord(candidate.day))} <bdi dir="ltr">${esc(candidate.start)}–${esc(candidate.end)}</bdi>`;
    if (!moveChoosable(candidate)) {
      return `<div class="ux-choice ux-choice-static"><span class="ux-choice-title"><span>${time}</span></span>`
        + `<span class="ux-choice-desc">${esc(W.ownSection)}</span></div>`;
    }
    const verdict = candidate.verdict || null;
    const lines = moveLines(verdict, id);
    return `<label class="ux-choice"${verdict ? ` data-tone="${esc(verdict.severity)}"` : ''}>`
      + `<input type="radio" name="twMoveChoice" value="${esc(key)}" data-focus-key="move-choice:${esc(key)}" aria-labelledby="${id}-time"`
      + ` aria-describedby="${[`${id}-verdict`, ...lines.map(line => line.id)].join(' ')}"${key === MOVE.choice ? ' checked' : ''}>`
      + `<span class="ux-choice-title">${moveToneIcon(verdict?.severity)}<span id="${id}-time">${time}</span>`
      + `<span class="tw-move-verdict" id="${id}-verdict">${esc(moveVerdictWords(verdict))}</span></span>${moveLinesHtml(lines)}</label>`;
  }).join('');
  return `${html}<fieldset class="ux-field"><legend class="ux-field-label">${esc(W.legend)}</legend>`
    + `<div class="ux-choice-list" id="twMoveChoices" data-ux-submit>${rows}</div></fieldset>`;
}

/* The whole dialog from MOVE and the board, through the global redraw (the
   same content leaves the nodes, and the keyboard, alone). Until the user
   chooses, the choice is the time a suggestion asked for (`prefer`, Suggest
   moves) while it can be chosen, else the best time that can be chosen. */
function drawMoveDialog() {
  const body = $('twMoveBody');
  if (!body || MOVE.placementId == null) return;
  const view = moveDialogView();
  MOVE.view = view.state;
  MOVE.words = moveViewWords(view);
  if (!MOVE.picked) {
    const keys = view.state === 'ready' ? rankedMoves(MOVE.answer).filter(moveChoosable).map(moveKey) : [];
    MOVE.choice = MOVE.prefer.find(key => keys.includes(key)) || keys[0] || '';
  }
  setDialogHead('twMoveTitle', `${esc(MOVE_WORDS.title)} <bdi>${esc(view.p.course_code)}</bdi> <bdi>${esc(view.p.section)}</bdi>`);
  setDialogHead('twMoveSub', moveSubHtml(view.p));
  const html = moveDialogHtml(view);
  if (window.UXControls?.redraw) window.UXControls.redraw(body, html);
  else body.innerHTML = html;
  body.querySelectorAll('input[name="twMoveChoice"]').forEach(radio => { radio.checked = radio.value === MOVE.choice; });
  // The keyboard on a row the dialog (not the user) chose goes with its choice.
  if (!MOVE.picked && document.activeElement?.matches('#twMoveBody input[name="twMoveChoice"]')) {
    body.querySelector('input[name="twMoveChoice"]:checked')?.focus({ preventScroll: true });
  }
  MOVE.drawn = moveDataKey();
  syncMoveDialog();
}

/* Commit, its note and the status line, in place (cheap: it runs with every
   control sync). Times asked for before the data moved are asked for again
   at once while the user has chosen none of them and nothing is being
   moved; a choice made from them waits for Check again. Commit is held
   until a time can be moved to; it is off while the page cannot write, and
   the note says why, in the order the page's holds come (published, a
   planner job, busy), else what the chosen time will bring. */
function syncMoveDialog() {
  if (!moveDialogOpen()) return;
  // Shown as gone (a scenario reload takes every meeting off the board for a
  // moment): times read before it left are out of date if it comes back.
  if (MOVE.view === 'gone') MOVE.version = -1;
  const live = movePlacement();
  if (!MOVE.pending && moveReadOutdated() && !MOVE.picked && live && !moveRefusal(live)) {
    readMoveCandidates();
    return;
  }
  if (MOVE.held && writeHold() !== MOVE.held) {
    MOVE.held = '';
    dialogSay($('twMoveDialog'), '');
  }
  if (!MOVE.drawn || moveDataKey().some((value, i) => value !== MOVE.drawn[i])) {
    drawMoveDialog();
    return;
  }
  const chosen = chosenMove();
  const held = MOVE.view !== 'ready' || !chosen || MOVE.pending || Boolean(MOVE.blocked);
  const commit = $('twMoveCommit');
  commit.toggleAttribute('data-tw-hold', held);
  commit.disabled = held || !workspaceCanEdit();
  const hold = writeHold();
  const note = MOVE.pending ? '' : hold ? REFUSAL[hold] : held || !chosen.verdict ? '' : MOVE_WORDS.chosen(moveVerdictWords(chosen.verdict));
  const line = $('twMoveNote');
  if (line.textContent !== note) line.textContent = note;
  const words = MOVE.pending ? MOVE_WORDS.progress : MOVE.words;
  const status = $('twMoveStatus');
  if (status.textContent !== words) status.textContent = words;
  // The list is busy while the move is out; the status lines are not.
  $('twMoveDialog').querySelectorAll('.ux-choice-list[data-ux-submit]').forEach(list => {
    if (MOVE.pending) list.setAttribute('aria-busy', 'true');
    else list.removeAttribute('aria-busy');
  });
}

/* Opened from a card (M) or from Selection; `origin` names where the
   keyboard goes back to at close; `prefer` (day|start) the time chosen
   first, if the dialog offers it, or several, the best first. Any open
   dialog first, then the gate,
   then an English section's own route (its chooser, after "Finding
   patterns…"), then the dialog and its read. */
function openMoveDialog(p, { origin = '', prefer = '' } = {}) {
  if (anyDialogOpen()) return false;
  const refusal = cardActionRefusal('move', p);
  if (refusal) {
    notify.warning(refusal.text);
    return false;
  }
  if (globalThis.TimetableMeetingPolicy?.isEnglish(p)) {
    // The chooser saves as soon as a pattern is chosen: it waits for the page.
    if (!workspaceCanEdit()) {
      notify.warning(REFUSAL.busy);
      return false;
    }
    announceBoard(MOVE_WORDS.findingPatterns);
    chooseEnglishWorkspacePattern({ type: 'move', placement_id: p.id });
    return true;
  }
  const dialog = $('twMoveDialog');
  if (!dialog || !window.UXControls?.dialog) return false;
  Object.assign(MOVE, {
    token: MOVE.token + 1, placementId: p.id, scenarioId: TW.scenarioId, boardId: TW.boardId, origin, snapshot: null, seen: p,
    state: 'loading', answer: null, failure: null, choice: '', picked: false, version: null, pending: false,
    blocked: '', held: '', view: '', words: '', drawn: null, prefer: [].concat(prefer || []),
  });
  const alert = $('twMoveAlert');
  if (alert) { alert.textContent = ''; alert.hidden = true; }
  // What it is about, for the words a write of another meeting says in it.
  dialog.dataset.twAbout = `placement:${p.id}`;
  drawMoveDialog();
  if (!window.UXControls.dialog.open(dialog, { initialFocus: () => $('twMoveBody'), returnFocus: () => resolveOrigin(origin) })) return false;
  readMoveCandidates();
  return true;
}

/* The times, drawn if the answer is still this session's latest read, and
   what they were read for (the snapshot a commit checks), taken as they
   arrive. A new list is a new choice. The keyboard then goes from the body
   to the chosen row, unless the user has moved it. */
async function readMoveCandidates({ fresh = false } = {}) {
  const session = MOVE.token;
  const read = ++MOVE.read;
  Object.assign(MOVE, { state: 'loading', answer: null, failure: null, choice: '', picked: false, version: TW.dataVersion, snapshot: null });
  drawMoveDialog();
  const id = MOVE.placementId;
  const answer = await previewRead(`slot|${id}`, `/ops/tw/placements/${id}/slot-candidates/?verdict=1&offer=manual`, { fresh });
  if (session !== MOVE.token || read !== MOVE.read || !moveDialogOpen()) return;
  const live = movePlacement();
  if (answer.data) Object.assign(MOVE, { state: 'ready', answer: answer.data, snapshot: live ? moveSnapshotOf(live, answer.data.placement) : null });
  else Object.assign(MOVE, { state: 'error', failure: answer });
  drawMoveDialog();
  const body = $('twMoveBody');
  if (document.activeElement === body) body.querySelector('input[name="twMoveChoice"]:checked')?.focus({ preventScroll: true });
}

/* The data changed since the times were read: read the board, then the
   times (fresh), the choice made from the old ones dropped. A meeting the
   board then shows gone or refused is read by itself once it is back and
   free (its times count as out of date until then). */
async function checkMoveAgain() {
  const session = MOVE.token;
  Object.assign(MOVE, { state: 'loading', version: null, picked: false });
  drawMoveDialog();
  if (TW.boardId) await selectBoard(TW.boardId);
  if (session !== MOVE.token || !moveDialogOpen()) return;
  const live = movePlacement();
  if (!live || moveRefusal(live)) {
    MOVE.version = -1;
    drawMoveDialog();
    return;
  }
  readMoveCandidates({ fresh: true });
}

/* Move to this time. Nothing is sent when the meeting is not what its times
   were read for. A refusal is said in the dialog; one that asking again
   cannot change (a lock, another scenario's section, published, gone)
   holds Commit; a failure that does not say whether the move happened reads
   the board, whose answer then stops a second move if it did. On success the
   dialog closes, the board's tab stop moves to the card, the board is read
   again, and the report follows (with R's hint when the time's verdict had
   a room clash: the meeting kept its room). Escape while the write is out
   closes the dialog; the write still ends, and says how where the user is
   (dialogSay, reportEdit). */
const MOVE_FINAL_REFUSALS = ['PLACEMENT_LOCKED', 'PLACEMENT_EXTERNALLY_OWNED', 'SCENARIO_PUBLISHED', 'NOT_FOUND'];
async function commitMove() {
  const dialog = $('twMoveDialog');
  if (!moveDialogOpen() || MOVE.pending) return;
  if (moveSnapshotChanged()) {
    dialogSay(dialog, MOVE_WORDS.changed);
    drawMoveDialog();
    return;
  }
  const p = movePlacement();
  const chosen = chosenMove();
  if (!p || !chosen || MOVE.view !== 'ready' || MOVE.blocked) return;
  const session = MOVE.token;
  const at = { scenarioId: TW.scenarioId, boardId: TW.boardId };
  const about = { key: `placement:${p.id}`, name: `${isolatedText(p.course_code)} ${isolatedText(p.section)}` };
  const hint = (chosen.verdict?.items || []).some(item => item.issue_kind === 'room') ? MOVE_WORDS.roomHint : '';
  const target = { day: chosen.day, start_time: chosen.start, end_time: chosen.end };
  // The keyboard goes to the chosen time before Commit turns off under it.
  dialog.querySelector('input[name="twMoveChoice"]:checked')?.focus({ preventScroll: true });
  MOVE.pending = true;
  dialogSay(dialog, '');
  syncMoveDialog();
  const result = await commitPlacementMove(p.id, target, { dialog });
  if (session === MOVE.token) MOVE.pending = false;
  if (result.code) {
    const known = {
      PLACEMENT_LOCKED: REFUSAL.locked, PLACEMENT_EXTERNALLY_OWNED: REFUSAL.external, PLACEMENT_DUPLICATE: MOVE_WORDS.ownSection,
      SCENARIO_PUBLISHED: REFUSAL.published, SCENARIO_BUSY: REFUSAL.busy, NOT_FOUND: MOVE_WORDS.gone,
      published: REFUSAL.published, job: REFUSAL.job, busy: REFUSAL.busy,
    }[result.code];
    // The meeting this session is about (a later one too, opened while the
    // write was out): a refusal asking again cannot change holds Commit.
    if (MOVE.placementId === p.id && MOVE_FINAL_REFUSALS.includes(result.code)) MOVE.blocked = result.code;
    // The page's own hold (dialogWrite's check): it ends by itself, and its
    // words go with it.
    if (['published', 'job', 'busy'].includes(result.code)) MOVE.held = result.code;
    dialogSay(dialog, known || MOVE_WORDS.notSaved, 'warning', about);
    syncMoveDialog();
    if (!known && TW.scenarioId === at.scenarioId && TW.boardId === at.boardId) await selectBoard(at.boardId);
    return;
  }
  if (session === MOVE.token) window.UXControls.dialog.close(dialog, 'close');
  boardNav?.active(cardStop(p.id));
  if (TW.scenarioId === at.scenarioId) await selectBoard(TW.boardId);
  updateUndoRedoButtons();
  reportEdit(movedWords(target.day, target.start_time, target.end_time), [p.id], { dialog, about, hint, data: result.data });
}

(function wireMoveDialog() {
  const dialog = $('twMoveDialog');
  if (!dialog) return;
  // A <form method="dialog"> closes itself on submit: the page commits, and
  // closes it once the meeting has moved.
  $('twMoveForm').addEventListener('submit', event => {
    event.preventDefault();
    commitMove();
  });
  dialog.addEventListener('change', event => {
    if (event.target.name !== 'twMoveChoice') return;
    Object.assign(MOVE, { choice: event.target.value, picked: true });
    syncMoveDialog();
  });
  dialog.addEventListener('click', event => {
    if (!event.target.closest) return;
    if (event.target.closest('[data-tw-move-retry]')) readMoveCandidates({ fresh: true });
    else if (event.target.closest('[data-tw-move-recheck]')) checkMoveAgain();
  });
})();

/* Selection's Move…: none for an English section (it has "Change section
   pattern"); drawn off, with its reason in #twSelActionNote, while the gate
   holds it. Opening only reads, so a write in flight never holds it. */
function moveActionHtml(p) {
  if (globalThis.TimetableMeetingPolicy?.isEnglish(p)) return '';
  const refusal = cardActionRefusal('move', p);
  return `<button type="button" class="btn btn-sm btn-neutral" data-tw-action="move" data-focus-key="move" data-placement-id="${p.id}" aria-haspopup="dialog"`
    + `${refusal ? ' disabled data-tw-hold aria-describedby="twSelActionNote"' : ''}>${esc(MOVE_WORDS.action)}</button>`;
}

/* ── Suggest moves (step 2 of the best seating) ──
   Which one meeting, moved to which time, lets the most students be seated,
   in #twSuggestDialog, from Optimise ▾ → Suggest moves…: the server ranks every
   single-meeting move of the scenario by the proven-best seating after it
   (/scenarios/<id>/move-suggestions/, timetable_move_suggestions), group by
   group of the score's goals (at-risk first), each row with the Move
   dialog's own verdict for its time. Read only: a row's Move… closes this
   dialog and opens the Move dialog on that meeting with that time chosen,
   and nothing changes until the meeting is moved there. A locked meeting is
   listed only under "Any meeting" (its lock is the cost), and its row shows
   the card instead. The answer is kept for the data version it was read at,
   and a read in flight is joined, so the dialog opens again at once until
   something is written; Check again always reads afresh. */
const SUGGEST_WORDS = IS_AR ? {
  loading: 'جارٍ وزن كل نقلة للقاء واحد… قد يستغرق ذلك نصف دقيقة.',
  failed: 'تعذّر حساب الاقتراحات.', gone: 'لم يعد هذا السيناريو موجوداً.',
  stale: 'تغيّر الجدول منذ وزن هذه النقلات.',
  reasons: {
    no_placements: 'لا شيء موضوع في هذا السيناريو بعد.',
    no_student_demand: 'لا يحتاج أي طالب إلى مقعد في مقررات هذا السيناريو.',
    too_large: 'لا تُرتَّب أي نقلة: طرق التوزيع أكثر من أن تُفحص.',
    out_of_time: 'لم يُثبت أفضل توزيع لهذا الجدول في الوقت المتاح، فلم تُرتَّب أي نقلة.',
    not_proven: 'تعذّر إثبات أفضل توزيع لهذا الجدول، فلم تُرتَّب أي نقلة.',
    assessment_failed: 'تعذّر الحساب الدقيق، فلم تُرتَّب أي نقلة.',
  },
  now: 'أفضل توزيع الآن', which: 'اللقاءات', any: 'أي لقاء', unlocked: 'غير المقفلة فقط',
  counts: {
    high_risk: 'معرضون للخطر بلا مقعد', required: 'أساسية بلا مقعد', flexible: 'مرنة بلا مقعد',
    tier_a_students: 'طلاب معرضون للخطر بلا مقعد', students: 'طلاب بلا مقعد', total: 'بلا مقعد',
  },
  groups: {
    high_risk: 'عدد أقل من الطلاب المعرضين للخطر بلا مقعد', required: 'عدد أقل من الطلبات الأساسية بلا مقعد',
    flexible: 'عدد أقل من الطلبات المرنة بلا مقعد', students: 'عدد أقل من الطلاب بلا مقعد', total: 'عدد أقل من الطلبات بلا مقعد',
  },
  above: 'كل نقلة هنا تترك أعداد المجموعات السابقة دون تغيير.',
  none: 'لا توجد نقلة واحدة تخفض هذا العدد.',
  t1: 'طلبات مقررات التخصص', t2: 'المقررات المشتركة فوق الحد',
  locked: 'الوقت مقفل', lockedNote: 'وقت هذا اللقاء مقفل: افتح القفل أولاً لنقله.', show: 'عرض على اللوحة',
  incomplete: 'انتهى الوقت قبل وزن كل النقلات: كل نقلة معروضة مُثبتة، لكن قد توجد نقلة أفضل.',
  weighed: (meetings, moves, seconds) => `وُزنت النقلات: اللقاءات ${suggestCount(meetings)} · النقلات ${suggestCount(moves)}${seconds ? ` · ${seconds} ث` : ''}.`,
  notWeighed: 'لقاءات لم تُوزن',
  excluded: { policy: 'الإنجليزية (تُنقل بأنماطها)', external: 'لسيناريو آخر', shared_boards: 'على أكثر من لوحة', parked: 'خارج أيام الأسبوع' },
  goneNow: 'لم يعد هذا اللقاء في الجدول.',
  laneAlone: `هذا اللقاء غير معروض ما دام مسارٌ معروضاً وحده: اختر «${LANE_WORDS.all}» لرؤيته.`,
  notDrawn: 'هذا اللقاء غير معروض على اللوحة الآن.',
} : {
  loading: 'Weighing every move of one meeting… This can take half a minute.',
  failed: 'The suggestions could not be worked out.', gone: 'This scenario no longer exists.',
  stale: 'The timetable changed since these moves were weighed.',
  reasons: {
    no_placements: 'Nothing is placed in this scenario yet.',
    no_student_demand: "No student needs a seat in this scenario's courses.",
    too_large: 'No move is ranked: there are too many ways to seat the students to check.',
    out_of_time: 'The best seating of this timetable was not proven in the time allowed, so no move is ranked.',
    not_proven: 'The best seating of this timetable could not be proven, so no move is ranked.',
    assessment_failed: 'The exact count failed, so no move is ranked.',
  },
  now: 'Best seating now', which: 'Meetings', any: 'Any meeting', unlocked: 'Unlocked only',
  counts: {
    high_risk: 'At-risk unseated', required: 'Required unseated', flexible: 'Flexible unseated',
    tier_a_students: 'At-risk students unseated', students: 'Students unseated', total: 'Unseated',
  },
  groups: {
    high_risk: 'Fewer at-risk students unseated', required: 'Fewer required requests unseated',
    flexible: 'Fewer flexible requests unseated', students: 'Fewer students unseated', total: 'Fewer requests unseated',
  },
  above: 'Each move here leaves the counts of the groups above unchanged.',
  none: 'No single move lowers this.',
  t1: 'Major-course requests', t2: 'Shared foundations over tolerance',
  locked: 'Time locked', lockedNote: 'This meeting’s time is locked: unlock it first to move it.', show: 'Show on the board',
  incomplete: 'Time ran out before every move was weighed: each move listed is proven, but a better one may exist.',
  // The plural follows the number, never its digits in the browser's locale.
  weighed: (meetings, moves, seconds) => `Weighed ${suggestCount(meetings)} ${Number(meetings) === 1 ? 'meeting' : 'meetings'} and ${suggestCount(moves)} ${Number(moves) === 1 ? 'move' : 'moves'}${seconds ? ` in ${seconds} s` : ''}.`,
  notWeighed: 'Meetings not weighed',
  excluded: { policy: 'English (moves by its patterns)', external: "another scenario's", shared_boards: 'on more than one board', parked: 'parked off the week' },
  goneNow: 'This meeting is no longer in the timetable.',
  laneAlone: `This meeting is not drawn while a lane is shown alone: choose “${LANE_WORDS.all}” to see it.`,
  notDrawn: 'This meeting is not drawn on the board now.',
};
Object.assign(SUGGEST_WORDS, { serverBusy: ROOM_WORDS.serverBusy });

/* The counts each layout shows and its groups, in the score's order. A row
   changes no count of the groups above its own, so the counts it changes are
   the ones it shows. Tiered `total` is required plus flexible: not shown. */
const SUGGEST_LAYOUTS = {
  tiered: { counts: ['high_risk', 'required', 'flexible'], groups: ['high_risk', 'required', 'flexible'] },
  legacy: { counts: ['tier_a_students', 'students', 'total'], groups: ['students', 'total'] },
};

/* The dialog's session: the scenario and the data version its answer was
   read at, the read's state, the list shown (`best`: any meeting, or
   `unlocked`), and `flight`, the read itself (joined while in flight, kept
   for its version once it answered). */
const SUGGEST = { token: 0, scenarioId: null, version: null, state: 'loading', answer: null, failure: null, list: 'best', flight: null, drawn: null };
function suggestDialogOpen() {
  return Boolean(window.UXControls?.dialog?.isOpen($('twSuggestDialog')));
}
const suggestCount = value => (Number.isFinite(value) ? value.toLocaleString('en-US') : '—');
const suggestArrow = () => (IS_AR ? '←' : '→');
// What a redraw follows on its own; the dialog's own changes draw it at once.
const suggestDataKey = () => [TW.scenarioId, TW.dataVersion];

/* One read per scenario and data version: a second open joins the one in
   flight, and an answer is kept (a failure is not); `fresh` (Check again)
   asks again once the last read has answered. Answers {data} or {code,
   status, message} (the server's own words for a refusal it explains). */
function suggestRead(scenarioId, { fresh = false } = {}) {
  const version = TW.dataVersion;
  const known = SUGGEST.flight;
  if (known && known.scenarioId === scenarioId && known.version === version && (!known.settled || (!fresh && known.result?.data))) return known.promise;
  const flight = { scenarioId, version, settled: false, result: null, promise: null };
  let failure = null;
  flight.promise = twFetch(`/ops/tw/scenarios/${scenarioId}/move-suggestions/`, {
    _quiet: true,
    _onError: (body, status) => {
      failure = { code: body?.error?.code || body?.code || (status ? String(status) : 'NETWORK'), status, message: String(body?.error?.message || '') };
      return true;
    },
  }).then(data => {
    flight.settled = true;
    flight.result = data ? { data } : (failure || { code: 'NETWORK', status: 0, message: '' });
    return flight.result;
  });
  SUGGEST.flight = flight;
  return flight.promise;
}

/* What the dialog shows: the read's state, then its answer, stale once the
   data moved since it was read (a write here) or the scenario changed. */
function suggestView() {
  if (SUGGEST.scenarioId !== TW.scenarioId) return 'stale';
  if (SUGGEST.state !== 'ready') return SUGGEST.state;
  if (SUGGEST.version !== TW.dataVersion) return 'stale';
  return SUGGEST.answer?.available ? 'ready' : 'unavailable';
}
function suggestStatusWords(view) {
  const W = SUGGEST_WORDS;
  if (view === 'loading') return W.loading;
  if (view === 'stale') return W.stale;
  if (view === 'unavailable') return W.reasons[SUGGEST.answer?.reason] || W.failed;
  if (view === 'error') {
    const failure = SUGGEST.failure || {};
    if (failure.code === 'NOT_FOUND' || failure.status === 404) return W.gone;
    if (failure.code === 'SERVER_BUSY' || failure.status === 503) return W.serverBusy;
    // A refusal the server words for the page (an English section with no
    // one complete weekly pattern): its own sentence, in the page's language.
    if (failure.status === 409 && failure.message) return failure.message;
    return W.failed;
  }
  return SUGGEST.answer?.coverage?.complete === false ? W.incomplete : '';
}
/* The body's last line: how many meetings and moves were weighed, and in how
   long, then the meetings left out by reason. */
function suggestNoteText(view) {
  const coverage = view === 'ready' || view === 'unavailable' ? SUGGEST.answer?.coverage : null;
  if (!coverage) return '';
  const W = SUGGEST_WORDS;
  const seconds = Number.isFinite(coverage.seconds) ? coverage.seconds.toFixed(1) : '';
  const parts = [W.weighed(coverage.meetings, coverage.moves, seconds)];
  const left = Object.keys(W.excluded).filter(why => Number(coverage.excluded?.[why]) > 0)
    .map(why => `${W.excluded[why]} ${suggestCount(coverage.excluded[why])}`);
  if (left.length) parts.push(`${W.notWeighed}: ${left.join(' · ')}.`);
  return parts.join(' ');
}

/* One move: the section (its time lock, if any) and the verdict of its new
   time, the move itself and its board, the counts that change from the
   group's own on (before → after), and the way on. A required row whose
   required count does not fall moved major-course requests before shared
   foundations: the two are said apart. */
function suggestRowHtml(row, group, list, index) {
  const W = SUGGEST_WORDS;
  const answer = SUGGEST.answer;
  const layout = SUGGEST_LAYOUTS[answer.layout] || SUGGEST_LAYOUTS.legacy;
  const arrow = suggestArrow();
  const id = `twSuggest-${group}-${index}`;
  const verdict = row.verdict || null;
  const tone = verdict?.severity || '';
  const when = slot => safeHtml`${moveDayWord(slot?.day)} <bdi dir="ltr">${slot?.start || ''}–${slot?.end || ''}</bdi>`;
  const counts = layout.counts.filter(key => row.change?.[key])
    .map(key => `${W.counts[key]} ${suggestCount(answer.before?.[key])} ${arrow} ${suggestCount(row.after?.[key])}`).join(' · ');
  const split = group === 'required' && !(row.change?.required < 0)
    ? [`${W.t1} ${suggestCount(answer.goals?.t1)} ${arrow} ${suggestCount(row.goals?.t1)}`,
      `${W.t2} ${suggestCount(answer.goals?.t2_over)} ${arrow} ${suggestCount(row.goals?.t2_over)}`].join(' · ')
    : '';
  const showOnly = row.locked || TW.scenario?.status === 'published' || viewOnlyScenario();
  const said = [`${id}-title`, `${id}-when`, counts ? `${id}-counts` : '', split ? `${id}-split` : ''].filter(Boolean).join(' ');
  // Every listed move was admitted, so it has a verdict, and its tone.
  return safeHtml`<div class="ux-choice ux-choice-static" data-tone="${tone}"><span class="ux-choice-title" id="${id}-title">${tone ? safeHtml`<span class="ux-tone-icon" data-tone="${tone}" aria-hidden="true"></span>` : ''}<bdi>${row.course_code} ${row.section}</bdi>${row.locked ? safeHtml`<span class="pill-status pill-b">${W.locked}</span>` : ''}<span class="tw-move-verdict">${moveVerdictWords(verdict)}</span></span><span class="ux-choice-desc" id="${id}-when">${when(row.from)} ${arrow} ${when(row.to)} · <bdi>${row.board_label || ''}</bdi></span>${counts ? safeHtml`<span class="ux-choice-desc" id="${id}-counts">${counts}</span>` : ''}${split ? safeHtml`<span class="ux-choice-desc" id="${id}-split">${split}</span>` : ''}${row.locked ? safeHtml`<span class="ux-choice-desc">${W.lockedNote}</span>` : ''}<p class="tw-move-action"><button type="button" class="btn btn-sm btn-neutral" data-tw-suggest-go data-group="${group}" data-list="${list}" data-index="${index}" data-focus-key="suggest-go:${group}:${list}:${index}" aria-describedby="${said}">${showOnly ? W.show : MOVE_WORDS.action}</button></p></div>`;
}

/* The body: the best seating now, the list switch (only when a locked
   meeting makes the two lists differ), then each group with its rows, best
   first, or why it has none, and last what was weighed (in the body, not the
   foot: a long line there split the foot's two buttons onto two lines).
   Every other state is its words in the status line, and Check again (in the
   foot) is its way on; an answer that ranks nothing still says what it
   weighed. */
function suggestBodyHtml(view) {
  const W = SUGGEST_WORDS;
  if (view === 'loading') return safeHtml`<div class="ux-choice-list" aria-busy="true"></div>`;
  const note = suggestNoteText(view);
  const weighed = note ? safeHtml`<p class="ux-field-hint" id="twSuggestNote">${note}</p>` : '';
  if (view !== 'ready') return safeHtml`${weighed}`;
  const answer = SUGGEST.answer;
  const layout = SUGGEST_LAYOUTS[answer.layout] || SUGGEST_LAYOUTS.legacy;
  const groups = answer.groups || {};
  const names = layout.groups;
  const now = layout.counts.map(key => `${W.counts[key]} ${suggestCount(answer.before?.[key])}`).join(' · ');
  // With no locked meeting among the best rows, "Unlocked only" lists the
  // same rows: there is nothing to choose.
  const locks = names.some(name => (groups[name]?.best || []).some(row => row.locked));
  const list = locks ? SUGGEST.list : 'best';
  const choice = (value, words) => safeHtml`<label class="ux-seg-item"><input type="radio" name="twSuggestList" value="${value}" data-focus-key="suggest-list:${value}">${words}</label>`;
  const sections = names.map((name, index) => {
    const rows = groups[name]?.[list] || [];
    const items = rows.length
      ? safeHtml`<div class="ux-choice-list">${rows.map((row, i) => suggestRowHtml(row, name, list, i))}</div>`
      : safeHtml`<p class="ux-field-hint">${W.none}</p>`;
    return safeHtml`<fieldset class="ux-field"><legend class="ux-field-label">${W.groups[name] || name}</legend>${index ? safeHtml`<p class="ux-field-hint">${W.above}</p>` : ''}${items}</fieldset>`;
  });
  const seg = locks ? safeHtml`<div class="ux-field-row"><div class="ux-seg" role="radiogroup" aria-label="${W.which}">${choice('best', W.any)}${choice('unlocked', W.unlocked)}</div></div>` : '';
  return safeHtml`<p class="ux-field-hint">${W.now}: ${now}</p>${seg}${sections}${weighed}`;
}

/* The whole dialog from SUGGEST, through the global redraw (the same content
   leaves the nodes, and the keyboard, alone). */
function drawSuggestDialog() {
  const body = $('twSuggestBody');
  if (!body) return;
  const view = suggestView();
  const status = $('twSuggestStatus');
  const words = suggestStatusWords(view);
  if (status.textContent !== words) status.textContent = words;
  const html = String(suggestBodyHtml(view));
  if (window.UXControls?.redraw) window.UXControls.redraw(body, html);
  else body.innerHTML = html;
  body.querySelectorAll('input[name="twSuggestList"]').forEach(radio => { radio.checked = radio.value === SUGGEST.list; });
  const name = TW.scenario?.name || '';
  if ($('twSuggestScenario').textContent !== name) $('twSuggestScenario').textContent = name;
  SUGGEST.drawn = suggestDataKey();
}
/* With every control sync: a write since the answer was read shows it stale. */
function syncSuggestDialog() {
  if (!suggestDialogOpen()) return;
  if (!SUGGEST.drawn || suggestDataKey().some((value, i) => value !== SUGGEST.drawn[i])) drawSuggestDialog();
}

/* The moves, drawn if the answer is still this session's latest read. */
async function readSuggestions({ fresh = false } = {}) {
  const token = ++SUGGEST.token;
  const scenarioId = TW.scenarioId;
  Object.assign(SUGGEST, { scenarioId, version: TW.dataVersion, state: 'loading', answer: null, failure: null });
  drawSuggestDialog();
  const result = await suggestRead(scenarioId, { fresh });
  if (token !== SUGGEST.token || !suggestDialogOpen()) return;
  if (result.data) Object.assign(SUGGEST, { state: 'ready', answer: result.data });
  else Object.assign(SUGGEST, { state: 'error', failure: result });
  drawSuggestDialog();
}

/* Optimise ▾ → Suggest moves…: the answer kept for this data version at
   once, else a read. The keyboard goes back to the Optimise menu's button at
   close, or, if the page became busy meanwhile (the button is off), to the
   board's tab stop. */
function openSuggestDialog() {
  const dialog = $('twSuggestDialog');
  if (!dialog || !window.UXControls?.dialog) return false;
  const kept = SUGGEST.scenarioId === TW.scenarioId && SUGGEST.version === TW.dataVersion && SUGGEST.state === 'ready';
  if (!kept) Object.assign(SUGGEST, { token: SUGGEST.token + 1, scenarioId: TW.scenarioId, version: TW.dataVersion, state: 'loading', answer: null, failure: null });
  SUGGEST.drawn = null;
  drawSuggestDialog();
  const returnFocus = () => [$('twOptimiseMenu'), boardNav?.element()].find(element => element && !element.disabled) || null;
  if (!window.UXControls.dialog.open(dialog, { initialFocus: () => $('twSuggestBody'), returnFocus })) return false;
  if (!kept) readSuggestions();
  return true;
}

/* A row's Move…: this dialog closes, the row's board opens, and the Move
   dialog opens on the meeting with the row's time chosen (if the dialog
   still offers it). A meeting the gate holds now (its time locked, a
   published scenario, a planner job) is shown instead: its card selected,
   pointed at and given the keyboard, with the gate's words unless the row
   already said so. A card the board does not draw now (a lane, or a group
   in it, shown alone) is said, never silently skipped. */
async function goToSuggestion(row) {
  const dialog = $('twSuggestDialog');
  const scenarioId = TW.scenarioId;
  const showOnly = Boolean(row.locked) || TW.scenario?.status === 'published' || viewOnlyScenario();
  window.UXControls.dialog.close(dialog, 'close');
  const onBoard = () => String(TW.boardId) === String(row.board_id) && String(TW.loadedBoardId) === String(row.board_id);
  if (!onBoard()) await selectBoard(row.board_id);
  if (TW.scenarioId !== scenarioId || !onBoard()) return;
  const p = TW.placements.find(placement => String(placement.id) === String(row.placement_id));
  if (!p) {
    notify.warning(SUGGEST_WORDS.goneNow);
    return;
  }
  const key = `placement:${p.id}`;
  const refusal = cardActionRefusal('move', p);
  if (showOnly || refusal) {
    const card = highlightWorkspacePlacements([p.id]);
    if (!card) {
      notify.warning(TW.laneFocus ? SUGGEST_WORDS.laneAlone : SUGGEST_WORDS.notDrawn);
      return;
    }
    card.click();
    boardNav?.element(key)?.focus({ preventScroll: true });
    if (refusal && !showOnly) notify.warning(refusal.text);
    return;
  }
  openMoveDialog(p, { origin: key, prefer: `${row.to?.day}|${row.to?.start}` });
}

(function wireSuggestDialog() {
  const dialog = $('twSuggestDialog');
  if (!dialog) return;
  dialog.addEventListener('change', event => {
    if (event.target.name !== 'twSuggestList') return;
    SUGGEST.list = event.target.value;
    drawSuggestDialog();
  });
  dialog.addEventListener('click', event => {
    if (!event.target.closest) return;
    const go = event.target.closest('[data-tw-suggest-go]');
    if (go) {
      const row = SUGGEST.answer?.groups?.[go.dataset.group]?.[go.dataset.list]?.[Number(go.dataset.index)];
      if (row) goToSuggestion(row);
    } else if (event.target.closest('#twSuggestAgain')) {
      readSuggestions({ fresh: true });
    }
  });
})();

/* ── Place (design record §7.3, 5f) ──
   A planned section placed with its whole weekly pattern, in #twPlaceDialog:
   from a list row (Enter, or a click on its "Place…"), or a drop of a course
   that meets more than once a week (filtered to the dropped time). The
   patterns are what the server offers (/planned-slot-candidates/, one read
   with every pattern and its verdict, D15), in the order of the verdict, and
   a day and a time they must include filter them in place. A pattern with
   clashes is chosen like any other (owner rule): its verdict is said, never
   confirmed. The body names the course and sends every meeting
   (commitPlannedCreate, as a one-meeting drop does), and one Undo removes
   every meeting. Rooms come afterwards (R on a card). */
const PLACE_WORDS = IS_AR ? {
  hint: 'وضع…', title: 'وضع',
  meetingsWeek: n => pluralAr(n, { two: 'لقاءان أسبوعياً', few: '{n} لقاءات أسبوعياً', many: '{n} لقاءً أسبوعياً', other: '{n} لقاء أسبوعياً' }),
  whole: 'النمط الأسبوعي كاملاً', once: 'لقاء واحد أسبوعياً', join: '، ',
  termNote: (term, board) => `هذا المقرر في المستوى ${term}، وهذه اللوحة للمستوى ${board}.`,
  mustInclude: 'يشمل', day: 'اليوم', time: 'الوقت', anyDay: 'أي يوم', anyTime: 'أي وقت', lab: 'معمل',
  legend: { patterns: 'الأنماط الأسبوعية الكاملة، الأفضل أولاً', times: 'الأوقات، الأفضل أولاً' },
  loading: { patterns: 'جارٍ ترتيب الأنماط…', times: 'جارٍ ترتيب الأوقات…' },
  count: {
    patterns: n => pluralAr(n, { zero: 'لا أنماط', one: 'نمط واحد', two: 'نمطان', few: '{n} أنماط', many: '{n} نمطاً', other: '{n} نمط' }),
    times: n => pluralAr(n, { zero: 'لا أوقات', one: 'وقت واحد', two: 'وقتان', few: '{n} أوقات', many: '{n} وقتاً', other: '{n} وقت' }),
  },
  clean: {
    patterns: n => pluralAr(n, { zero: 'لا نمط بلا تعارض', one: 'نمط واحد بلا تعارض', two: 'نمطان بلا تعارض', few: '{n} أنماط بلا تعارض', many: '{n} نمطاً بلا تعارض', other: '{n} نمط بلا تعارض' }),
    times: n => pluralAr(n, { zero: 'لا وقت بلا تعارض', one: 'وقت واحد بلا تعارض', two: 'وقتان بلا تعارض', few: '{n} أوقات بلا تعارض', many: '{n} وقتاً بلا تعارض', other: '{n} وقت بلا تعارض' }),
  },
  ranked: (count, clean) => `${count}، الأفضل أولاً · ${clean}`,
  include: (k, n, what) => `${k} من ${n} تشمل ${what}`,
  fallback: what => `لا يوجد نمط يشمل ${what}؛ تُعرض كل الأنماط.`,
  empty: 'لا يوجد نمط كامل يناسب أعمدة التدريس في هذه اللوحة. راجع «تعديل الفترات الزمنية…» والأوقات المحجوبة.',
  failed: { patterns: 'تعذّر ترتيب الأنماط.', times: 'تعذّر ترتيب الأوقات.' },
  stale: { patterns: 'تغيّر الجدول منذ قراءة هذه الأنماط.', times: MOVE_WORDS.stale },
  progress: 'جارٍ وضع الشعبة…',
  rooms: 'تُختار القاعات بعد الوضع (R على البطاقة). ولتغيير لقاء واحد لاحقاً استخدم «نقل…».',
  online: 'عن بُعد في هذه اللوحة: لا تُحجز قاعة.',
  needsPattern: n => `يحتاج هذا المقرر الآن إلى ${pluralAr(n, { one: 'لقاء واحد أسبوعياً', two: 'لقاءين أسبوعياً', few: '{n} لقاءات أسبوعياً', many: '{n} لقاءً أسبوعياً', other: '{n} لقاء أسبوعياً' })}؛ أُعيد ترتيب الأنماط.`,
  needsShape: lengths => `يجتمع هذا المقرر الآن بواقع ${lengths} أسبوعياً؛ أُعيد ترتيب الأنماط.`,
  duplicate: (was, now) => `وُضعت الشعبة ${was} في هذه الأثناء؛ هذه الآن ${now}.`,
  allPlaced: c => `وُضعت كل شعب ${c}.`,
  boardChanged: 'تغيّرت اللوحة؛ لم يُوضع شيء.', nothingPlaced: 'لم يُوضع شيء.', noBoard: 'أنشئ لوحة أولاً.',
  needsBudget: 'اسحب هذه الشعبة إلى الجدول لوضعها؛ الوضع بلوحة المفاتيح يحتاج إلى ميزانية شعب.',
} : {
  hint: 'Place…', title: 'Place',
  meetingsWeek: n => `${n} meetings a week`,
  whole: 'the whole weekly pattern', once: 'one meeting a week', join: ', ',
  termNote: (term, board) => `This course is in term ${term}; this board is term ${board}.`,
  mustInclude: 'Must include', day: 'Day', time: 'Time', anyDay: 'Any day', anyTime: 'Any time', lab: 'Lab',
  legend: { patterns: 'Complete weekly patterns, best first', times: 'Times, best first' },
  loading: { patterns: 'Ranking the patterns…', times: 'Ranking the times…' },
  count: { patterns: n => (n === 1 ? '1 pattern' : `${n} patterns`), times: n => (n === 1 ? '1 time' : `${n} times`) },
  clean: { patterns: n => `${n} with no clash`, times: n => `${n} with no clash` },
  ranked: (count, clean) => `${count}, best first · ${clean}`,
  include: (k, n, what) => `${k} of ${n} include ${what}`,
  fallback: what => `No pattern includes ${what}; showing every pattern.`,
  empty: "No complete pattern fits this board's teaching columns. Check Edit time slots… and blocked times.",
  failed: { patterns: 'The patterns could not be ranked.', times: 'The times could not be ranked.' },
  stale: { patterns: 'The timetable changed since these patterns were read.', times: MOVE_WORDS.stale },
  progress: 'Placing the section…',
  rooms: 'Rooms are chosen afterwards (R on a card). To change one meeting later, use Move….',
  online: 'Online for this board: no room is booked.',
  needsPattern: n => `This course now needs ${n === 1 ? '1 meeting' : `${n} meetings`} a week; the patterns were ranked again.`,
  needsShape: lengths => `This course now meets ${lengths} a week; the patterns were ranked again.`,
  duplicate: (was, now) => `Section ${was} was placed meanwhile; this is now ${now}.`,
  allPlaced: c => `Every section of ${c} is placed.`,
  boardChanged: 'The board changed; nothing was placed.', nothingPlaced: 'Nothing was placed.', noBoard: 'Create a board first.',
  needsBudget: 'Drag this section onto the board to place it; keyboard placement needs a section budget.',
};

/* The dialog's session, as Move's: what it is asked to place (`request`)
   and under which label now (`label`: another one once the asked one was
   taken meanwhile), on which board (`scenarioId`, `boardId`: what its
   patterns are read for and a commit is checked against), what it read
   (`rows`, the filter's `options`, at data version `version`), the filter,
   what is chosen. `includes` is a drop's time, taken once as the filter;
   `fallback`, that time when no pattern included it (the filter cleared). */
const PLACE = {
  token: 0, read: 0, request: null, label: '', meetings: 1, scenarioId: null, boardId: null, origin: '', includes: null,
  state: 'loading', answer: null, failure: null, rows: [], options: null, filter: { day: '', time: '' }, fallback: null,
  choice: '', picked: false, version: null, pending: false, blocked: '', held: '', view: '', words: '', drawn: null,
};
function placeDialogOpen() {
  return Boolean(window.UXControls?.dialog?.isOpen($('twPlaceDialog')));
}
/* The board the dialog is about is the one open and loaded now. */
const placeBoardHere = () => TW.scenarioId === PLACE.scenarioId && TW.boardId === PLACE.boardId && TW.loadedBoardId === PLACE.boardId;
const placeDataKey = () => [TW.scenarioId, TW.boardId, TW.loadedBoardId, TW.boards, TW.sectionBudget, TW.placements, TW.dataVersion];
const placeReadOutdated = () => PLACE.version != null && PLACE.version !== TW.dataVersion;
const placeKind = () => (PLACE.meetings > 1 ? 'patterns' : 'times');
const placeDayIndex = day => (DAYS.includes(day) ? DAYS.indexOf(day) : DAYS.length);
const placeMinutes = time => { const [h, m] = String(time || '').split(':').map(Number); return (h || 0) * 60 + (m || 0); };
const placeAbout = (label = PLACE.label) => ({
  key: `place:${PLACE.request.course_key}|${label}`, name: `${isolatedText(PLACE.request.course_code)} ${isolatedText(label)}`,
});
function placeBudgetRow() {
  const key = String(PLACE.request?.course_key || '').trim().toUpperCase();
  return (TW.sectionBudget || []).find(c => String(c.course_key || c.course_code || '').trim().toUpperCase() === key) || null;
}
/* The budget (read again after every write) names the label as placed:
   another section of this course took it while the dialog was open. */
function placeLabelTaken() {
  const row = placeBudgetRow();
  return Boolean(row) && usedSectionLabels(row).has(String(PLACE.label).trim().toUpperCase());
}
/* Online for this board, as the board says of another section of the
   course (a placement's `is_online` is the course's on its board); not
   known until one is placed here (the server has no flag for a course). */
function placeOnline() {
  const code = String(PLACE.request?.course_code || '').trim().toUpperCase();
  return TW.placements.some(p => String(p.course_code || '').trim().toUpperCase() === code && p.is_online);
}

/* The candidates as rows, in the verdict's order (verdict_rank; the
   server's own order breaks ties). A row is a whole pattern: its meetings
   as the server lists them (a verdict item's `meeting` is an index into
   them), and by day (`sorted`, its title and its value `DAY@start-end|…`);
   the same pattern twice is one row, at its best rank. A one-meeting
   candidate is its own meeting. */
function placeRows(answer) {
  const rank = c => (c.verdict_rank !== null && c.verdict_rank !== undefined && Number.isFinite(Number(c.verdict_rank)) ? Number(c.verdict_rank) : Infinity);
  const seen = new Set();
  const rows = [];
  (answer?.candidates || []).map((candidate, index) => ({ candidate, index }))
    .sort((a, b) => (rank(a.candidate) - rank(b.candidate)) || (a.index - b.index))
    .forEach(({ candidate }) => {
      const listed = Array.isArray(candidate.meetings) && candidate.meetings.length ? candidate.meetings : [candidate];
      const meetings = listed.map(m => {
        const meeting = { kind: String(m.kind || candidate.kind || ''), day: String(m.day || '').toUpperCase(), start: String(m.start || ''), end: String(m.end || '') };
        // Only a course set to a weekly shape names its room type (placeMeetingIsLab).
        const roomType = m.room_type || candidate.room_type;
        if (roomType) meeting.room_type = String(roomType);
        return meeting;
      });
      const sorted = [...meetings].sort((a, b) => (placeDayIndex(a.day) - placeDayIndex(b.day)) || (placeMinutes(a.start) - placeMinutes(b.start)));
      const sig = sorted.map(m => `${m.day}@${m.start}-${m.end}`).join('|');
      if (!meetings.every(m => m.day && m.start && m.end) || seen.has(sig)) return;
      seen.add(sig);
      rows.push({ sig, meetings, sorted, verdict: candidate.verdict || null });
    });
  return rows;
}
/* A meeting is a lab by its room type when the server names one: a course
   set to 2 × 100 min meets in a lecture room, in a 100-minute column of the
   lab grid. Any other meeting names only its column (`kind`), which then
   decides, as before. */
const placeMeetingIsLab = m => (m.room_type ? m.room_type === 'lab' : m.kind === 'lab');
/* The filter's choices, from the rows' meetings: the days in week order,
   and each time (start–end) by its start, marked a lab when every meeting
   at it is one. */
function placeOptions(rows) {
  const days = new Set();
  const times = new Map();
  rows.forEach(row => row.meetings.forEach(m => {
    days.add(m.day);
    const key = `${m.start}-${m.end}`;
    times.set(key, { key, start: m.start, end: m.end, lab: (times.get(key)?.lab ?? true) && placeMeetingIsLab(m) });
  }));
  return {
    days: [...days].sort((a, b) => placeDayIndex(a) - placeDayIndex(b)),
    times: [...times.values()].sort((a, b) => (placeMinutes(a.start) - placeMinutes(b.start)) || (placeMinutes(a.end) - placeMinutes(b.end))),
  };
}
/* A row includes the filter's day at its time: one of its meetings is on
   that day at that time (either alone when the other is "any"). */
function placeMatches(row, filter = PLACE.filter) {
  if (!filter.day && !filter.time) return true;
  return row.meetings.some(m => (!filter.day || m.day === filter.day) && (!filter.time || `${m.start}-${m.end}` === filter.time));
}
/* "Thursday 13:00–14:15" (plain text, the time isolated). */
function placeWhat(filter) {
  const [start, end] = String(filter.time || '').split('-');
  return [filter.day ? moveDayWord(filter.day) : '', filter.time ? isolatedText(`${start}–${end}`) : ''].filter(Boolean).join(' ');
}
function chosenPlace() {
  const row = PLACE.choice ? PLACE.rows.find(item => item.sig === PLACE.choice) : null;
  return row && placeMatches(row) ? row : null;
}

/* What the dialog shows: the board gone from view (a reload, or another
   board), every section placed, the read's state, or its patterns — stale
   once the data moved since they were read. (A new label is always read
   again before anything can be chosen.) */
function placeDialogView() {
  if (!placeBoardHere()) return { state: 'gone' };
  if (PLACE.blocked === 'allPlaced') return { state: 'allPlaced' };
  if (PLACE.state !== 'ready') return { state: PLACE.state };
  if (placeReadOutdated()) return { state: 'stale' };
  return { state: PLACE.rows.length ? 'ready' : 'empty' };
}
const placeGoneFailure = failure => failure?.code === 'NOT_FOUND' || failure?.status === 404;
function placeFailureWords(failure) {
  if (placeGoneFailure(failure)) return PLACE_WORDS.boardChanged;
  return failure?.code === 'SERVER_BUSY' || failure?.status === 503 ? ROOM_WORDS.serverBusy : PLACE_WORDS.failed[placeKind()];
}
/* The list's line: how many, best first, and how many with no clash; with
   a filter, how many include what it asks; a drop's time that no pattern
   includes, said with the filter cleared. */
function placeListWords() {
  const kind = placeKind();
  const rows = PLACE.rows;
  if (PLACE.fallback) return PLACE_WORDS.fallback(placeWhat(PLACE.fallback));
  if (PLACE.filter.day || PLACE.filter.time) return PLACE_WORDS.include(rows.filter(row => placeMatches(row)).length, rows.length, placeWhat(PLACE.filter));
  return PLACE_WORDS.ranked(PLACE_WORDS.count[kind](rows.length), PLACE_WORDS.clean[kind](rows.filter(row => row.verdict?.severity === 'ok').length));
}
function placeViewWords(view) {
  const kind = placeKind();
  if (view.state === 'gone') {
    // A reload of the open scenario takes the board away for a moment.
    return TW.scenarioId === PLACE.scenarioId && (!TW.boardId || TW.loadedBoardId !== TW.boardId) ? REFUSAL.loading : PLACE_WORDS.boardChanged;
  }
  return {
    loading: PLACE_WORDS.loading[kind], error: placeFailureWords(PLACE.failure), stale: PLACE_WORDS.stale[kind],
    empty: PLACE_WORDS.empty, ready: view.state === 'ready' ? placeListWords() : '', allPlaced: '',
  }[view.state] || '';
}

/* "Monday 13:00–14:15 · Lab" (HTML, the time isolated left to right); a
   line's lead is short, "Mon 13:00–14:15", as the line's own times are. */
function placeMeetingHtml(m, { lead = false } = {}) {
  const day = lead ? dayName(m.day) : moveDayWord(m.day);
  return `${esc(day)} <bdi dir="ltr">${esc(m.start)}–${esc(m.end)}</bdi>${!lead && placeMeetingIsLab(m) ? ` · ${esc(PLACE_WORDS.lab)}` : ''}`;
}
/* The course's term when it is not the board's: context, never a refusal. */
function placeTermNoteHtml() {
  const term = Number(PLACE.request?.programme_term);
  const board = TW.boards.find(b => b.id === PLACE.boardId) || PLACE.answer?.board;
  const nominal = Number(board?.nominal_term);
  if (!term || !nominal || term === nominal) return '';
  return `<p class="tw-place-note" role="note"><span class="ux-tone-icon" data-tone="warning" aria-hidden="true"></span><span>${esc(PLACE_WORDS.termNote(term, nominal))}</span></p>`;
}
/* Must include: a day and a time, from the patterns read (each "any" first);
   the times as plain text, isolated. */
function placeFilterHtml() {
  const W = PLACE_WORDS;
  const o = PLACE.options;
  const option = (value, text, chosen) => `<option value="${esc(value)}"${value === chosen ? ' selected' : ''}>${esc(text)}</option>`;
  const days = [option('', W.anyDay, PLACE.filter.day), ...o.days.map(day => option(day, moveDayWord(day), PLACE.filter.day))].join('');
  const times = [option('', W.anyTime, PLACE.filter.time),
    ...o.times.map(t => option(t.key, `${isolatedText(`${t.start}–${t.end}`)}${t.lab ? ` · ${W.lab}` : ''}`, PLACE.filter.time))].join('');
  return `<fieldset class="ux-field"><legend class="ux-field-label">${esc(W.mustInclude)}</legend><div class="ux-field-row fb-fit">`
    + `<div class="fb-search fb-sm"><label class="fb-lbl" for="twPlaceDay">${esc(W.day)}</label><select id="twPlaceDay" data-focus-key="place-day" aria-controls="twPlaceChoices">${days}</select></div>`
    + `<div class="fb-search fb-sm"><label class="fb-lbl" for="twPlaceTime">${esc(W.time)}</label><select id="twPlaceTime" data-focus-key="place-time" aria-controls="twPlaceChoices">${times}</select></div>`
    + '</div></fieldset>';
}
/* "Term 7 · 2 meetings a week · the whole weekly pattern"; a course set to a
   weekly shape names it after the board ("Term 7 · 2 × 100 min · …"), from
   the budget, which is read again after every write. */
function placeSubHtml() {
  const board = TW.boards.find(b => b.id === PLACE.boardId) || PLACE.answer?.board || {};
  const shape = meetingShapeLabel(placeBudgetRow());
  const name = `<bdi>${esc(board.label || '')}</bdi>${shape ? ` · ${esc(shape)}` : ''}`;
  return PLACE.meetings > 1 ? `${name} · ${esc(PLACE_WORDS.meetingsWeek(PLACE.meetings))} · ${esc(PLACE_WORDS.whole)}` : `${name} · ${esc(PLACE_WORDS.once)}`;
}
/* The body: the term note, the filter (kept drawn while the patterns are
   read again, so a keyboard in it stays there), then the patterns, best
   first: each names every meeting, then its verdict, then at most three of
   its items, each led by the meeting it belongs to. Every other state is its
   words in the status line, with its way on here. */
function placeDialogHtml(view) {
  const W = PLACE_WORDS;
  let html = placeTermNoteHtml();
  if (PLACE.options && (view.state === 'ready' || view.state === 'loading')) html += placeFilterHtml();
  if (view.state === 'loading') return `${html}<div class="ux-choice-list" id="twPlaceChoices" aria-busy="true"></div>`;
  if (view.state === 'stale') {
    return `${html}<p class="tw-place-action"><button type="button" class="btn btn-sm btn-neutral" data-tw-place-recheck data-focus-key="place-recheck">${esc(ROOM_WORDS.checkAgain)}</button></p>`;
  }
  if (view.state === 'error') {
    return html + (placeGoneFailure(PLACE.failure) ? ''
      : `<p class="tw-place-action"><button type="button" class="btn btn-sm btn-neutral" data-tw-place-retry data-focus-key="place-retry">${esc(ROOM_WORDS.retry)}</button></p>`);
  }
  if (view.state !== 'ready') return html;
  const rows = PLACE.rows.map((row, index) => {
    const id = `twPlaceRow${index}`;
    const verdict = row.verdict;
    const lead = item => (Number.isInteger(item.meeting) && row.meetings[item.meeting] ? `${placeMeetingHtml(row.meetings[item.meeting], { lead: true })}: ` : '');
    const lines = moveLines(verdict, id, { boardId: PLACE.boardId, lead });
    return `<label class="ux-choice"${verdict ? ` data-tone="${esc(verdict.severity)}"` : ''}${placeMatches(row) ? '' : ' hidden'}>`
      + `<input type="radio" name="twPlaceChoice" value="${esc(row.sig)}" data-focus-key="place-choice:${esc(row.sig)}" aria-labelledby="${id}-time"`
      + ` aria-describedby="${[`${id}-verdict`, ...lines.map(line => line.id)].join(' ')}"${row.sig === PLACE.choice ? ' checked' : ''}>`
      + `<span class="ux-choice-title">${moveToneIcon(verdict?.severity)}<span id="${id}-time">${row.sorted.map(m => placeMeetingHtml(m)).join(esc(W.join))}</span>`
      + `<span class="tw-move-verdict" id="${id}-verdict">${esc(moveVerdictWords(verdict))}</span></span>${moveLinesHtml(lines)}</label>`;
  }).join('');
  return `${html}<fieldset class="ux-field"><legend class="ux-field-label">${esc(W.legend[placeKind()])}</legend>`
    + `<div class="ux-choice-list" id="twPlaceChoices" data-ux-submit>${rows}</div></fieldset>`;
}

/* The whole dialog from PLACE and the board, through the global redraw (the
   same content leaves the nodes, and the keyboard, alone). Until the user
   chooses, the choice is the best pattern the filter shows. */
function drawPlaceDialog() {
  const body = $('twPlaceBody');
  if (!body || !PLACE.request) return;
  const view = placeDialogView();
  PLACE.view = view.state;
  if (!PLACE.picked) PLACE.choice = view.state === 'ready' ? (PLACE.rows.find(row => placeMatches(row))?.sig || '') : '';
  PLACE.words = placeViewWords(view);
  setDialogHead('twPlaceTitle', `${esc(PLACE_WORDS.title)} <bdi>${esc(PLACE.request.course_code)}</bdi> <bdi>${esc(PLACE.label)}</bdi>`);
  setDialogHead('twPlaceSub', placeSubHtml());
  const html = placeDialogHtml(view);
  if (window.UXControls?.redraw) window.UXControls.redraw(body, html);
  else body.innerHTML = html;
  body.querySelectorAll('input[name="twPlaceChoice"]').forEach(radio => { radio.checked = radio.value === PLACE.choice; });
  ['day', 'time'].forEach(part => {
    const select = $(part === 'day' ? 'twPlaceDay' : 'twPlaceTime');
    if (select && select.value !== PLACE.filter[part]) select.value = PLACE.filter[part];
  });
  // The keyboard on a row the dialog (not the user) chose goes with its choice.
  if (!PLACE.picked && document.activeElement?.matches('#twPlaceBody input[name="twPlaceChoice"]')) {
    body.querySelector('input[name="twPlaceChoice"]:checked')?.focus({ preventScroll: true });
  }
  PLACE.drawn = placeDataKey();
  syncPlaceDialog();
}

/* Commit, its note and the status line, in place (cheap: it runs with
   every control sync). A label taken meanwhile is replaced by the next free
   one; patterns asked for before the data moved are asked for again while
   the user has chosen none (a chosen one waits for Check again), never
   while the dialog's own create is out. Commit is held until a pattern the
   filter shows is chosen from a list that is current; it is off while the
   page cannot write, and the note says why (published, a planner job,
   busy), else what the chosen pattern brings and what comes afterwards. */
function syncPlaceDialog() {
  if (!placeDialogOpen()) return;
  // Shown as gone (a scenario reload takes the board away for a moment):
  // patterns read before it left are out of date when it comes back.
  if (PLACE.view === 'gone') PLACE.version = -1;
  const free = placeBoardHere() && !PLACE.pending && !PLACE.blocked;
  if (free && placeLabelTaken()) {
    relabelPlace();
    return;
  }
  if (free && placeReadOutdated() && !PLACE.picked) {
    readPlaceCandidates();
    return;
  }
  if (PLACE.held && writeHold() !== PLACE.held) {
    PLACE.held = '';
    dialogSay($('twPlaceDialog'), '');
  }
  if (!PLACE.drawn || placeDataKey().some((value, i) => value !== PLACE.drawn[i])) {
    drawPlaceDialog();
    return;
  }
  const chosen = chosenPlace();
  const held = PLACE.view !== 'ready' || !chosen || PLACE.pending || Boolean(PLACE.blocked);
  const commit = $('twPlaceCommit');
  commit.toggleAttribute('data-tw-hold', held);
  commit.disabled = held || !workspaceCanEdit();
  const hold = writeHold();
  const verdict = chosen ? moveVerdictWords(chosen.verdict) : '';
  const note = PLACE.pending ? '' : hold ? REFUSAL[hold] : held ? ''
    : [verdict ? MOVE_WORDS.chosen(verdict) : '', placeOnline() ? PLACE_WORDS.online : PLACE_WORDS.rooms].filter(Boolean).join(' · ');
  const line = $('twPlaceNote');
  if (line.textContent !== note) line.textContent = note;
  const words = PLACE.pending ? PLACE_WORDS.progress : PLACE.words;
  const status = $('twPlaceStatus');
  if (status.textContent !== words) status.textContent = words;
  // The list is busy while the create is out; the status lines are not.
  $('twPlaceDialog').querySelectorAll('.ux-choice-list[data-ux-submit]').forEach(list => {
    if (PLACE.pending) list.setAttribute('aria-busy', 'true');
    else list.removeAttribute('aria-busy');
  });
}

/* The filter hides rows in place (no redraw). A chosen pattern it hides
   gives way to the first one it shows, chosen by the dialog (not the user). */
function applyPlaceFilter() {
  const body = $('twPlaceBody');
  if (!body) return;
  let first = null;
  body.querySelectorAll('input[name="twPlaceChoice"]').forEach(radio => {
    const row = PLACE.rows.find(item => item.sig === radio.value);
    const shown = Boolean(row) && placeMatches(row);
    const label = radio.closest('.ux-choice');
    if (label) label.hidden = !shown;
    if (shown && !first) first = radio;
  });
  const chosen = body.querySelector('input[name="twPlaceChoice"]:checked');
  if (!chosen || chosen.closest('[hidden]')) {
    if (chosen) chosen.checked = false;
    if (first) first.checked = true;
    Object.assign(PLACE, { choice: first ? first.value : '', picked: false });
  }
  if (PLACE.view === 'ready') PLACE.words = placeListWords();
  syncPlaceDialog();
}

/* A drop's time, taken once per open as the filter. No pattern includes
   it: the filter is cleared and that is said. A filter the new list no
   longer offers a value of is "any" for that part. */
function placeTakeIncludes() {
  const includes = PLACE.includes;
  PLACE.includes = null;
  if (includes) {
    const asked = { day: String(includes.day || '').toUpperCase(), time: `${includes.start}-${includes.end}` };
    const found = PLACE.rows.some(row => placeMatches(row, asked));
    PLACE.filter = found ? asked : { day: '', time: '' };
    PLACE.fallback = found ? null : asked;
    return;
  }
  const { days, times } = PLACE.options;
  PLACE.filter = {
    day: days.includes(PLACE.filter.day) ? PLACE.filter.day : '',
    time: times.some(t => t.key === PLACE.filter.time) ? PLACE.filter.time : '',
  };
}

/* Opened from a list row (Enter, its "Place…") or a drop; `origin` names
   where the keyboard goes back to at close (the row, by its key). Any open
   dialog first, then a scenario with no board, then the gate's parts that
   apply to a section not yet placed (published, loading, a planner job). */
function openPlaceDialog(request, { origin = '', includes = null } = {}) {
  if (anyDialogOpen()) return false;
  if (!TW.boardId) {
    notify.warning(PLACE_WORDS.noBoard);
    return false;
  }
  const refusal = cardActionRefusal('place', request);
  if (refusal) {
    notify.warning(refusal.text);
    return false;
  }
  const dialog = $('twPlaceDialog');
  if (!dialog || !request || !window.UXControls?.dialog) return false;
  Object.assign(PLACE, {
    token: PLACE.token + 1, request: { ...request }, label: String(request.section_label || 'S1').trim().toUpperCase(), meetings: Number(request.required) || 1,
    scenarioId: TW.scenarioId, boardId: TW.boardId, origin, includes,
    state: 'loading', answer: null, failure: null, rows: [], options: null, filter: { day: '', time: '' }, fallback: null,
    choice: '', picked: false, version: null, pending: false, blocked: '', held: '', view: '', words: '', drawn: null,
  });
  const alert = $('twPlaceAlert');
  if (alert) { alert.textContent = ''; alert.hidden = true; }
  // What it is about, for the words a write of another section says in it.
  dialog.dataset.twAbout = placeAbout().key;
  drawPlaceDialog();
  if (!window.UXControls.dialog.open(dialog, { initialFocus: () => $('twPlaceBody'), returnFocus: () => resolveOrigin(origin) })) return false;
  readPlaceCandidates();
  return true;
}

/* Every pattern at once (limit past the total) with its verdict, drawn if
   the answer is still this session's latest read. A new list is a new
   choice, except `keep`:
   a pattern the user chose, kept when the list still offers it (a label
   taken meanwhile changes the section, not the user's mind). The keyboard
   then goes from the body to the chosen row, unless the user has moved it. */
async function readPlaceCandidates({ fresh = false, keep = '' } = {}) {
  const session = PLACE.token;
  const read = ++PLACE.read;
  Object.assign(PLACE, { state: 'loading', answer: null, failure: null, rows: [], choice: '', picked: false, version: TW.dataVersion });
  drawPlaceDialog();
  const r = PLACE.request;
  const label = PLACE.label;
  const query = new URLSearchParams({ course_code: r.course_code, course_key: r.course_key, section_label: label, limit: '1000', verdict: '1' });
  const answer = await previewRead(`planned|${PLACE.boardId}|${r.course_key}|${label}`,
    `/ops/tw/boards/${PLACE.boardId}/planned-slot-candidates/?${query}`, { fresh });
  if (session !== PLACE.token || read !== PLACE.read || !placeDialogOpen()) return;
  if (answer.data) {
    const rows = placeRows(answer.data);
    const kept = Boolean(keep) && rows.some(row => row.sig === keep);
    Object.assign(PLACE, {
      state: 'ready', answer: answer.data, rows, options: placeOptions(rows),
      meetings: Number(answer.data.request?.required_meetings_per_section) || PLACE.meetings, choice: kept ? keep : '', picked: kept,
    });
    placeTakeIncludes();
  } else {
    Object.assign(PLACE, { state: 'error', failure: answer });
  }
  drawPlaceDialog();
  const body = $('twPlaceBody');
  if (document.activeElement === body) body.querySelector('input[name="twPlaceChoice"]:checked')?.focus({ preventScroll: true });
}

/* The data changed since the patterns were read: read the board, then the
   patterns (fresh), the choice made from the old ones dropped. A board gone
   from view by then is read once it is back. */
async function checkPlaceAgain() {
  const session = PLACE.token;
  Object.assign(PLACE, { state: 'loading', version: null, picked: false });
  drawPlaceDialog();
  if (TW.boardId) await selectBoard(TW.boardId);
  if (session !== PLACE.token || !placeDialogOpen()) return;
  if (!placeBoardHere()) {
    PLACE.version = -1;
    drawPlaceDialog();
    return;
  }
  if (PLACE.blocked !== 'allPlaced') readPlaceCandidates({ fresh: true });
}

/* The label is not this dialog's any more (the budget names it placed, or
   the server refused it as a duplicate): the next free label, said, its
   patterns read (a section's teacher, and so the verdict, can differ by
   label), the pattern the user chose kept if it is still offered. None
   left: every section of the course is placed, and Commit holds. */
function relabelPlace() {
  const dialog = $('twPlaceDialog');
  const was = PLACE.label;
  const row = placeBudgetRow();
  const next = row ? freeSectionLabels(row).find(label => label !== was) : '';
  if (!next) {
    PLACE.blocked = 'allPlaced';
    dialogSay(dialog, PLACE_WORDS.allPlaced(isolatedText(PLACE.request.course_code)), 'warning');
    drawPlaceDialog();
    return;
  }
  PLACE.label = next;
  dialog.dataset.twAbout = placeAbout().key;
  dialogSay(dialog, PLACE_WORDS.duplicate(isolatedText(was), isolatedText(next)), 'warning');
  readPlaceCandidates({ fresh: true, keep: PLACE.picked ? PLACE.choice : '' });
}

/* Place section. Nothing is sent when the open board is not the one the
   dialog opened on (another scenario or board, or the board still loading),
   or the label was taken meanwhile (the next one is offered). A refusal is said in the dialog: the server's "complete pattern"
   reads the patterns again (the course needs another count, or another
   weekly shape: 2 × 100 min), a duplicate
   takes the next free label, and what asking again cannot change
   (published, the board gone) holds Commit; a failure that does not say
   whether the section was made reads the board, whose budget then stops a
   second create of the same label. On success the dialog closes (the
   keyboard back on the list, by the row's key), the board's tab stop moves
   to the first new card, the board is read again, the new cards pulse, and
   the report follows (contract D). Escape while the write is out closes the
   dialog; the write still ends, and says how where the user is. */
const PLACE_FINAL_REFUSALS = ['SCENARIO_PUBLISHED', 'NOT_FOUND'];
async function commitPlace() {
  const dialog = $('twPlaceDialog');
  if (!placeDialogOpen() || PLACE.pending) return;
  if (!placeBoardHere()) {
    dialogSay(dialog, PLACE_WORDS.boardChanged);
    drawPlaceDialog();
    return;
  }
  if (!PLACE.blocked && placeLabelTaken()) {
    relabelPlace();
    return;
  }
  const chosen = chosenPlace();
  if (!chosen || PLACE.view !== 'ready' || PLACE.blocked) return;
  const session = PLACE.token;
  const at = { scenarioId: TW.scenarioId, boardId: TW.boardId };
  const request = PLACE.request;
  const label = PLACE.label;
  const about = placeAbout(label);
  const body = plannedCreateBody(request, at.boardId, label, chosen.sorted);
  // The keyboard goes to the chosen pattern before Commit turns off under it.
  dialog.querySelector('input[name="twPlaceChoice"]:checked')?.focus({ preventScroll: true });
  PLACE.pending = true;
  dialogSay(dialog, '');
  syncPlaceDialog();
  const result = await commitPlannedCreate(body, { dialog });
  const here = session === PLACE.token;
  if (here) PLACE.pending = false;
  if (result.code) {
    await placeRefused(result, { dialog, here, session, about, request, label, at });
    return;
  }
  if (here) window.UXControls.dialog.close(dialog, 'close');
  const ids = result.rows.map(row => row.id);
  if (ids.length) boardNav?.active(`placement:${ids[0]}`);
  if (TW.scenarioId === at.scenarioId) await selectBoard(TW.boardId);
  updateUndoRedoButtons();
  highlightWorkspacePlacements(ids);
  reportEdit(placedWords(request.course_code, label), ids, { dialog, about, hint: MOVE_WORDS.roomHint, data: result.data });
}
/* A create the server or the page refused, said where the user is (this
   dialog, the one open by then, or a toast), named when that dialog is
   about another section. */
async function placeRefused(result, { dialog, here, session, about, request, label, at }) {
  const { code } = result;
  // A create the user left: Escape closes the dialog without starting a new
  // session, so a closed dialog counts as left too. Its words go where the
  // user is (dialogSay: the dialog open by then, named, or a toast), and
  // nothing is read or relabelled for a dialog that is gone.
  const left = !here || !placeDialogOpen();
  if (code === 'FULL_SECTION_PATTERN_REQUIRED') {
    // The course meets another way a week now: the list's rows and the
    // patterns are read again. A course set to a weekly shape of its own
    // (2 × 100 min) is refused for meetings of another shape, which the
    // server names (`details.meeting_pattern`, `expected_durations`): said in
    // the shape's minutes, since the number of meetings may not have changed.
    // Any other refusal is about the number, said as before.
    const details = result.error?.details;
    const shape = details?.meeting_pattern && Array.isArray(details.expected_durations) && details.expected_durations.length
      ? details.expected_durations : null;
    loadBudget();
    if (left) {
      dialogSay(dialog, PLACE_WORDS.nothingPlaced, 'warning', about);
      return;
    }
    await readPlaceCandidates({ fresh: true });
    if (session !== PLACE.token) return;
    if (PLACE.state === 'ready') dialogSay(dialog, shape ? PLACE_WORDS.needsShape(meetingLengthsText(shape)) : PLACE_WORDS.needsPattern(PLACE.meetings), 'warning');
    else if (PLACE.state === 'error') dialogSay(dialog, PLACE_WORDS.nothingPlaced, 'warning');
    return;
  }
  // The label was taken meanwhile: the server's duplicate on this board and
  // time, or its label rule (B1: the label is placed anywhere in the
  // scenario). The dialog moves on to the next free label and says so.
  if (code === 'PLACEMENT_DUPLICATE' || code === 'SECTION_LABEL_IN_USE') {
    await loadBudget();
    if (left) {
      // The label words name the section themselves.
      if (code === 'SECTION_LABEL_IN_USE') dialogSay(dialog, serverRefusalWords(result.error), 'warning');
      else dialogSay(dialog, PLACE_WORDS.boardChanged, 'warning', about);
      return;
    }
    // The budget read may already have moved the dialog on (its sync).
    if (session === PLACE.token && PLACE.label === label) relabelPlace();
    return;
  }
  const known = {
    SCENARIO_PUBLISHED: REFUSAL.published, SCENARIO_BUSY: REFUSAL.busy, NOT_FOUND: PLACE_WORDS.boardChanged,
    VALIDATION_PLANNED_PATTERN: PLACE_WORDS.nothingPlaced, published: REFUSAL.published, job: REFUSAL.job, busy: REFUSAL.busy,
  }[code];
  // The section this session is about (a later one too, opened while the
  // write was out): a refusal asking again cannot change holds Commit.
  const same = placeDialogOpen() && PLACE.request?.course_key === request.course_key && PLACE.label === label && PLACE.boardId === at.boardId;
  if (same && PLACE_FINAL_REFUSALS.includes(code)) PLACE.blocked = code;
  // The page's own hold (dialogWrite's check): it ends by itself, and its
  // words go with it.
  if (['published', 'job', 'busy'].includes(code)) PLACE.held = code;
  dialogSay(dialog, known || PLACE_WORDS.nothingPlaced, 'warning', about);
  syncPlaceDialog();
  if (!known && TW.scenarioId === at.scenarioId && TW.boardId === at.boardId) await selectBoard(at.boardId);
}

(function wirePlaceDialog() {
  const dialog = $('twPlaceDialog');
  if (!dialog) return;
  // A <form method="dialog"> closes itself on submit: the page commits, and
  // closes it once the section is placed.
  $('twPlaceForm').addEventListener('submit', event => {
    event.preventDefault();
    commitPlace();
  });
  dialog.addEventListener('change', event => {
    const target = event.target;
    if (target.name === 'twPlaceChoice') {
      Object.assign(PLACE, { choice: target.value, picked: true });
      syncPlaceDialog();
    } else if (target.id === 'twPlaceDay' || target.id === 'twPlaceTime') {
      PLACE.filter = { ...PLACE.filter, [target.id === 'twPlaceDay' ? 'day' : 'time']: target.value };
      PLACE.fallback = null;
      applyPlaceFilter();
    }
  });
  dialog.addEventListener('click', event => {
    if (!event.target.closest) return;
    if (event.target.closest('[data-tw-place-retry]')) readPlaceCandidates({ fresh: true });
    else if (event.target.closest('[data-tw-place-recheck]')) checkPlaceAgain();
  });
  // "Place…" on a list row, for the pointer (the row itself is the
  // keyboard's; a click anywhere else on it is a drag's).
  $('twSectionList')?.addEventListener('click', event => {
    const cell = event.target.closest?.('.tw-place-hint')?.closest('[role="gridcell"]');
    if (cell) activateListRow(cell);
  });
})();

/* ── "Mainly for programme" (Selection) ──
   The section's programme mark (#160 parity with split view; the words and
   parts are the shared module's). The seated mix and the grouping trade-off
   are the plan lens this page already holds: after an edit they say they are
   from before it and offer a Refresh — the lens is a full seating evaluation,
   never re-read per edit. A saved mark reads it once more, with the quality
   (one read, `quality/?lens=1`), and then the publish check (both are about
   the seating). A seating that could not be evaluated is unknown, never
   "nobody sits here". The panel's redraw keeps the keyboard on the select
   through a save. */
// Section → the mark being saved (the select shows it while it saves).
const PROGRAMME_MARK_PENDING = new Map();
function programmeMarkHtml(p) {
  // Max students, then the section's student groups or its lane, lead the
  // programme block.
  const lane = String(capacityFieldHtml(p)) + String(boardStudentGroups() ? studentGroupsFieldHtml(p) : laneFieldHtml(p));
  const PM = window.TimetableProgrammeMark;
  if (!PM || !PM.hasMark(p)) return lane;
  // `loading`: a quality read with the lens is out.
  const lens = TW.planLens;
  const key = String(p.term_section_id);
  const pending = PROGRAMME_MARK_PENDING.has(key);
  const shown = pending ? { ...p, preferred_programme: PROGRAMME_MARK_PENDING.get(key) } : p;
  // Off for its own reasons (held through the page's edit guard), or by it.
  const hold = p.preferred_programme_editable === false || pending;
  const disabled = hold || !workspaceCanEdit();
  const nobody = lens.loaded ? PM.nobodyHtml(p, courseLensForItem(p)) : '';
  const fresh = lens.loaded && !lens.loading && !lens.failed && lens.version === TW.dataVersion;
  // A section the lens does not hold (another scenario's, or new) is unknown,
  // not empty; so is every section when the seating could not be evaluated.
  const unassessed = lens.loaded && lens.seating?.assessed === false;
  const sectionLens = lens.loaded ? sectionLensForPlacement(p) : null;
  const mix = !sectionLens || unassessed ? '—'
    : (PM.mixHtml(sectionLens) || esc(IS_AR ? 'لا يُقعَد فيها طلاب هذا السيناريو' : 'No student of this scenario sits here'));
  const unknown = unassessed ? `<span class="tw-sel-hint">${esc(seatingUnknownWords())}</span>` : '';
  const trade = lens.loaded ? PM.tradeHtml(lens.programme_grouping) : '';
  // A read again that failed keeps the mix it had: said, and how old it is.
  const stale = lens.version === TW.dataVersion ? '' : (IS_AR ? 'من قبل آخر تعديل.' : 'From before your last change.');
  const state = lens.loading ? PM.words.loading
    : !lens.loaded ? (IS_AR ? 'توزيع البرامج غير متاح.' : 'The programme mix is not available.')
      : lens.failed ? [IS_AR ? 'تعذّرت قراءة توزيع البرامج مجدداً.' : 'The programme mix could not be read again.', stale].filter(Boolean).join(' ')
        : fresh ? '' : stale;
  const refresh = fresh ? ''
    : `<button type="button" class="btn btn-sm btn-neutral" data-tw-lens-refresh data-focus-key="lens-refresh"${lens.loading ? ' disabled aria-busy="true"' : ''}>${IS_AR ? 'تحديث' : 'Refresh'}</button>`;
  return lane + `<h3 class="tw-sel-subhead">${IS_AR ? 'البرنامج' : 'Programme'}</h3>
    <dl class="tw-sel-fields">
      <div class="tw-sel-field tw-sel-field-stack"><dt><label for="twSelProgramme">${esc(PM.words.label)}</label></dt>
        <dd><select id="twSelProgramme" class="form-select form-select-sm tw-programme-select" data-placement-id="${p.id}" data-tw-mutation${hold ? ' data-tw-hold' : ''}${disabled ? ' disabled' : ''}${pending ? ' aria-busy="true"' : ''}${nobody ? ' aria-describedby="twSelProgrammeNote"' : ''}>${PM.optionsHtml(shown, lens.plans)}</select>
          ${nobody ? `<span class="tw-sel-note" id="twSelProgrammeNote" data-tone="warning">${nobody}</span>` : ''}</dd></div>
      <div class="tw-sel-field tw-sel-field-stack"><dt>${esc(PM.words.seated)}</dt><dd>${mix}${unknown}${trade ? `<span class="tw-sel-hint">${trade}</span>` : ''}${state ? `<span class="tw-sel-hint">${esc(state)} ${refresh}</span>` : ''}</dd></div>
    </dl>`;
}

function redrawSelection() {
  if (document.querySelector('.tw-right .tw-panel-tab.active')?.dataset.tab === 'selection') renderRightPanel('selection');
}

// One listener each for the panel's select and Refresh, however often it is
// drawn. A keyboard choice saves once the arrow keys rest.
window.TimetableProgrammeMark?.saveOnSettle($('twRightBody'), '#twSelProgramme',
  (placementId, value) => saveWorkspaceProgrammeMark(placementId, value),
  select => Number(select.dataset.placementId));
$('twRightBody').addEventListener('click', event => {
  const away = event.target.closest?.('[data-tw-open-board]') && TW.away.get(TW.selectedPlacementId);
  if (away) openAwayBoard(away);
  const button = event.target.closest && event.target.closest('[data-tw-lens-refresh]');
  if (button && !button.disabled) refreshPlanLens();
});

async function saveWorkspaceProgrammeMark(placementId, value) {
  const p = TW.placements.find(row => row.id === placementId);
  if (!window.TimetableProgrammeMark?.hasMark(p)) return;
  // One write at a time (the page's edit guard). A keyboard choice waits for
  // the keys to rest, and the page can turn busy meanwhile: the select shows
  // the saved mark again and the user hears why, never a silent drop.
  if (!workspaceCanEdit()) {
    const select = document.querySelector(`#twSelProgramme[data-placement-id="${placementId}"]`);
    if (select) select.value = String(p.preferred_programme || '');
    notify.warning(IS_AR ? 'الجدول قيد التحديث؛ لم يُحفظ البرنامج.' : 'The timetable is being updated; the programme was not saved.');
    return;
  }
  const key = String(p.term_section_id);
  PROGRAMME_MARK_PENDING.set(key, value);
  redrawSelection();
  let changed = false;
  try {
    const data = await twFetch(`/ops/tw/placements/${placementId}/programme-preference/`, {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ preferred_programme: value }),
      // The same mark again changes nothing: every answer stays current.
      _changed: body => Boolean(body?.changed),
    });
    if (data && typeof data.preferred_programme === 'string') {
      // Every meeting of the section takes the server's answer.
      TW.placements.forEach(row => { if (String(row.term_section_id) === key) row.preferred_programme = data.preferred_programme; });
      changed = Boolean(data.changed);
      if (changed) notify.success(window.TimetableProgrammeMark.words.saved);
    }
  } finally {
    // The select comes back (with the keyboard, unless the user moved on);
    // a refused save shows the mark the server holds.
    PROGRAMME_MARK_PENDING.delete(key);
    redrawSelection();
  }
  if (!changed) return;
  // The seating changed: the seated mix and the quality are read again, in
  // one read with the lens, and then the publish check (seats and student
  // clashes are seating).
  await refreshPlanLens();
}

/* ── Right Panel ── */
/* An item from before the last edit says so, in Issues and in Selection. */
function issuePendingWord() {
  return TW.readinessLoading || TW.qualityLoading
    ? (IS_AR ? 'يجري التحقق' : 'checking')
    : (IS_AR ? 'من قبل آخر تعديل' : 'from before your last change');
}

// An Issues row with sections takes the user to them (another board's first).
$('twRightBody').addEventListener('click', async event => {
  const row = event.target.closest && event.target.closest('.tw-issue-row[data-ids]');
  if (!row) return;
  const targetBoard = parseInt(row.dataset.boardTarget || '', 10);
  try {
    const ids = JSON.parse(row.dataset.ids);
    if (Number.isFinite(targetBoard) && targetBoard && targetBoard !== TW.boardId) {
      await selectBoard(targetBoard);
    }
    const card = highlightWorkspacePlacements(ids);
    const p = card && TW.placements.find(row => String(row.id) === card.dataset.placementId);
    if (p) {
      // A parked meeting can fall on Friday or Saturday (6e): named too.
      const day = dayText(p.day);
      const where = `${day} \u2066${p.start_time}–${p.end_time}\u2069`;
      const what = `\u2066${p.course_code} ${p.section}\u2069`;
      announceBoard(IS_AR
        ? `عُثر عليها: ${where}، ${what}. والتنقل بالمفتاح Tab إلى الجدول يصل إليها.`
        : `Located: ${where}, ${what}. The board's tab stop is on it.`);
    }
  } catch {}
});

function renderRightPanel(tab) {
  const body = $('twRightBody');
  // The panel is drawn again after every answer from the server: the design
  // system's redraw leaves unchanged content alone and keeps the keyboard on
  // the same control (a toggle, a row, a button) when it changes.
  const draw = html => (window.UXControls?.redraw ? window.UXControls.redraw(body, html) : ((body.innerHTML = html), true));

  if (tab === 'issues') {
    const model = buildBoardIssues();
    setIssuesCount(issueCountOf(model), model.shown.critical + model.shown.registration);
    // With no board open (a scenario with none yet), the tab has no board to
    // speak for; the scenario's own blockers are on Publish.
    if (!TW.boardId) {
      draw(`<div class="tw-empty tw-empty-sm"><p>${IS_AR ? 'افتح لوحة لعرض مشاكلها.' : 'Open a board to see its issues.'}</p></div>`);
      return;
    }
    const note = text => `<p class="tw-issue-note">${text}</p>`;
    let notes = '';
    if (!model.known.conflicts) notes += note(IS_AR ? 'تعارضات هذه اللوحة غير محمّلة.' : 'This board’s clashes are not loaded.');
    const checking = Boolean(TW.readinessLoading || TW.qualityLoading);
    const pendingWord = issuePendingWord();
    if (model.rows.some(row => row.pending && !row.quiet)) {
      notes += note(checking
        ? (IS_AR ? 'بعض البنود من قبل آخر تعديل؛ يجري التحقق منها.' : 'Some items are from before your last change; they are being checked.')
        : (IS_AR ? 'بعض البنود من قبل آخر تعديل؛ لم يُعَد التحقق منها بعد.' : 'Some items are from before your last change and have not been checked again.'));
    }
    if (TW.quality && !TW.quality.rooms?.assessed) notes += note(IS_AR ? 'صلاحية القاعات لم تُقيّم بعد.' : 'Room suitability has not been assessed yet.');

    const listed = model.rows.filter(row => !row.quiet);
    if (!listed.length) {
      draw(model.known.conflicts
        ? `<div class="tw-empty tw-empty-sm"><span class="ux-tone-icon" data-tone="ok" aria-hidden="true"></span><p>${IS_AR ? 'لا مشاكل في هذه اللوحة' : 'No issues on this board'}</p></div>${notes}`
        : notes);
      return;
    }

    // Three groups in severity order, each one opening and closing (global
    // disclosure; the choice holds for the session, across every redraw).
    // Context starts closed. Inside each, rows by kind as the model sorts.
    let html = notes;
    TONE_ORDER.forEach(tone => {
      const rows = listed.filter(row => row.tone === tone);
      if (!rows.length) return;
      const key = `tw-issues:${tone}`;
      const fallback = tone !== 'info';
      const open = window.UXControls?.disclosure ? window.UXControls.disclosure.isOpen(key, fallback) : fallback;
      const region = `twIssues-${tone}`;
      // The registration group looks like the critical one (same tone styles).
      const look = tone === 'registration' ? 'critical' : tone;
      html += `<section class="tw-issue-group" data-tone="${esc(look)}" data-group="${tone}"><h3 class="tw-issue-group-head">`
        + `<button type="button" class="ux-disclosure-toggle tw-issue-head" data-tone="${esc(look)}" data-ux-disclosure="${key}" aria-expanded="${open}" aria-controls="${region}">`
        + `<span class="ux-tone-icon" data-tone="${esc(look)}" aria-hidden="true"></span><span class="ux-disclosure-label">${esc(TONE_LEAD[tone])}</span>`
        + `<span class="tw-issue-count tnum">${esc(model.shown[tone])}</span><span class="ux-disclosure-chevron" aria-hidden="true"></span></button></h3>`
        + `<div class="tw-issue-group-body" id="${region}"${open ? '' : ' hidden'}>`;
      rows.forEach(row => {
        const inner = `<span class="tw-issue-kind">${esc(row.label || issueKindLabel(row.kind))}${row.pending ? ` · ${pendingWord}` : ''}</span>`
          + `<span class="tw-issue-subject"><bdi>${isolateTimes(row.subject)}</bdi></span>`
          + (row.detail ? `<span class="tw-issue-detail"><bdi>${isolateTimes(row.detail)}</bdi></span>` : '');
        // A row may explain itself (a registration row's best count).
        html += row.ids.length
          ? `<button type="button" class="tw-issue-row"${row.title ? ` title="${esc(row.title)}"` : ''} data-tone="${esc(look)}" data-focus-key="${esc(`${row.kind}:${row.ids.join(',')}`)}" data-ids='${esc(JSON.stringify(row.ids))}'${row.boardTarget ? ` data-board-target="${esc(row.boardTarget)}"` : ''}>${inner}</button>`
          : `<div class="tw-issue-row tw-issue-static"${row.title ? ` title="${esc(row.title)}"` : ''} data-tone="${esc(look)}">${inner}</div>`;
      });
      html += '</div></section>';
    });
    draw(html);
  } else if (tab === 'selection') {
    if (!TW.selectedPlacementId) {
      draw(`<div class="tw-empty tw-empty-sm"><p>${IS_AR ? 'اختر شعبة في الجدول لعرض تفاصيلها.' : 'Select a section on the grid to inspect it.'}</p></div>`);
      return;
    }
    const p = TW.placements.find(x => x.id === TW.selectedPlacementId);
    if (!p) {
      const elsewhere = TW.away.get(TW.selectedPlacementId);
      draw(elsewhere ? String(awaySelectionHtml(elsewhere)) : '');
      return;
    }
    const english = globalThis.TimetableMeetingPolicy?.isEnglish(p);
    const field = (label, value) => `<div class="tw-sel-field"><dt>${label}</dt><dd>${value}</dd></div>`;
    // A count of 0 is a count; only a missing one is unknown.
    const count = value => (value === null || value === undefined || value === '' || !Number.isFinite(Number(value)))
      ? '—' : esc(Number(value).toLocaleString('en-US'));
    // The section's teacher by the one-teacher rule (a meeting row can carry a
    // stale name, so the meetings list below names no one).
    const teacher = window.TimetableSectionTeacher.teacherOf(p);
    const teacherWords = window.TimetableSectionTeacher.words;
    const teacherHint = teacher.hint ? `<span class="tw-sel-hint">${esc(teacher.hint)}</span>` : '';
    const teacherHtml = teacher.state === 'tbd' ? `${esc(teacherWords.tbd)}${teacherHint}`
      // Not shown, and why (an English section with no one complete pattern).
      : teacher.state === 'unknown' ? `${esc(teacherWords.unknown)}${teacherHint}`
      : teacher.state === 'named' ? `<bdi>${esc(teacher.name)}</bdi>` : esc(teacherWords.none);
    // What is wrong with this section, from the board's one issue model: what
    // blocks publishing or lowers quality (context stays in the Issues tab),
    // each naming what it is about — a pair shows both sections. An item from
    // before the last edit says so, as in Issues (the card does not ring for it).
    const ownRows = buildBoardIssues().rows.filter(row => !row.quiet && row.tone !== 'info' && row.tone !== 'registration' && row.ids.includes(String(p.id)));
    const ownIssues = ownRows.length
      ? `<h3 class="tw-sel-subhead">${IS_AR ? 'مشاكل هذه الشعبة' : 'This section’s issues'}</h3><ul class="tw-sel-issues">${ownRows.map(row =>
        `<li data-tone="${row.tone}"><span class="ux-tone-icon" data-tone="${row.tone}" role="img" aria-label="${esc(TONE_LEAD[row.tone])}"></span>`
        + `<span><span class="tw-issue-kind">${esc(issueKindLabel(row.kind))}${row.pending ? ` · ${esc(issuePendingWord())}` : ''}</span> <bdi class="tw-sel-issue-subject">${isolateTimes(row.subject)}</bdi>${row.detail ? `<span class="tw-sel-hint"><bdi>${isolateTimes(row.detail)}</bdi></span>` : ''}</span></li>`).join('')}</ul>`
      : '';
    const meetings = (p.meetings || []).map(m => `<li class="ux-meta"><span>${dayHtml(m.day)}</span><bdi dir="ltr">${esc(m.start_time)}–${esc(m.end_time)}</bdi><bdi>${esc(english ? TimetableMeetingPolicy.roomLabel(p, IS_AR) : meetingRoomText(m.room, p))}</bdi></li>`).join('');
    const editable = workspaceCanEdit();
    // Change room (5c) and Move… (5e); why each is held is written into
    // #twSelActionNote by syncSelectionActions, right after this draw.
    const roomAction = roomActionHtml(p);
    const moveAction = moveActionHtml(p);
    const registrarLabel = hasCapacity(p) ? CAP_WORDS.registrarCapacity : (IS_AR ? 'السعة' : 'Capacity');
    const registrarValue = Number.isFinite(Number(p.available_capacity)) && p.available_capacity !== null && p.available_capacity !== '' ? Number(p.available_capacity).toLocaleString('en-US') : '—';
    draw(`
      <div class="tw-sel-head">
        <div class="tw-sel-title"><bdi>${esc(p.course_code)}</bdi> <bdi>${esc(p.section)}</bdi></div>
        ${p.course_name ? `<div class="tw-sel-sub">${esc(compactCourseName(p.course_name))}</div>` : ''}
        ${p.is_locked ? `<span class="pill-status pill-b">${IS_AR ? 'الوقت مقفل' : 'Time locked'}</span>` : ''}
      </div>
      ${ownIssues}
      ${english ? `<div class="tw-pattern-label">${esc(TimetableMeetingPolicy.label(p, IS_AR))} · SUN / MON / WED / THU</div><button type="button" class="tw-pattern-action" data-focus-key="pattern" data-tw-mutation ${editable ? '' : 'disabled'} onclick="chooseEnglishWorkspacePattern({type:'move',placement_id:${p.id}})">${IS_AR ? 'تغيير نمط الشعبة' : 'Change section pattern'}</button>` : ''}
      <dl class="tw-sel-fields">
        ${field(IS_AR ? 'اليوم' : 'Day', dayHtml(p.day))}
        ${field(IS_AR ? 'الوقت' : 'Time', `<bdi>${esc(p.start_time)}–${esc(p.end_time)}</bdi>`)}
        ${field(IS_AR ? 'القاعة' : 'Room', `<bdi>${esc(placementRoomText(p) || (IS_AR ? 'لم تُحدَّد' : 'Not set'))}</bdi>${roomAction}`)}
        ${field(IS_AR ? 'المدرس' : 'Teacher', teacherHtml)}
        ${capacityEditable(p) || p.max_students_lock === 'shared' ? '' : `<div class="tw-sel-field"><dt>${esc(registrarLabel)}</dt><dd>${esc(registrarValue)}</dd></div>`}
        ${field(IS_AR ? 'المسجلون' : 'Registered', count(p.registered_count))}
      </dl>
      ${roomAction || moveAction || isOverlayPlacement(p) ? '<p class="tw-sel-help" id="twSelActionNote" hidden></p>' : ''}
      ${programmeMarkHtml(p)}
      ${meetings ? `<h3 class="tw-sel-subhead">${IS_AR ? 'جميع لقاءات الشعبة' : 'All meetings of this section'}</h3><ul class="tw-sel-meetings">${meetings}</ul>` : ''}
      <div class="tw-sel-actions">
        ${moveAction}
        <button type="button" class="btn btn-sm btn-neutral" data-focus-key="lock" data-tw-mutation ${editable ? '' : 'disabled'} title="${esc(T.lockHelp)}" onclick="toggleLock(${p.id})">${p.is_locked ? (IS_AR ? 'فتح قفل الوقت' : 'Unlock time') : (IS_AR ? 'قفل الوقت' : 'Lock time')}</button>
        <button type="button" class="btn btn-sm btn-outline-danger" data-focus-key="remove" data-tw-mutation ${editable ? '' : 'disabled'} onclick="removePlacement(${p.id})">${IS_AR ? 'إزالة من الجدول' : 'Remove from timetable'}</button>
      </div>
      <p class="tw-sel-help">${esc(T.lockHelp)}</p>
    `);
    // A redraw of the same content leaves the nodes as they were: bring the
    // actions in line with the gate now.
    syncSelectionActions();
  } else if (tab === 'capacity') {
    const courses = (TW.capacityData && TW.capacityData.courses) || [];
    if (courses.length === 0) {
      body.innerHTML = `<div class="tw-empty" style="padding:24px"><p>${IS_AR ? 'لا توجد بيانات سعة' : 'No capacity data'}</p></div>`;
      return;
    }
    const t = (TW.capacityData && TW.capacityData.totals) || {};
    let html = `<dl class="tw-cap-totals">
      <div><dt>${IS_AR ? 'الطلب' : 'Demand'}</dt><dd class="tnum">${esc((t.demand || 0).toLocaleString('en-US'))}</dd></div>
      <div><dt>${IS_AR ? 'السعة' : 'Seats'}</dt><dd class="tnum">${esc((t.raw_capacity || 0).toLocaleString('en-US'))}</dd></div>
      <div${(t.deficit || 0) > 0 ? ' data-tone="critical"' : ''}><dt>${IS_AR ? 'العجز' : 'Short'}</dt><dd class="tnum">${esc((t.deficit || 0).toLocaleString('en-US'))}</dd></div>
    </dl>`;
    // Most constrained first: the courses short of seats lead.
    const ordered = [...courses].sort((a, b) => (b.deficit || 0) - (a.deficit || 0) || (b.demand || 0) - (a.demand || 0));
    ordered.slice(0, 30).forEach(c => {
      const pct = c.demand > 0 ? Math.min(100, Math.round((c.raw_capacity / c.demand) * 100)) : 100;
      html += `<div class="tw-cap-row"${c.deficit > 0 ? ' data-tone="critical"' : ''}>
        <div class="tw-cap-line"><bdi class="fw-semibold">${esc(c.course_code)}</bdi><span class="tnum">${c.raw_capacity} / ${c.demand}${c.deficit > 0 ? ` <strong>−${c.deficit}</strong>` : ''}</span></div>
        <div class="tw-cap-bar"><i style="width:${pct}%"></i></div>
      </div>`;
    });
    if (courses.length > 30) html += `<p class="tw-pane-note">${IS_AR ? `${courses.length - 30} مقرراً آخر في تبويب الطلب.` : `${courses.length - 30} more courses in the Demand tab.`}</p>`;
    body.innerHTML = html;
  } else if (tab === 'demand') {
    renderDemandTable(body);
  } else if (tab === 'mri') {
    renderMriPanel(body);
  }
}

function renderMriPanel(body) {
  const activeBoard = TW.boards.find(b => b.id === TW.boardId) || {};
  const conflicts = boardConflicts();
  const overlaps = conflicts.overlaps || [];
  const iClashes = conflicts.instructor_clashes || [];
  const rClashes = conflicts.room_clashes || [];
  const crossBoard = activeBoardCrossBoardClashes();
  const roomShortages = activeBoardRoomShortages();
  const roomsAssessed = Boolean(TW.quality?.rooms?.assessed);
  const impact = conflicts.student_impact || {};
  const capacity = TW.capacityData || {};
  const capTotals = capacity.totals || {};
  const capCourses = capacity.courses || [];
  const deficitCourses = capCourses.filter(c => (c.deficit || 0) > 0);
  const primary = activeBoard.primary_count || 0;
  const visitor = activeBoard.visitor_count || 0;
  const students = primary + visitor;
  const boardStudents = TW.boards.map(b => (b.primary_count || 0) + (b.visitor_count || 0));
  const avgBoardStudents = boardStudents.length
    ? Math.round(boardStudents.reduce((sum, n) => sum + n, 0) / boardStudents.length)
    : 0;
  const studentDelta = Math.abs(students - avgBoardStudents);
  const criticalOverlaps = overlaps.filter(o => !isWarningOverlap(o));
  const warningOverlaps = overlaps.filter(isWarningOverlap);
  // The same counts as the Issues tab (one model); demand deficits are MRI's own.
  const issueCounts = buildBoardIssues().counts;
  const critical = issueCounts.critical;
  const warnings = issueCounts.warning + deficitCourses.length;
  const affected = impact.affected_count || 0;
  const blocked = impact.blocked_count || 0;
  // A non-blocking overlap is common course demand students can route round,
  // so it weighs what a potential cross-board demand overlap weighs.
  const pressure = Math.min(100, Math.round(
    criticalOverlaps.length * 28 +
    warningOverlaps.length * 4 +
    iClashes.length * 20 +
    rClashes.length * 12 +
    roomShortages.length * 12 +
    crossBoard.length * 4 +
    deficitCourses.length * 8 +
    Math.min(25, Math.ceil(affected / 4)) +
    blocked * 2
  ));
  const status = pressure >= 70 ? 'critical' : pressure >= 35 ? 'watch' : 'stable';

  const rows = [
    {
      key: 'student-flow',
      label: 'Student flow (selected board)',
      value: affected,
      max: Math.max(1, students),
      tone: blocked > 0 ? 'critical' : affected > 0 ? 'watch' : 'stable',
      detail: `${affected} affected, ${impact.resolvable_count || 0} reroutable, ${blocked} blocked`,
    },
    {
      key: 'time-layer',
      label: 'Same-board clash',
      value: overlaps.length,
      max: Math.max(1, TW.placements.length),
      tone: criticalOverlaps.length ? 'critical' : warningOverlaps.length ? 'watch' : 'stable',
      detail: `${criticalOverlaps.length} same-board time clashes, ${warningOverlaps.length} non-blocking overlaps`,
    },
    {
      key: 'cross-board-clash',
      label: 'Potential demand overlap',
      value: crossBoard.length,
      max: Math.max(1, TW.boards.length * 4),
      tone: crossBoard.length ? 'watch' : 'stable',
      detail: `${crossBoard.length} overlapping course-demand pairs; assigned seating is assessed separately`,
    },
    {
      key: 'capacity-layer',
      label: 'Capacity layer',
      value: capTotals.deficit || 0,
      max: Math.max(1, capTotals.demand || 1),
      tone: (capTotals.deficit || 0) > 0 ? 'watch' : 'stable',
      detail: `${deficitCourses.length} courses under capacity`,
    },
    {
      key: 'resource-layer',
      label: 'Room/instructor layer',
      value: iClashes.length + rClashes.length + roomShortages.length,
      max: Math.max(1, TW.placements.length),
      tone: (iClashes.length || rClashes.length) ? 'critical' : (roomShortages.length || !roomsAssessed) ? 'watch' : 'stable',
      detail: `${iClashes.length} instructor clashes, ${rClashes.length} room double-bookings; ${roomsAssessed ? roomShortages.length + ' meetings lack a suitable room' : 'room suitability unknown'}`,
    },
    {
      key: 'term-layer',
      label: 'Term/board layer',
      value: studentDelta,
      max: Math.max(1, avgBoardStudents),
      tone: studentDelta > Math.max(15, avgBoardStudents * 0.35) ? 'watch' : 'stable',
      detail: `Term ${activeBoard.nominal_term || '-'} | ${students} students vs ${avgBoardStudents || 0} board average`,
    },
  ];

  const topPairs = [
    ...roomShortages.map(room => ({ kind: 'Room suitability', tone: 'watch', ids: room.placement_ids,
      title: room.course_code || room.course_key || room.room || (IS_AR ? 'بلا قاعة' : 'No room'),
      detail: `${(room.reasons || []).join(', ')}; required capacity ${room.required_capacity ?? '—'}` })),
    ...[...criticalOverlaps, ...warningOverlaps].map(o => ({
      kind: isWarningOverlap(o) ? 'Same-board overlap (non-blocking)' : 'Same-board time clash',
      tone: isWarningOverlap(o) ? 'watch' : 'critical',
      ids: o.ids || [],
      title: (o.sections || []).join(' / '),
      detail: o.detail || '',
    })),
    ...crossBoard.slice(0, 6).map(c => ({
      kind: 'Potential demand overlap',
      tone: 'watch',
      ids: c.ids || [c.placement_a_id, c.placement_b_id].filter(Boolean),
      targetBoard: c.board_a_id === TW.boardId ? c.board_b_id : c.board_a_id,
      title: `${c.section_a} <-> ${c.section_b}`,
      detail: `${c.overlap_count} students requesting both courses | ${c.board_a_label} <-> ${c.board_b_label}`,
    })),
    ...deficitCourses.slice(0, 4).map(c => ({
      kind: 'Capacity',
      tone: 'watch',
      title: c.course_code,
      detail: `${c.demand} demand / ${c.raw_capacity} seats / ${c.deficit} deficit`,
    })),
  ].slice(0, 10);

  const studentDetails = (impact.overlap_details || []).slice(0, 5);

  body.innerHTML = `
    <div class="tw-mri">
      <div class="tw-mri-hero ${status}">
        <div>
          <div class="tw-mri-kicker">Timetable MRI</div>
          <div class="tw-mri-title">${esc(activeBoard.label || 'No board selected')}</div>
          <div class="tw-mri-sub">${students} students scanned across ${TW.placements.length} placed sections</div>
        </div>
        <div class="tw-mri-score">
          <span>${pressure}</span>
          <small>pressure</small>
        </div>
      </div>

      <div class="tw-mri-scan" aria-label="MRI pressure scan">
        ${rows.map(r => `<span class="${r.tone}" style="--w:${mriPct(r.value, r.max)}%"></span>`).join('')}
      </div>

      <div class="tw-mri-metrics">
        <div><span>${critical}</span><small>critical</small></div>
        <div><span>${warnings}</span><small>warnings</small></div>
        <div><span>${affected}</span><small>affected</small></div>
        <div><span>${capTotals.deficit || 0}</span><small>seat gap</small></div>
      </div>

      <div class="tw-mri-section-title">Diagnostic Layers</div>
      ${rows.map(r => `
        <button class="tw-mri-layer ${r.tone}" type="button" data-mri-layer="${esc(r.key)}">
          <span class="tw-mri-layer-main">
            <strong>${esc(r.label)}</strong>
            <em>${esc(r.detail)}</em>
          </span>
          <span class="tw-mri-bar"><i style="width:${mriPct(r.value, r.max)}%"></i></span>
        </button>
      `).join('')}

      <div class="tw-mri-section-title">Hot Spots</div>
      ${topPairs.length ? topPairs.map(h => `
        <button class="tw-mri-hotspot ${h.tone}" type="button"
          ${h.ids ? `data-ids='${JSON.stringify(h.ids)}'` : ''}
          ${h.targetBoard ? `data-board-target="${h.targetBoard}"` : ''}>
          <span>${esc(h.kind)}</span>
          <strong>${esc(h.title || '-')}</strong>
          <em>${esc(h.detail || '')}</em>
        </button>
      `).join('') : `<div class="tw-mri-empty">No active hot spots in this board.</div>`}

      <div class="tw-mri-section-title">Student Impact Slice (selected board)</div>
      ${studentDetails.length ? studentDetails.map(d => `
        <div class="tw-mri-students ${d.blocked ? 'critical' : 'stable'}">
          <div><strong>${esc((d.courses || []).join(' / '))}</strong><span>${d.affected} affected</span></div>
          <small>${d.resolvable ? 'Alternative route exists' : 'No clean route found'}${(d.students || []).length ? ' | sample: ' + esc((d.students || []).join(', ')) : ''}</small>
        </div>
      `).join('') : `<div class="tw-mri-empty">No student overlap slice for this board.</div>`}
    </div>
  `;

  wireMriInteractions(body);
}

function mriPct(value, max) {
  if (!max || max <= 0) return 0;
  return Math.max(3, Math.min(100, Math.round((value / max) * 100)));
}

// The server decides an overlap's severity once (H15): critical when it is
// same-course or leaves students with no clash-free pair of sections, a
// warning when they can route round it. A row without one stays critical.
function isWarningOverlap(overlap) {
  return overlap?.severity === 'warning';
}

/* The loaded conflicts when they describe the current board, else none: between
   a board switch and that board's own answer (or after a failed load) the
   previous board's clashes are never shown or counted as this board's. */
function boardConflicts() {
  return boardConflictsKnown() ? (TW.conflicts || {}) : {};
}
function boardConflictsKnown() {
  return Boolean(TW.boardId) && TW.conflictsBoardId === TW.boardId;
}

function activeBoardCrossBoardClashes() {
  const boardId = String(TW.boardId);
  return (boardConflicts().cross_board_conflicts || []).filter(c =>
    String(c.board_a_id) === boardId || String(c.board_b_id) === boardId
  );
}

/* Point at cards: a short animation that removes itself (it used to stay,
   and several cards then looked selected). Reduced motion gets a still mark
   for the same time. */
function highlightWorkspacePlacements(ids) {
  document.querySelectorAll('.tw-card.highlight').forEach(c => c.classList.remove('highlight'));
  // A student group shown alone may not have the card: all of them do.
  if (TW.groupFocus && (ids || []).some(id => TW.placements.some(p => String(p.id) === String(id)) && !document.querySelector(`#twGrid .tw-card[data-placement-id="${id}"]`))) {
    TW.groupFocus = null;
    renderGrid();
  }
  let firstCard = null;
  (ids || []).forEach(id => {
    const card = document.querySelector(`.tw-card[data-placement-id="${id}"]`);
    if (card) {
      // A card in a table the filter folded: its fold opens first.
      openFoldOf(card);
      // A pulse already running restarts (the class alone would not), and
      // one timer per card, so an earlier call cannot cut a later pulse short.
      void card.offsetWidth;
      card.classList.add('highlight');
      const clear = () => { clearTimeout(card._twLocateTimer); card.classList.remove('highlight'); };
      card.addEventListener('animationend', clear, { once: true });
      clearTimeout(card._twLocateTimer);
      card._twLocateTimer = setTimeout(clear, 1600);
      if (!firstCard) firstCard = card;
    }
  });
  if (firstCard) {
    // Tab into the board reaches it; the keyboard stays where it is.
    boardNav?.active(firstCard.dataset.focusKey);
    firstCard.scrollIntoView({ behavior: 'smooth', block: 'nearest' });
  }
  return firstCard;
}

function wireMriInteractions(body) {
  body.querySelectorAll('.tw-mri-hotspot').forEach(row => {
    row.addEventListener('click', async () => {
      const targetBoard = parseInt(row.dataset.boardTarget || '', 10);
      let ids = [];
      try { ids = JSON.parse(row.dataset.ids || '[]'); } catch {}
      if (Number.isFinite(targetBoard) && targetBoard && targetBoard !== TW.boardId) {
        await selectBoard(targetBoard);
      }
      if (ids.length) highlightWorkspacePlacements(ids);
    });
  });
}

async function toggleLock(pid) {
  if (!workspaceCanEdit()) return;
  if (isOverlayPlacement(TW.placements.find(x => x.id === pid))) { notify.warning(REFUSAL.overlay); return; }
  await twFetch(`/ops/tw/placements/${pid}/lock/`, {
    method: 'POST', headers: {'Content-Type': 'application/json'}, body: '{}',
  });
  await selectBoard(TW.boardId);
}

async function removePlacement(pid) {
  if (!workspaceCanEdit()) return;
  if (isOverlayPlacement(TW.placements.find(x => x.id === pid))) { notify.warning(REFUSAL.overlay); return; }
  const scenarioAtStart = TW.scenarioId;
  const boardAtStart = TW.boardId;
  const ok = await dlg.confirm({ title: IS_AR ? 'إزالة الشعبة؟' : 'Remove placement?', kind: 'danger' });
  if (!ok) return;
  if (TW.scenarioId !== scenarioAtStart || TW.boardId !== boardAtStart || !workspaceCanEdit()) return;
  // Capture placement data before removing for undo
  const p = TW.placements.find(x => x.id === pid);
  const data = await twFetch(`/ops/tw/placements/${pid}/remove/`, {
    method: 'POST', headers: {'Content-Type': 'application/json'}, body: '{}',
  });
  if (!data) return;
  if (p) {
    TW.undoStack.push({ type: 'remove', placement_id: pid,
      board_id: boardAtStart, term_section_id: p.term_section_id,
      day: p.day, start_time: p.start_time, end_time: p.end_time, room: p.room || '' });
    if (data.removed_placements?.length > 1) TW.undoStack.at(-1).meetings = TimetableMeetingPolicy.snapshot(data.removed_placements);
    TW.redoStack = [];
  }
  TW.selectedPlacementId = null;
  await selectBoard(TW.boardId);
  updateUndoRedoButtons();
}

/* ── Helpers ── */
function updateValidationBadge() {
  const badge = $('twValidationBadge');
  if (!badge) return;
  badge.hidden = !TW.scenario;
  if (!TW.scenario) return;
  const published = TW.scenario.status === 'published';
  badge.className = `pill-status ${published ? 'pill-g' : 'pill-a'}`;
  badge.textContent = published ? T.published : T.draft;
}

function updateQuickStats() {
  renderWorkspaceQuality();
  renderBoardTabs();
}

/* The scenario's quality is a full seating evaluation — the heaviest read this
   page makes. It is scenario-wide, so a board switch reuses it; only a write
   (TW.dataVersion) or a reload makes it stale. With `lens` it also brings the
   plan lens from the same seating (`quality/?lens=1`, contract C): asked
   while lensWanted() — the board's read passes it — and by a Refresh or a
   saved mark. One read is in flight at a time: a request joins it when it is
   about the same scenario and data and has the lens or needs none; any other
   starts a new read, and only the newest lands. A read overtaken by a newer
   one ends with it, so a board's load holds until the quality it shows. */
async function refreshWorkspaceQuality(force = false, { lens = lensWanted() } = {}) {
  const scenarioId = TW.scenarioId;
  if (!scenarioId) { TW.quality = null; renderWorkspaceQuality(); return; }
  const version = TW.dataVersion;
  // A lens read also brings the board's programme lanes, unless the board is
  // grouped by section number (the same one seating on the server).
  const lanes = Boolean(lens) && TW.groupBy !== 'section';
  if (!force && TW.quality && TW.qualityVersion === version && (!lens || lensCurrent()) && !lanesWanted()) {
    renderWorkspaceQuality();
    if (!TW.readiness || TW.readinessVersion !== TW.dataVersion) scheduleReadinessRefresh();
    return;
  }
  if (qualityRead && qualityRead.scenarioId === scenarioId && qualityRead.version === version
      && (qualityRead.lens || !lens) && (qualityRead.lanes || !lanes)) {
    return qualityRead.promise;
  }
  const revision = ++qualityLoadRevision;
  if ($('twQualityStatus')) $('twQualityStatus').textContent = IS_AR ? 'جاري تقييم جودة السيناريو…' : 'Evaluating scenario quality…';
  const read = { scenarioId, version, lens, lanes, promise: null };
  read.promise = (async () => {
    let data;
    try {
      // `blockers=1`: who cannot register and what blocks them, off the same
      // seating (the Issues tab's first group); `best=1`: the best seating's
      // counts beside the strip's. `lens=1` stays last.
      data = await twFetch(`/ops/tw/scenarios/${scenarioId}/quality/?blockers=1&best=1${lanes ? '&lanes=1' : ''}${lens ? '&lens=1' : ''}`);
    } finally {
      if (revision === qualityLoadRevision) setQualityRead(null);
    }
    if (revision !== qualityLoadRevision || TW.scenarioId !== scenarioId) {
      renderWorkspaceQuality();
      return qualityRead?.scenarioId === scenarioId ? qualityRead.promise : undefined;
    }
    // The lens and the lanes are their own parts of the answer, never part of
    // the quality.
    const { plan_lens: planLens, board_lanes: boardLanesAnswer, ...quality } = data || {};
    TW.quality = data?.ok ? quality : null;
    TW.qualityVersion = version;
    if (lens) takeLens(data?.ok && planLens ? planLens : null, version);
    const lanesMoved = lanes ? takeLanes(data?.ok ? boardLanesAnswer : null, version) : false;
    // Schedule the publish check first: the panel then says "checking", not
    // "not checked again", for the debounce before it runs.
    scheduleReadinessRefresh();
    // The tones, and with them the filter's view (applyGridView), the new lens.
    renderWorkspaceQuality();
    if (lens) afterLensAnswer(lanesMoved);
    if (lanes) syncLaneHealth();
    const active = document.querySelector('.tw-right .tw-panel-tab.active');
    if (active) renderRightPanel(active.dataset.tab);
  })();
  setQualityRead(read);
  // The count's words say the programmes are being checked (no longer that
  // they could not be read).
  if (lens && hasLensTokens(filterQuery())) applyGridView();
  // The lane bar says the lanes are being sorted.
  if (lanes) renderLaneBar();
  return read.promise;
}
/* Best seating (the strip's toggle): the strip's unseated and clash counts
   and Issues' "Students can't register" rows from the best seating the board
   allows (/scenarios/<id>/best-seating/: proven by an exact count, up to 20 s),
   held for this scenario and data version (appliedBestSeating). Any write, so
   a drag or a move, goes back to the quick seating, the one a move is
   previewed with; pressed again, it goes back at once. A read, so nothing is
   saved, and it stays open on a published scenario. An answer that lands
   after the data changed, or after a reload set its read aside, is dropped;
   one that could not be proven leaves the quick seating, with a warning. */
async function toggleBestSeating() {
  if (appliedBestSeating()) {
    TW.bestSeating = null;
    redrawSeating();
    return;
  }
  const scenarioId = TW.scenarioId;
  if (!scenarioId || TW.busy || (TW.bestSeatingRead && TW.bestSeatingRead.scenarioId === scenarioId)) return;
  const read = { scenarioId, version: TW.dataVersion };
  TW.bestSeatingRead = read;
  renderSeatingToggle();
  let data = null;
  let kept = false;
  try {
    data = await twFetch(`/ops/tw/scenarios/${scenarioId}/best-seating/`);
  } finally {
    kept = TW.bestSeatingRead === read;
    if (kept) TW.bestSeatingRead = null;
  }
  // A reload (another scenario, a finished job) set the read aside, or the
  // data changed meanwhile: the answer is about a timetable no longer shown.
  const current = kept && TW.scenarioId === scenarioId && TW.dataVersion === read.version;
  if (current && data?.ok && !data.assessed) {
    const why = data.reason === 'no_student_demand'
      ? (IS_AR ? 'لا يوجد طلاب لتوزيعهم' : 'there are no students to seat')
      : BEST_SEATING_WHY[data.reason] || (IS_AR ? 'لم يُثبت' : 'not proven');
    notify.warning(IS_AR
      ? `تعذّر حساب أفضل توزيع: ${why}. الأعداد من التوزيع السريع.`
      : `The best seating could not be worked out: ${why}. The counts are the quick seating’s.`);
  }
  if (current && data?.ok && data.assessed) TW.bestSeating = { scenarioId, version: read.version, data };
  redrawSeating();
}
/* The strip and the open inspector tab, after the seating shown changed. */
function redrawSeating() {
  renderWorkspaceQuality();
  const active = document.querySelector('.tw-right .tw-panel-tab.active');
  if (active) renderRightPanel(active.dataset.tab);
}
/* The stat strip. Two scopes (whole scenario / instructors), each number with
   its meaning in its label and its direction in its tone:
   critical blocks something, warning lowers quality, ok meets its target.
   "—" is unknown and says why in its tooltip — never a coloured 0.
   The Issues count is drawn with it: every input of that count (the board's
   conflicts and placements, the quality, the readiness answer, a reset)
   redraws the strip. */
function renderWorkspaceQuality() {
  renderBoardIssueViews();
  const quality = TW.quality;
  // The best seating while it is applied (the Best seating toggle): its seats
  // and clashes stand in for the quick seating's, and the notes beside the
  // counts go (each count is the best).
  const applied = appliedBestSeating();
  const number = value => Number.isFinite(value) ? value.toLocaleString('en-US') : '—';
  const put = (id, value, { tone = null, title = '', danger = false } = {}) => {
    const el = $(id);
    if (!el) return;
    el.textContent = number(value);
    // `.danger` stays on the value: it is what a screen-level check (and the
    // one-teacher tests) read; the row's data-tone draws the bar and the icon.
    el.classList.toggle('danger', Boolean(danger));
    const row = el.parentElement;
    if (row && row.dataset) {
      const finalTone = !Number.isFinite(value) ? 'unknown' : tone;
      if (finalTone) row.dataset.tone = finalTone; else delete row.dataset.tone;
      if (title) row.title = title;
    }
  };
  const lowerIsBetter = IS_AR ? 'الأقل أفضل' : 'Lower is better';

  const seats = applied ? applied.seats : quality?.seats;
  const tiered = seats?.assessed && seats.layout === 'tiered';
  const highRiskRow = $('twStatHighRiskRow');
  const requiredRow = $('twStatRequiredRow');
  if (highRiskRow) highRiskRow.hidden = Boolean(seats?.assessed) && !tiered;
  if (requiredRow) requiredRow.hidden = Boolean(seats?.assessed) && !tiered;
  put('twQualityHighRisk', tiered ? seats.high_risk : null, { tone: tiered ? (seats.high_risk > 0 ? 'critical' : 'ok') : null, danger: tiered && seats.high_risk > 0,
    title: IS_AR ? 'طلاب معرضون للخطر (رسوب سابق أو إعادة مقرر) بلا مقعد في مقرر تخصص أو مقرر مشترك. الأولوية الأولى.' : 'At-risk students (a failed course on record, or retaking one) left without a seat in a major or foundation course. The first priority.' });
  put('twQualityRequired', tiered ? seats.required : null, { tone: tiered ? (seats.required > 0 ? 'critical' : 'ok') : null, danger: tiered && seats.required > 0,
    title: IS_AR ? 'طلبات مقررات التخصص والمقررات المشتركة فوق الحد المسموح دون مقعد.' : 'Requests for major courses, and shared foundations beyond their tolerance, left without a seat.' });
  // Flexible (soft) requests: gen-ed, electives and foundations within tolerance.
  // With the tiered objective off this one number is every unseated request.
  const flexibleLabel = $('twStatFlexibleRow')?.querySelector?.('dt');
  if (flexibleLabel) flexibleLabel.textContent = seats?.assessed && !tiered
    ? (IS_AR ? 'بلا مقعد' : 'Unseated')
    : (IS_AR ? 'مرنة بلا مقعد' : 'Flexible unseated');
  const flexible = tiered ? seats.flexible : seats?.assessed ? seats.total
    : quality?.soft_seats?.assessed ? quality.soft_seats.unresolved : null;
  put('twQualityUnplaced', flexible, { tone: flexible > 0 ? 'warning' : flexible === 0 ? 'ok' : null, danger: flexible > 0,
    title: IS_AR ? 'مقررات عامة واختيارية ومقررات مشتركة ضمن الحد المسموح دون مقعد.' : 'Gen-ed, elective and shared-foundation requests (within tolerance) left without a seat.' });
  // The best seating (`best=1`): the counts of the seating the score ranks best
  // (at-risk first, then required, then flexible) for these sections and times,
  // proven by an exact count. The counts are the quick seating's. A note beside
  // a count says the best only where it differs, or "—" (why in its tooltip)
  // where a count above 0 could not be checked; a count the best matches says
  // so in its own tooltip. Applied, there is nothing to put beside a count.
  const best = applied ? null : quality?.best_seats;
  const bestWhy = BEST_SEATING_WHY;
  const bestOrder = bestSeatingOrder(tiered);
  const putBest = (id, count, bestCount) => {
    const el = $(id);
    if (!el) return;
    // A count is a seating's only while the seating is assessed (else null).
    const checked = Boolean(best) && Number.isFinite(count);
    // An unproven best seating's counts are null.
    const proven = checked && Number.isFinite(bestCount);
    const show = proven ? bestCount !== count : checked && count > 0;
    el.hidden = !show;
    el.textContent = show ? `${IS_AR ? 'الأفضل' : 'best'} ${number(proven ? bestCount : null)}` : '';
    el.title = !show ? '' : proven
      ? `${bestSeatingLead(tiered)}${IS_AR ? '. الرقم بجانبه من التوزيع السريع.' : '. The count beside it is the quick seating’s.'}`
      : `${IS_AR ? 'أفضل توزيع غير معروف' : 'The best seating is unknown'}: ${bestWhy[best.reason] || (IS_AR ? 'لم يُثبت' : 'not proven')}.`;
    if (proven && !show && el.parentElement) el.parentElement.title += IS_AR ? ` أفضل توزيع${bestOrder} يترك العدد نفسه (مُثبت).` : ` The best seating${bestOrder} leaves the same (proven).`;
  };
  putBest('twQualityHighRiskBest', tiered ? seats.high_risk : null, best?.high_risk);
  putBest('twQualityRequiredBest', tiered ? seats.required : null, best?.required);
  putBest('twQualityUnplacedBest', tiered ? seats.flexible : seats?.assessed ? seats.total : null, tiered ? best?.flexible : best?.total);
  // Applied, each unseated count's tooltip says it is the best seating's,
  // and what the quick seating (the one a move is previewed with) leaves.
  const quick = applied?.quick_seats;
  const appliedNote = (id, quickCount) => {
    const row = $(id)?.parentElement;
    if (!applied || !row || !Number.isFinite(quickCount)) return;
    row.title += IS_AR
      ? ` مطبّق: ${bestSeatingLead(tiered)}. التوزيع السريع، الذي تُعاين به اللوحة نقل الشعب، يترك ${number(quickCount)}.`
      : ` Applied: ${bestSeatingLead(tiered).replace(/^The/, 'the')}. The quick seating, which the board previews a move with, leaves ${number(quickCount)}.`;
  };
  if (tiered) {
    appliedNote('twQualityHighRisk', quick?.high_risk);
    appliedNote('twQualityRequired', quick?.required);
  }
  appliedNote('twQualityUnplaced', tiered ? quick?.flexible : quick?.total);
  const clashes = applied ? applied.assigned_student_clashes : quality?.assigned_student_clashes;
  const clashStudents = clashes?.assessed ? (clashes.students ?? clashes.count) : null;
  put('twQualityClashes', clashStudents, { tone: clashStudents > 0 ? 'critical' : clashStudents === 0 ? 'ok' : null, danger: clashStudents > 0,
    title: IS_AR ? 'طلاب في التعيين المُقيّم لديهم شعبتان في وقت واحد.' : 'Students whose evaluated seating puts them in two sections at once.' });
  const rooms = quality?.rooms;
  // No room at all, or a double booking, stops publishing; a room that is merely
  // too small or the wrong type lowers quality.
  const roomsBlock = (rooms?.missing || 0) + (rooms?.clashes || 0) > 0;
  put('twQualityRooms', rooms?.assessed ? rooms.shortages : null, { tone: roomsBlock ? 'critical' : rooms?.shortages > 0 ? 'warning' : rooms?.assessed ? 'ok' : null, danger: rooms?.shortages > 0,
    title: rooms?.assessed
      ? (IS_AR ? `بلا قاعة: ${number(rooms.missing)} · أصغر من اللازم: ${number(rooms.undersized)} · غير مناسبة: ${number(rooms.incompatible)} · تعارض: ${number(rooms.clashes)} من ${number(rooms.physical_meetings)} لقاء` : `No room ${number(rooms.missing)} · too small ${number(rooms.undersized)} · wrong type ${number(rooms.incompatible)} · double-booked ${number(rooms.clashes)} — of ${number(rooms.physical_meetings)} meetings`)
      : (IS_AR ? 'غير مُقيّم' : 'Not assessed') });

  // Instructors: days and idle cover only the instructors the data knows.
  const instructor = quality?.instructor;
  const counted = instructor?.assessed ? instructor.instructors : null;
  if ($('twStatInstructorCount')) $('twStatInstructorCount').textContent = Number.isFinite(counted)
    ? (IS_AR ? `· ${counted.toLocaleString('en-US')} محسوب` : `· ${counted.toLocaleString('en-US')} counted`) : '';
  const noData = instructor?.assessed && counted === 0;
  const noDataTitle = IS_AR ? 'لا توجد بيانات مدرسين لهذا السيناريو.' : 'No instructor data for this scenario.';
  put('twQualityInstructorDays', instructor?.assessed && !noData ? instructor.working_days : null,
    { title: noData ? noDataTitle : `${IS_AR ? 'مجموع أيام الحضور لكل مدرس. يُحتفظ بيوم راحة واحد على الأقل.' : 'Each instructor’s days on campus, summed. At least one day off is kept.'} ${lowerIsBetter}.` });
  put('twQualityInstructorIdle', instructor?.assessed && !noData ? instructor.idle_minutes : null,
    { title: noData ? noDataTitle : `${IS_AR ? 'دقائق الانتظار بين محاضرات المدرس في اليوم نفسه.' : 'Minutes an instructor waits between classes on the same day.'} ${lowerIsBetter}.` });
  // One teacher per section: shown only when the quality endpoint reports it;
  // a warning when more sections lack a teacher than the D10 limit explains.
  const coverage = instructor?.coverage;
  const coverageRow = $('twQualityTeacherCoverageRow');
  if (coverageRow) coverageRow.hidden = !coverage;
  const coverageCell = $('twQualityTeacherCoverage');
  if (coverage && coverageCell) {
    const over = (coverage.tbd || 0) > (coverage.tbd_d10_floor || 0);
    coverageCell.textContent = `${(coverage.assigned || 0).toLocaleString('en-US')} / ${((coverage.assigned || 0) + (coverage.tbd || 0)).toLocaleString('en-US')}`;
    coverageCell.title = teacherCoverageText(coverage);
    coverageCell.classList.toggle('danger', over);
    if (coverageRow?.dataset) coverageRow.dataset.tone = over ? 'warning' : 'ok';
  }

  renderSeatingToggle();
  const status = $('twQualityStatus');
  if (!status) return;
  if (!TW.scenarioId) { status.textContent = IS_AR ? 'اختر سيناريو لعرض جودة الجدول.' : 'Select a scenario to view timetable quality.'; return; }
  if (!quality) { status.textContent = IS_AR ? 'التقييم غير متاح؛ — تعني غير معروف.' : 'Assessment unavailable; — means unknown.'; return; }
  status.textContent = applied
    ? (IS_AR ? 'تم تحديث مؤشرات الجودة؛ أعداد المقاعد من أفضل توزيع.' : 'Quality figures updated; the seat counts are the best seating’s.')
    : (IS_AR ? 'تم تحديث مؤشرات الجودة.' : 'Quality figures updated.');
}
/* The best seating's answer while it is applied (the Best seating toggle,
   toggleBestSeating, which holds only a proven one): held for the scenario
   open and the data as it is now, so any write (a drag, a move, an undo) sets
   it aside. Else null: the strip and Issues show the quick seating. */
function appliedBestSeating() {
  const held = TW.bestSeating;
  if (!held || held.scenarioId !== TW.scenarioId || held.version !== TW.dataVersion) return null;
  return held.data;
}
/* The Best seating toggle on the whole scenario's heading line: hidden with no
   scenario open; pressed while the best seating is applied; busy (and its
   words say so) while it is worked out, so a second press waits for it; off
   while the page is busy, or with no quick seating to compare with. A tooltip
   says what pressing it does. */
function renderSeatingToggle() {
  const toggle = $('twSeatingToggle');
  if (!toggle) return;
  const applied = Boolean(appliedBestSeating());
  const reading = Boolean(TW.bestSeatingRead) && TW.bestSeatingRead.scenarioId === TW.scenarioId;
  const seated = Boolean(TW.quality?.seats?.assessed);
  toggle.hidden = !TW.scenarioId;
  toggle.disabled = Boolean(TW.busy) || (!applied && !reading && !seated);
  toggle.setAttribute?.('aria-pressed', String(applied));
  if (reading) toggle.setAttribute?.('aria-busy', 'true'); else toggle.removeAttribute?.('aria-busy');
  toggle.textContent = reading ? (IS_AR ? 'جارٍ الحساب…' : 'Working out…') : (IS_AR ? 'أفضل توزيع' : 'Best seating');
  toggle.title = reading
    ? (IS_AR ? 'يُحسب أفضل توزيع للطلاب على هذه الشعب والأوقات…' : 'Working out the best seating of the students into these sections and times…')
    : applied
      ? (IS_AR ? 'الأعداد وتبويب المشكلات من أفضل توزيع (مُثبت). اضغط للعودة إلى التوزيع السريع.' : 'The counts and Issues show the best seating (proven). Press to go back to the quick seating.')
      : seated
        ? (IS_AR ? 'احسب أفضل توزيع للطلاب على هذه الشعب والأوقات (حساب دقيق، حتى 20 ثانية) واعرضه في هذه الأعداد وفي تبويب المشكلات. أي تغيير في الجدول يعيد التوزيع السريع، الذي تُعاين به اللوحة نقل الشعب. لا يُحفظ شيء.' : 'Work out the best seating of the students into these sections and times (an exact count, up to 20 s) and show it in these counts and in Issues. Any change to the timetable goes back to the quick seating, which the board previews a move with. Nothing is saved.')
        : (IS_AR ? 'لا توجد أعداد مقاعد للمقارنة بها.' : 'There are no seat counts to compare it with.');
}
/* Why the best seating is unknown, in words: the strip's notes and the
   toggle's warning. */
const BEST_SEATING_WHY = {
  too_large: IS_AR ? 'طرق التوزيع أكثر من أن تُفحص' : 'too many ways to seat the students to check',
  out_of_time: IS_AR ? 'لم يُثبت في الوقت المتاح' : 'not proven in the time allowed',
  assessment_failed: IS_AR ? 'تعذّر الحساب الدقيق' : 'the exact count failed',
};
/* The best seating (`quality/?best=1`, `best_seats`): the seating the score
   ranks best for the scenario's sections and times, proven by an exact count.
   Tiered, it ranks the rows in order, so a later row's best is the best given
   the rows above it; with tiering off it is the lowest total. Its words, for
   the strip's notes (above) and the Issues rows. Defined here, beside the
   strip, so a test that loads the strip on its own has them. */
const bestSeatingOrder = tiered => (!tiered ? ''
  : IS_AR ? ' (المعرضون للخطر أولاً، ثم الأساسية، ثم المرنة)' : ' (at-risk first, then required, then flexible)');
const bestSeatingLead = tiered => (IS_AR
  ? `أفضل توزيع للطلاب على هذه الشعب والأوقات، مُثبت بحساب دقيق${bestSeatingOrder(tiered)}`
  : `The best seating of the students into these sections and times, proven by an exact count${bestSeatingOrder(tiered)}`);
function activeBoardRoomShortages() {
  const ids = new Set(TW.placements.map(placement => String(placement.id)));
  return (TW.quality?.rooms?.details || []).filter(detail => (detail.placement_ids || []).some(id => ids.has(String(id))));
}

/* esc() now in shared-utils.js */

/* ── Capacity ── */
async function loadCapacity() {
  if (!TW.boardId) return;
  const boardId = TW.boardId;
  const scenarioId = TW.scenarioId;
  const data = await twFetch(`/ops/tw/boards/${TW.boardId}/capacity/`);
  if (TW.boardId !== boardId || TW.scenarioId !== scenarioId) return;
  if (data) {
    TW.capacityData = data;
    // If capacity tab is active, re-render
    const activeTab = document.querySelector('.tw-right .tw-panel-tab.active');
    if (activeTab && ['capacity', 'demand', 'mri'].includes(activeTab.dataset.tab)) {
      renderRightPanel(activeTab.dataset.tab);
    }
  }
}

/* ── Demand tab: every course's demand against this board's seats ── */
function renderDemandTable(body) {
  const courses = (TW.capacityData && TW.capacityData.courses) || [];
  if (courses.length === 0) {
    body.innerHTML = `<div class="tw-empty tw-empty-sm"><p>${IS_AR ? 'لا توجد بيانات طلب بعد.' : 'No demand data yet.'}</p></div>`;
    return;
  }
  const t = (TW.capacityData && TW.capacityData.totals) || {};
  const rows = courses.map(c => `<tr${c.deficit > 0 ? ' data-tone="critical"' : ''}>
      <th scope="row"><bdi>${esc(c.course_code)}</bdi></th>
      <td>${c.demand}</td><td>${c.raw_capacity}</td><td>${c.placed_sections}</td>
      <td>${c.deficit > 0 ? `−${c.deficit}` : '0'}</td>
    </tr>`).join('');
  body.innerHTML = `<table class="tw-table tnum">
    <thead><tr>
      <th scope="col">${IS_AR ? 'المقرر' : 'Course'}</th>
      <th scope="col">${IS_AR ? 'الطلب' : 'Demand'}</th>
      <th scope="col">${IS_AR ? 'المقاعد' : 'Seats'}</th>
      <th scope="col">${IS_AR ? 'الشعب' : 'Sections'}</th>
      <th scope="col">${IS_AR ? 'العجز' : 'Short'}</th>
    </tr></thead>
    <tbody>${rows}</tbody>
    <tfoot><tr${(t.deficit || 0) > 0 ? ' data-tone="critical"' : ''}>
      <th scope="row">${IS_AR ? 'الإجمالي' : 'Total'}</th>
      <td>${t.demand || 0}</td><td>${t.raw_capacity || 0}</td><td>${t.course_count || 0}</td>
      <td>${(t.deficit || 0) > 0 ? `−${t.deficit}` : '0'}</td>
    </tr></tfoot>
  </table>`;
}

/* ── The board's issues: one model (design record §7) ──
   The cards, the Issues tab and its count, the inspector rail and the board's
   button all read buildBoardIssues(). Severity follows what the server does:
   critical blocks publishing, warning lowers quality, info is context. Info
   never rings a card and is never counted.

   Each source says whether it is known and fresh. The board's clashes are
   known once loaded for this board; the quality check and the publish check
   are fresh when they answered about the current data (dataVersion). A row
   from a stale check is listed as being checked and gives its card no tone; a
   meeting that needs a room and has none is read from the board itself and
   never waits for a check. */
const ISSUE_KINDS = {
  // A course some students cannot register for (the quality check's seating);
  // each row says why in its own words (`label`).
  registration:    { tone: 'registration', en: 'Can’t register',             ar: 'لا يستطيعون التسجيل' },
  // An English course and a co-course whose shared students cannot all take
  // both (the quality check's English access rule), listed with them.
  englishAccess:   { tone: 'registration', en: 'English access',             ar: 'إتاحة الإنجليزية' },
  time:            { tone: 'critical', en: 'Time clash',                         ar: 'تعارض زمني' },
  instructor:      { tone: 'critical', en: 'Instructor clash',                   ar: 'تعارض مدرّس' },
  room:            { tone: 'critical', en: 'Room double-booked',                 ar: 'القاعة محجوزة مرتين' },
  noRoom:          { tone: 'critical', en: 'No room',                            ar: 'بلا قاعة' },
  blocked:         { tone: 'critical', en: 'On a blocked time',                  ar: 'في وقت محجوب' },
  server:          { tone: 'critical', en: 'Publish check',                      ar: 'فحص النشر' },
  teacherRule:     { tone: 'warning',  en: 'Teacher not available at this time', ar: 'المدرّس غير متاح في هذا الوقت' },
  softOverlap:     { tone: 'warning',  en: 'Overlap students can route round',   ar: 'تداخل يمكن تجاوزه' },
  roomUnset:       { tone: 'warning',  en: 'Room not assigned yet',              ar: 'لم تُحدَّد القاعة بعد' },
  roomSmall:       { tone: 'warning',  en: 'Room too small',                     ar: 'القاعة أصغر من المطلوب' },
  roomUnsuitable:  { tone: 'warning',  en: 'Room unsuitable',                    ar: 'القاعة غير مناسبة' },
  roomElsewhere:   { tone: 'warning',  en: 'Room also booked on another board',  ar: 'القاعة محجوزة في لوحة أخرى' },
  crossBoard:      { tone: 'warning',  en: 'Overlap with another board',         ar: 'تداخل مع لوحة أخرى' },
  offGrid:         { tone: 'warning',  en: 'Outside the grid’s columns',         ar: 'خارج أعمدة الجدول' },
  crossBoardMinor: { tone: 'info',     en: 'Possible overlap with another board', ar: 'تداخل محتمل مع لوحة أخرى' },
  // The Move dialog's verdict only (5e): the board's model has no such row.
  instructorElsewhere: { tone: 'warning', en: 'Teacher also teaching on another board', ar: 'المدرّس يدرّس في لوحة أخرى في الوقت نفسه' },
};
const ISSUE_KIND_ORDER = Object.keys(ISSUE_KINDS);
const TONE_ORDER = ['registration', 'critical', 'warning', 'info'];
const TONE_LEAD = {
  registration: IS_AR ? 'طلاب لا يستطيعون التسجيل' : 'Students can’t register',
  critical: IS_AR ? 'يمنع النشر' : 'Blocks publishing',
  warning: IS_AR ? 'يُضعف الجودة' : 'Lowers quality',
  info: IS_AR ? 'للاطلاع' : 'For context',
};
const issueKindLabel = kind => (IS_AR ? ISSUE_KINDS[kind].ar : ISSUE_KINDS[kind].en);
const dayName = code => dayText(code);
const studentsNeedBoth = n => (IS_AR
  ? pluralAr(n, { zero: 'لا طلاب يحتاجون كليهما', one: 'طالب واحد يحتاج كليهما', two: 'طالبان يحتاجان كليهما', few: '{n} طلاب يحتاجون كليهما', many: '{n} طالباً يحتاجون كليهما', other: '{n} طالب يحتاجون كليهما' })
  : `${n} ${n === 1 ? 'student needs' : 'students need'} both`);
const studentsCount = n => (IS_AR
  ? pluralAr(n, { zero: 'لا طلاب', one: 'طالب واحد', two: 'طالبان', few: '{n} طلاب', many: '{n} طالباً', other: '{n} طالب' })
  : `${n} ${n === 1 ? 'student' : 'students'}`);
/* Why students cannot register for a course: the seating's reason that holds
   the most of them, in a row's own words. */
const REGISTRATION_REASONS = {
  all_clash:      { en: 'Every section clashes',     ar: 'كل شعب المقرر متعارضة' },
  mixed_blockers: { en: 'Full or clashing',          ar: 'شعب المقرر ممتلئة أو متعارضة' },
  full:           { en: 'Sections full',             ar: 'شعب المقرر ممتلئة' },
  reserve_only:   { en: 'Only reserved seats left',  ar: 'لم تبقَ إلا مقاعد محجوزة' },
  no_sections:    { en: 'No section placed',         ar: 'لا شعبة موضوعة' },
  unknown:        { en: 'Not seated',                ar: 'لم يُقبَلوا في شعبة' },
};
/* The registration group's rows for the open board, from the quality check
   (`registration_blockers`): a course drawn on this board, or blocked by a
   section drawn on it. Subject: the course and how many cannot register.
   Detail: the sections that take its times (the ones that take every section
   first, at most three), then the seats a full course needs. The ids are the
   course's and its blockers' meetings on this board, so a click shows both.
   Where the best seating (`best_seats.courses`, same read) leaves out a
   different number of the course's students, the subject ends "best N", and
   the row's tooltip says what that is: the best seating's counts are proven,
   not how they split between courses. A best seating that is unknown shows
   nothing here (the strip says why). While the best seating is applied (the
   Best seating toggle), the rows are its own blockers, with nothing beside. */
function registrationRows(fresh) {
  const applied = appliedBestSeating();
  const blockers = applied ? applied.registration_blockers : TW.quality?.registration_blockers;
  if (!blockers?.assessed || !TW.boardId) return [];
  const best = applied ? null : TW.quality?.best_seats;
  // Null while the best seating is unknown; absent from an older answer.
  const bestByCourse = best?.courses || null;
  const bestTip = n => `${bestSeatingLead(best.layout === 'tiered')}${IS_AR
    ? `، ${n > 0 ? `يبقى فيه ${studentsCount(n)} من هذا المقرر بلا مقعد` : 'لا يبقى فيه أحد من طلاب هذا المقرر بلا مقعد'}. أعداده مُثبتة، أما توزّعها على المقررات فقد يختلف في توزيع آخر بالجودة نفسها.`
    : `, ${n > 0 ? `leaves ${studentsCount(n)} of this course without a seat` : 'seats every student of this course'}. Its counts are proven, not how they split between courses: another seating just as good may split them differently.`}`;
  const here = String(TW.boardId);
  const onBoard = list => (list || []).filter(p => String(p.board_id) === here).map(p => String(p.id));
  const boardLabel = id => (TW.boards.find(b => String(b.id) === String(id)) || {}).label || '';
  return (blockers.courses || []).flatMap(course => {
    const by = course.blocked_by || [];
    const ids = [...onBoard(course.placements), ...by.flatMap(b => onBoard(b.placements))];
    const drawnHere = onBoard(course.placements).length || by.some(b => onBoard(b.placements).length);
    // A course with no placed section is drawn nowhere: every board says it.
    if (!drawnHere && (course.placements || []).length) return [];
    const reasons = course.reasons || {};
    const top = Object.keys(reasons).sort((a, b) => reasons[b] - reasons[a] || a.localeCompare(b))[0];
    const words = REGISTRATION_REASONS[top] || REGISTRATION_REASONS.unknown;
    const name = b => {
      const elsewhere = (b.placements || []).find(p => String(p.board_id) !== here);
      const board = elsewhere && !onBoard(b.placements).length ? boardLabel(elsewhere.board_id) : '';
      return `${b.course_code} ${b.section}${board ? ` (${board})` : ''}`;
    };
    // A section that takes every section of the course is the one to move:
    // when there is one, only such sections are named.
    const decisive = by.filter(b => b.every_section > 0);
    const pick = decisive.length ? decisive : by;
    const shown = pick.slice(0, 3).map(name);
    const more = pick.length - shown.length + (decisive.length ? 0 : Number(course.blocked_by_more) || 0);
    const parts = [];
    if (shown.length) {
      const list = shown.join(IS_AR ? '، ' : ', ') + (more > 0 ? (IS_AR ? ` و${more} غيرها` : ` +${more} more`) : '');
      parts.push(decisive.length ? (IS_AR ? `بسبب ${list}` : `Blocked by ${list}`)
        : (IS_AR ? `تتعارض مع ${list}` : `Clashes with ${list}`));
    }
    if (reasons.full) parts.push(seatsNeeded(reasons.full));
    // A course the best seating seats in full is not in its map: 0.
    const bestCount = bestByCourse ? Number(bestByCourse[course.course_key]) || 0 : null;
    const bestShown = bestCount !== null && bestCount !== course.students;
    return [{
      ids: [...new Set(ids)],
      subject: `${course.course_code} · ${studentsCount(course.students)}${bestShown ? ` · ${IS_AR ? 'الأفضل' : 'best'} ${bestCount}` : ''}`,
      detail: parts.join(' · '),
      extra: { pending: !fresh, label: IS_AR ? words.ar : words.en, ...(bestShown ? { title: bestTip(bestCount) } : {}) },
    }];
  });
}
/* English access (docs/ENGLISH-ACCESS-DOR.md H.37): one row per pair of an
   English course and a co-course whose shared students cannot all take both,
   from the quality check (`english_access.pairs`), on a board that draws
   either course. Subject: the pair and how many cannot take both. Detail: the
   sections that hold the English hours (`binding_sections`), named by the
   course they belong to (`co_course`, which for the English pair can be the
   row's `english`); with none, no detail. The ids are the English course's
   meetings and those sections' on this board, so a click shows both. A pair
   that names an unmeasured English course (`unmeasured`: a section off its
   patterns, about which the measure makes no claim) is not listed. Read once
   this board's placements are loaded. */
function englishAccessRows(fresh) {
  const band = TW.quality?.english_access;
  const pairs = band?.pairs;
  if (!Array.isArray(pairs) || !TW.boardId || TW.loadedBoardId !== TW.boardId) return [];
  const unmeasured = new Set(Object.keys(band.unmeasured || {}));
  const keyOf = p => p.course_key || p.course_code;
  const codeOf = key => String(key || '').split('::')[0].trim();
  const measured = pair => !unmeasured.has(pair.english) && !unmeasured.has(pair.course);
  return pairs.filter(pair => Number(pair.shortfall) > 0 && measured(pair)).flatMap(pair => {
    const courses = [pair.english, pair.course];
    const coCourse = pair.co_course || pair.course;
    const binding = new Set(pair.binding_sections || []);
    const drawn = (TW.placements || []).filter(p => courses.includes(keyOf(p)));
    if (!drawn.length) return [];
    const ids = drawn.filter(p => keyOf(p) === pair.english || binding.has(`${keyOf(p)}_${p.section}`)).map(p => String(p.id));
    const label = sid => (sid.startsWith(`${coCourse}_`) ? `${codeOf(coCourse)} ${sid.slice(coCourse.length + 1)}` : sid);
    const held = [...binding].map(label).join(IS_AR ? '، ' : ', ');
    return [{
      ids: [...new Set(ids)],
      subject: `${codeOf(pair.english)} × ${codeOf(pair.course)} · ${studentsCount(Number(pair.shortfall))}`,
      detail: held ? (IS_AR ? `في ساعات الإنجليزية: ${held}` : `In the English hours: ${held}`) : '',
      extra: { pending: !fresh },
    }];
  });
}
const seatsNeeded = n => (IS_AR
  ? pluralAr(n, { one: 'يحتاج مقعداً واحداً', two: 'يحتاج مقعدين', few: 'يحتاج {n} مقاعد', many: 'يحتاج {n} مقعداً', other: 'يحتاج {n} مقعد' })
  : `needs ${n} ${n === 1 ? 'seat' : 'seats'}`);
/* Escaped text with every time range isolated left to right: inside an
   Arabic line "09:00–10:15" is otherwise painted "10:15–09:00". */
const isolateTimes = text => esc(text).replace(/(\d{1,2}:\d{2})–(\d{1,2}:\d{2})/g, '<bdi dir="ltr">$1–$2</bdi>');

/* The grid's rule (timetable_slot_config.is_on_grid): a teaching day and a
   column start of the meeting's kind — a lab runs more than 80 minutes —
   compared by the one cell key the renderer draws by (E14). English
   meetings have their own table, built from their own times. */
function isPlacementOnGrid(p) {
  if (!DAYS.includes(dayKey(p.day))) return false;
  if (globalThis.TimetableMeetingPolicy?.isEnglish(p)) return true;
  const key = cellKey(p.day, p.start_time);
  const columns = isLabMeeting(p) ? scenarioLabSlots() : scenarioLectureSlots();
  return key != null && columns.some(slot => cellKey(p.day, slot?.start) === key);
}

function computeBoardIssues() {
  const rows = [];
  // Between a board switch and its answer, TW.placements is still the previous
  // board's: nothing read from the placements counts for the new one.
  const placementsKnown = Boolean(TW.boardId) && TW.loadedBoardId === TW.boardId;
  const placements = placementsKnown ? TW.placements : [];
  const byId = new Map(placements.map(p => [String(p.id), p]));
  const conflictsKnown = boardConflictsKnown();
  const conflicts = boardConflicts();
  const quality = TW.quality;
  const qualityFresh = Boolean(quality) && TW.qualityVersion === TW.dataVersion;
  const readinessFresh = Boolean(TW.readiness) && TW.readinessVersion === TW.dataVersion;
  const name = p => `${p.course_code} ${p.section}`;
  const when = p => `${dayName(p.day)} ${p.start_time}–${p.end_time}`;
  const placementsOf = ids => (ids || []).map(id => byId.get(String(id))).filter(Boolean);
  const add = (kind, ids, subject, detail = '', extra = {}) => rows.push({
    kind, tone: ISSUE_KINDS[kind].tone, ids: (ids || []).map(String), subject, detail, pending: false, ...extra,
  });

  // The board's clashes.
  const roomClashIds = new Set();
  if (conflictsKnown) {
    // An overlap students can route round, here or with another board, costs
    // nobody a seat: who it does leave without one is the registration
    // group's, named by its course. Such rows are `quiet`: counted in `counts`
    // (the MRI tab reads them, as it always did), never listed in Issues,
    // never toning a card, never on the badge.
    (conflicts.overlaps || []).forEach(o => {
      const ps = placementsOf(o.ids);
      const subject = (o.sections && o.sections.length ? o.sections : ps.map(name)).join(' / ');
      const detail = [ps[0] ? when(ps[0]) : '', o.shared_students ? studentsNeedBoth(o.shared_students) : ''].filter(Boolean).join(' · ');
      if (isWarningOverlap(o)) add('softOverlap', o.ids, subject, detail, { quiet: true });
      else add('time', o.ids, subject, detail);
    });
    (conflicts.instructor_clashes || []).forEach(c => {
      const ps = placementsOf(c.ids);
      add('instructor', c.ids, [c.instructor, (c.sections || ps.map(name)).join(' / ')].filter(Boolean).join(' — '), ps.map(when).join(' · '));
    });
    (conflicts.room_clashes || []).forEach(c => {
      const ps = placementsOf(c.ids);
      (c.ids || []).forEach(id => roomClashIds.add(String(id)));
      add('room', c.ids, [c.room, (c.sections || ps.map(name)).join(' / ')].filter(Boolean).join(' — '), ps.map(when).join(' · '));
    });
    // A meeting outside its teacher's teaching times: a fault of the card,
    // listed (not quiet) like a missing room; a warning, never a refusal.
    (conflicts.teacher_rule_violations || []).forEach(v => {
      const p = placementsOf(v.ids)[0];
      add('teacherRule', v.ids, [v.instructor, p ? name(p) : String(v.section || '').replace('-', ' ')].filter(Boolean).join(' — '),
        p ? when(p) : `${dayName(v.day)} ${v.start}–${v.end}`);
    });
    // A pair at the publish check's line is a warning there; below it, context.
    const line = Number.isFinite(conflicts.hard_overlap_threshold) ? conflicts.hard_overlap_threshold : Infinity;
    activeBoardCrossBoardClashes().forEach(c => {
      const ids = c.ids || [c.placement_a_id, c.placement_b_id].filter(Boolean);
      add((c.overlap_count || 0) >= line ? 'crossBoard' : 'crossBoardMinor', ids,
        `${c.section_a} ↔ ${c.section_b}`,
        [studentsNeedBoth(c.overlap_count || 0), `${c.board_a_label || ''} ↔ ${c.board_b_label || ''}`].join(' · '),
        { quiet: true });
    });
  }

  // Who cannot register, from the quality check's seating: one row per course
  // drawn on this board, or blocked by a section drawn on it.
  registrationRows(qualityFresh).forEach(row => add('registration', row.ids, row.subject, row.detail, row.extra));
  // English access, from the same check: one row per pair a course drawn here is in.
  englishAccessRows(qualityFresh).forEach(row => add('englishAccess', row.ids, row.subject, row.detail, row.extra));

  // The board itself: rooms, blocked times, the grid's columns.
  const blocked = new Set((TW.scenario?.blocked_slots || []).map(b => `${b.day}|${b.start}`));
  placements.forEach(p => {
    if (p.needs_room && p.room_state === 'unassigned') add('noRoom', [p.id], name(p), when(p));
    else if (p.needs_room && p.room_state === 'unset') add('roomUnset', [p.id], name(p), when(p));
    if (blocked.has(`${p.day}|${p.start_time}`)) add('blocked', [p.id], name(p), when(p));
    // Drawn in the strip under its table (6e): the row points at it there.
    if (!isPlacementOnGrid(p)) add('offGrid', [p.id], name(p), `${when(p)} · ${PARK_WORDS.underTable}`);
  });

  // The quality check: room suitability. "missing" is read from the board above.
  if (quality && placementsKnown) {
    activeBoardRoomShortages().forEach(detail => {
      const ids = (detail.placement_ids || []).map(String).filter(id => byId.has(id));
      const reasons = new Set(detail.reasons || []);
      const subject = [detail.course_code || detail.course_key || '', (detail.rooms || []).join(', ')].filter(Boolean).join(' · ');
      const needs = detail.required_capacity != null ? seatsNeeded(detail.required_capacity) : '';
      const pending = !qualityFresh;
      if (reasons.has('undersized')) add('roomSmall', ids, subject, needs, { pending });
      if (reasons.has('incompatible')) add('roomUnsuitable', ids, subject, '', { pending });
      if (conflictsKnown && reasons.has('clash') && !ids.some(id => roomClashIds.has(id))) add('roomElsewhere', ids, subject, '', { pending });
    });
  }

  // The publish check: what only the server knows (sections placed nowhere,
  // section patterns). What the board shows itself is not repeated.
  if (TW.readiness) {
    boardReadinessBlockers(TW.boardId).forEach(item => {
      // The board's own placements say these once loaded; until then the
      // publish check's items stand in for them.
      if (placementsKnown && (item.code === 'board_sections_without_rooms' || item.code === 'board_blocked_slot_placements')) return;
      if (item.code === 'board_room_conflicts' && conflictsKnown) return;
      // A room or blocked-time item stands for each meeting it counts, as on
      // the other boards' buttons.
      const weight = COUNTED_READINESS_CODES.has(item.code) ? (item.count || 1) : 1;
      add('server', [], readinessItemText(item), '', { pending: !readinessFresh, item, weight });
    });
  }

  rows.sort((a, b) => TONE_ORDER.indexOf(a.tone) - TONE_ORDER.indexOf(b.tone)
    || ISSUE_KIND_ORDER.indexOf(a.kind) - ISSUE_KIND_ORDER.indexOf(b.kind));

  // What tones each card: critical and warning rows from known, fresh sources.
  const byPlacement = new Map();
  rows.forEach(row => {
    // Registration rows name a course, not a fault of its card: the Issues tab says them.
    if (row.quiet || row.tone === 'info' || row.tone === 'registration' || row.pending) return;
    row.ids.forEach(id => {
      const entry = byPlacement.get(id) || { tone: row.tone, kinds: [] };
      if (row.tone === 'critical') entry.tone = 'critical';
      if (!entry.kinds.includes(row.kind)) entry.kinds.push(row.kind);
      byPlacement.set(id, entry);
    });
  });
  // `counts`: every row but who cannot register, as the MRI tab and the board
  // flags have always read them. `shown`: the rows Issues lists (no quiet row).
  const counts = { critical: 0, warning: 0, info: 0 };
  const shown = { registration: 0, critical: 0, warning: 0, info: 0 };
  rows.forEach(row => {
    if (row.tone !== 'registration') counts[row.tone] += row.weight || 1;
    if (!row.quiet) shown[row.tone] += row.weight || 1;
  });
  return {
    rows, byPlacement, counts, shown,
    known: { conflicts: conflictsKnown, placements: placementsKnown, quality: Boolean(quality), readiness: Boolean(TW.readiness) },
    fresh: { quality: qualityFresh, readiness: readinessFresh },
  };
}

/* One model per state of its sources: every redraw (strip, tab, cards,
   buttons) reads the same answer without rebuilding it. */
let issueMemo = null;
function buildBoardIssues() {
  const key = [TW.boardId, TW.loadedBoardId, TW.conflicts, TW.conflictsBoardId, TW.quality, TW.qualityVersion, TW.readiness,
    TW.readinessVersion, TW.dataVersion, TW.placements, TW.scenario, TW.qualityLoading, TW.readinessLoading, TW.bestSeating];
  if (issueMemo && issueMemo.key.every((value, i) => value === key[i])) return issueMemo.model;
  const model = computeBoardIssues();
  issueMemo = { key, model };
  return model;
}

/* The count says how much blocks publishing, or else how much lowers quality;
   context is never counted. */
function issueCountOf(model) {
  return (model.shown.registration + model.shown.critical) || model.shown.warning;
}

/* Tone every card from the model, in place: a check that answers later never
   rebuilds the grid (a drag or a focused card survives it). The filter's view
   follows (applyGridView: titles, dims and the folds' tone counts). */
function applyCardTones() {
  const { byPlacement } = buildBoardIssues();
  document.querySelectorAll('#twGrid .tw-card[data-placement-id]').forEach(card => {
    const entry = byPlacement.get(card.dataset.placementId);
    card.classList.toggle('critical', entry?.tone === 'critical');
    card.classList.toggle('warning', entry?.tone === 'warning');
    const reason = entry ? `${TONE_LEAD[entry.tone]}: ${entry.kinds.map(issueKindLabel).join(', ')}` : '';
    const mark = card.querySelector('.tw-card-tone');
    if (mark) {
      mark.hidden = !entry;
      if (entry) {
        mark.dataset.tone = entry.tone;
        mark.setAttribute('aria-label', reason);
      } else {
        delete mark.dataset.tone;
        mark.removeAttribute('aria-label');
      }
    }
    // The title leads with it (applyGridView writes the title).
    card._twToneReason = reason;
  });
  applyGridView(byPlacement);
}

/* The counts and the card tones follow the data, whichever inspector tab is
   open: a card click opens Selection, and the rail of a collapsed inspector
   exists to say how much is wrong. */
function renderBoardIssueViews() {
  const model = buildBoardIssues();
  setIssuesCount(issueCountOf(model), model.shown.critical + model.shown.registration);
  applyCardTones();
}

/* The Issues tab's count, and the inspector rail's, so a collapsed inspector
   still says how much is wrong. */
function setIssuesCount(total, critical) {
  const text = total > 0 ? total.toLocaleString('en-US') : '';
  const badge = $('twIssuesCount');
  if (badge) {
    badge.textContent = text;
    if (critical > 0) badge.dataset.tone = 'critical';
    else if (total > 0) badge.dataset.tone = 'warning';
    else delete badge.dataset.tone;
  }
  if ($('twRightRailCount')) $('twRightRailCount').textContent = text;
}

/* ── Edit time slots (design record §7.2 item 6, 6f) ──
   The grid's columns for every board of the scenario, in #twSlotDialog: one
   row per column (the slot module's rows and words), lectures then labs.
   Nothing about a time is checked here: a column the server refuses
   (VALIDATION_SLOTS) is marked on the row that was sent at its index, since
   rows move while the dialog is open. A change that leaves meetings outside
   the columns, or takes a column's online-only rule away, is a review step
   of the dialog — the server's list, confirmed by its fingerprint (PR 1) —
   before Save anyway. A list always keeps one row: an empty list is the
   server's defaults, never "no columns". A column's flags are shown and never
   edited (owner, Q4). Edits are never lost: every change is the scenario's
   draft (page memory) until a save lands, and the next open offers it —
   saying so when the saved columns changed since the draft began. */
const SLOT_WORDS = IS_AR ? {
  noScenario: 'اختر سيناريو أولا',
  progress: 'جارٍ حفظ الأعمدة…',
  notSaved: 'لم تُحفظ الأعمدة.',
  kept: 'تعود تعديلاتك عند فتح «تعديل الفترات الزمنية» مرة أخرى.',
  saved: (lectures, labs) => `حُفظت الأعمدة: المحاضرات ${lectures}، المعامل ${labs}.`,
  parked: (lectures, labs, n) => `حُفظت الأعمدة: المحاضرات ${lectures}، المعامل ${labs}؛ أسفل جداولها الآن خارج الأعمدة: ${meetingsCount(n)}.`,
} : {
  noScenario: 'Select a scenario first',
  progress: 'Saving the columns…',
  notSaved: 'The columns were not saved.',
  kept: 'Your edits come back when you open “Edit time slots” again.',
  saved: (lectures, labs) => `Columns saved: ${lectures} lecture, ${labs} lab.`,
  parked: (lectures, labs, n) => `Columns saved: ${lectures} lecture, ${labs} lab; now under their tables, outside the columns: ${meetingsCount(n)}.`,
};
// The refusals a save can meet that have the gate's words; any other is notSaved.
const SLOT_REFUSALS = {
  SCENARIO_PUBLISHED: REFUSAL.published, SCENARIO_BUSY: REFUSAL.busy,
  published: REFUSAL.published, job: REFUSAL.job, busy: REFUSAL.busy,
};
const SLOT_LISTS = ['slot_config', 'lab_slot_config'];
const SLOT_TABLES = { slot_config: 'twSlotLectures', lab_slot_config: 'twSlotLabs' };
const SLOT_FIELDS = ['label', 'start', 'end'];
const SLOT_ICONS = {
  up: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><polyline points="6 15 12 9 18 15"/></svg>',
  down: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><polyline points="6 9 12 15 18 9"/></svg>',
  remove: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" aria-hidden="true"><line x1="18" y1="6" x2="6" y2="18"/><line x1="6" y1="6" x2="18" y2="18"/></svg>',
};
/* Scenario id → its draft: the unsaved rows ({slot_config, lab_slot_config})
   and `base`, the saved columns they started from (slotSignature), so a
   draft older than the saved columns is never offered as if it were current. */
const SLOT_DRAFTS = new Map();
/* The dialog's session: the scenario it edits, its rows and the saved
   columns they started from, the server's marks (row key → {fields, texts}),
   its write out, the step shown ('rows' or 'review'), the review waiting for
   an answer ({resolve}), and the page's hold its alert is about. */
const SLOT = {
  token: 0, scenarioId: null, rows: { slot_config: [], lab_slot_config: [] }, base: '', marks: new Map(),
  pending: false, step: 'rows', review: null, held: '',
};
function slotDialogOpen() {
  return Boolean(window.UXControls?.dialog?.isOpen($('twSlotDialog')));
}
const copySlotRows = rows => Object.fromEntries(SLOT_LISTS.map(list => [list, (rows[list] || []).map(row => ({ ...row, flags: [...row.flags] }))]));
/* The saved columns as rows: the scenario's effective ones (its own, or the
   server's defaults), never the page's. */
function savedSlotRows() {
  const SC = window.TimetableSlotConfig;
  return { slot_config: SC.editorRows(scenarioLectureSlots()), lab_slot_config: SC.editorRows(scenarioLabSlots()) };
}
/* The saved columns as one string (every column's label, start, end and
   flags, lectures then labs): what a draft started from. */
function slotSignature() {
  const saved = savedSlotRows();
  return JSON.stringify(SLOT_LISTS.map(list => saved[list].map(row => [row.label, row.start, row.end, row.flags])));
}
/* Rows that would send what is saved: nothing to keep. */
function slotRowsSendSaved(rows) {
  const SC = window.TimetableSlotConfig;
  const saved = savedSlotRows();
  return SLOT_LISTS.every(list => JSON.stringify(SC.rowsToPayload(rows[list])) === JSON.stringify(SC.rowsToPayload(saved[list])));
}
/* After every change: the rows are the scenario's draft, with the saved
   columns they started from, unless they would send what is saved. */
function rememberSlotDraft() {
  if (TW.scenarioId === SLOT.scenarioId && slotRowsSendSaved(SLOT.rows)) {
    SLOT_DRAFTS.delete(SLOT.scenarioId);
    return;
  }
  SLOT_DRAFTS.set(SLOT.scenarioId, { rows: copySlotRows(SLOT.rows), base: SLOT.base });
}
function findSlotRow(key) {
  for (const list of SLOT_LISTS) {
    const index = SLOT.rows[list].findIndex(row => row.key === key);
    if (index >= 0) return { list, index, row: SLOT.rows[list][index] };
  }
  return null;
}
/* A row's name for its buttons: its label, or its list's word and number. */
function slotRowName(list, row, index) {
  return row.label.trim() || `${window.TimetableSlotConfig.rowWords.column[list]} ${index + 1}`;
}
const slotMarkText = mark => mark.texts.join(IS_AR ? '؛ ' : '; ');

/* One column as a row, and under it the row its error is said in (its
   fields' aria-describedby; empty and hidden while there is none). Up on the
   first row, Down on the last and Remove on a list's only row are
   aria-disabled, so the keyboard stays on them; Remove says why. */
function slotRowHtml(list, row, index, count) {
  const SC = window.TimetableSlotConfig;
  const W = SC.rowWords;
  const key = esc(row.key);
  const head = `twSlotRow-${key}`;
  const error = `twSlotErr-${key}`;
  const mark = SLOT.marks.get(row.key);
  const field = (name, attributes) => `<td${name === 'label' ? ' class="ux-rows-grow"' : ''}><input type="text" value="${esc(row[name])}" data-field="${name}" data-focus-key="slot:${key}:${name}"`
    + ` aria-labelledby="${head} ${SLOT_TABLES[list]}-${name}" aria-describedby="${error}"${mark?.fields.has(name) ? ' aria-invalid="true"' : ''} ${attributes}></td>`;
  const time = 'class="ux-rows-time" inputmode="numeric" dir="ltr" autocomplete="off" spellcheck="false"';
  const name = slotRowName(list, row, index);
  const button = (kind, off, extra = '') => {
    const words = esc(W[kind](name));
    return `<button type="button" class="btn btn-sm btn-neutral btn-icon" data-row-action="${kind}" data-focus-key="slot:${key}:${kind}"`
      + ` aria-label="${words}" title="${words}"${off ? ` aria-disabled="true"${extra}` : ''}>${SLOT_ICONS[kind]}</button>`;
  };
  return `<tr data-row-key="${key}"><th scope="row" id="${head}"><span class="visually-hidden">${esc(W.column[list])} </span>${index + 1}</th>`
    + field('label', 'dir="auto" autocomplete="off"') + field('start', time) + field('end', time)
    + `<td class="ux-rows-length" data-length>${esc(SC.lengthText(row.start, row.end))}</td>`
    + `<td class="ux-rows-flags">${row.flags.map(flag => `<span class="pill-status pill-n">${esc(W.flag[flag] || flag)}</span>`).join(' ')}</td>`
    + `<td class="ux-rows-actions">${button('up', index === 0)}${button('down', index === count - 1)}`
    + `${button('remove', count === 1, ' aria-describedby="twSlotOneRow"')}</td></tr>`
    + `<tr data-error-for="${key}"${mark ? '' : ' hidden'}><td colspan="7"><p class="ux-field-error" id="${error}">${mark ? esc(slotMarkText(mark)) : ''}</p></td></tr>`;
}
/* A list's table: its headers (each field's name, with its row header) and
   its rows. */
function drawSlotTable(list) {
  const table = $(SLOT_TABLES[list]);
  if (!table) return;
  const W = window.TimetableSlotConfig.rowWords;
  const rows = SLOT.rows[list];
  const heads = ['label', 'start', 'end', 'length', 'rule']
    .map(name => `<th scope="col" id="${SLOT_TABLES[list]}-${name}">${esc(W.headers[name])}</th>`).join('');
  table.innerHTML = `<thead><tr><td></td>${heads}<td></td></tr></thead>`
    + `<tbody>${rows.map((row, index) => slotRowHtml(list, row, index, rows.length)).join('')}</tbody>`;
}
function drawSlotDialog() {
  SLOT_LISTS.forEach(drawSlotTable);
  $('twSlotOneRow').hidden = !SLOT_LISTS.some(list => SLOT.rows[list].length <= 1);
}
/* The server's marks on the rows drawn now, in place. */
function applySlotMarks() {
  $('twSlotDialog').querySelectorAll('tr[data-row-key]').forEach(tr => {
    const mark = SLOT.marks.get(tr.dataset.rowKey);
    tr.querySelectorAll('input[data-field]').forEach(input => setAttr(input, 'aria-invalid', mark?.fields.has(input.dataset.field) ? 'true' : ''));
    const line = tr.nextElementSibling;
    if (!line?.matches('[data-error-for]')) return;
    setText(line.querySelector('.ux-field-error'), mark ? slotMarkText(mark) : '');
    line.hidden = !mark;
  });
}
/* A VALIDATION_SLOTS answer's columns, on the rows sent at those indexes
   (`sent`: each list's row keys in the order sent). A column of the list as a
   whole (index -1) is the alert's alone. */
function markSlotErrors(errors, sent) {
  const SC = window.TimetableSlotConfig;
  SLOT.marks = new Map();
  (errors || []).forEach(error => {
    const key = SLOT_LISTS.includes(error?.list) && Number(error.index) >= 0 ? sent[error.list][error.index] : undefined;
    if (!key) return;
    const mark = SLOT.marks.get(key) || { fields: new Set(), texts: [] };
    if (SLOT_FIELDS.includes(error.field)) mark.fields.add(error.field);
    mark.texts.push(SC.fieldErrorText(error));
    SLOT.marks.set(key, mark);
  });
}

/* The step shown, in place: the rows (inert while the save is out, the
   status line saying so), or the review, with Back while it waits, and Save
   reading "Save anyway" (the review stays in view while that save is out). */
function showSlotStep() {
  const review = SLOT.step === 'review';
  const save = $('twSlotSave');
  setText(save, review ? save.dataset.reviewLabel : save.dataset.saveLabel);
  const editor = $('twSlotEditor');
  if (editor.hasAttribute('inert') !== SLOT.pending) editor.toggleAttribute('inert', SLOT.pending);
  editor.hidden = review;
  $('twSlotReview').hidden = !review;
  $('twSlotBack').hidden = !review || SLOT.pending;
  setText($('twSlotStatus'), SLOT.pending ? SLOT_WORDS.progress : '');
}
/* Save and its note, in place (it runs with every control sync). Save is off
   while the page cannot write — the note gives the first hold, in the order
   of the page's holds — and while the dialog's own save is out. A hold's
   words in the alert go when the hold does. */
function syncSlotDialog() {
  if (!slotDialogOpen()) return;
  if (SLOT.held && writeHold() !== SLOT.held) {
    SLOT.held = '';
    dialogSay($('twSlotDialog'), '');
  }
  const save = $('twSlotSave');
  save.toggleAttribute('data-tw-hold', SLOT.pending);
  save.disabled = SLOT.pending || !workspaceCanEdit();
  const hold = writeHold();
  setText($('twSlotNote'), SLOT.pending ? '' : hold ? REFUSAL[hold] : '');
  showSlotStep();
}

/* From the ⋯ menu. Any open dialog first; no scenario, or a published one,
   is a toast (no dialog is open to say it in). The rows are the scenario's
   draft when it has one (said, with a way back to the saved columns, and
   that the saved columns changed when they are no longer the ones it started
   from — saved elsewhere, e.g. in split view), else its saved columns. A
   draft that would send what is saved now is none. The keyboard starts on
   the first label and goes back to the menu's button. */
function openSlotDialog() {
  if (anyDialogOpen()) return false;
  if (!TW.scenarioId || !TW.scenario) {
    notify.warning(SLOT_WORDS.noScenario);
    return false;
  }
  if (TW.scenario.status === 'published') {
    notify.warning(REFUSAL.published);
    return false;
  }
  if (viewOnlyScenario()) {
    notify.warning(REFUSAL.viewOnly);
    return false;
  }
  const dialog = $('twSlotDialog');
  const SC = window.TimetableSlotConfig;
  if (!dialog || !window.UXControls?.dialog || !SC) return false;
  let draft = SLOT_DRAFTS.get(TW.scenarioId);
  if (draft && slotRowsSendSaved(draft.rows)) {
    SLOT_DRAFTS.delete(TW.scenarioId);
    draft = undefined;
  }
  const base = slotSignature();
  Object.assign(SLOT, {
    token: SLOT.token + 1, scenarioId: TW.scenarioId, rows: draft ? copySlotRows(draft.rows) : savedSlotRows(),
    base: draft ? draft.base : base, marks: new Map(), pending: false, step: 'rows', review: null, held: '',
  });
  // What it is about, for the words another dialog's write says in it.
  dialog.dataset.twAbout = `slots:${TW.scenarioId}`;
  const alert = $('twSlotAlert');
  alert.textContent = '';
  alert.hidden = true;
  $('twSlotScenario').textContent = TW.scenario.name || '';
  $('twSlotDraft').hidden = !draft;
  $('twSlotDraftChanged').hidden = !draft || draft.base === base;
  const flags = [SC.flaggedColumnsText(scenarioLectureSlots()), SC.flaggedColumnsText(scenarioLabSlots())].filter(Boolean).join(' ');
  $('twSlotFlags').textContent = flags;
  $('twSlotFlags').hidden = !flags;
  $('twSlotReviewBody').innerHTML = '';
  drawSlotDialog();
  showSlotStep();
  const first = () => dialog.querySelector('#twSlotEditor input[data-field="label"]');
  if (!window.UXControls.dialog.open(dialog, { initialFocus: first, returnFocus: () => $('twMoreMenu') })) return false;
  syncSlotDialog();
  return true;
}

function focusSlotControl(key) {
  [...$('twSlotDialog').querySelectorAll('[data-focus-key]')].find(element => element.dataset.focusKey === key)?.focus();
}
/* Typing: the row's value, its length, its buttons' names (by its label)
   and the draft, in place; the rows are never drawn again under the caret. */
function editSlotField(input) {
  const tr = input.closest('tr[data-row-key]');
  const found = tr ? findSlotRow(tr.dataset.rowKey) : null;
  if (!found || !SLOT_FIELDS.includes(input.dataset.field)) return;
  found.row[input.dataset.field] = input.value;
  const SC = window.TimetableSlotConfig;
  setText(tr.querySelector('[data-length]'), SC.lengthText(found.row.start, found.row.end));
  if (input.dataset.field === 'label') {
    const name = slotRowName(found.list, found.row, found.index);
    tr.querySelectorAll('[data-row-action]').forEach(button => {
      const words = SC.rowWords[button.dataset.rowAction](name);
      setAttr(button, 'aria-label', words);
      setAttr(button, 'title', words);
    });
  }
  rememberSlotDraft();
}
/* Add: a row at the list's end, the keyboard on its label. */
function addSlotRow(list) {
  if (SLOT.pending || SLOT.step !== 'rows' || !SLOT.rows[list]) return;
  const [row] = window.TimetableSlotConfig.editorRows([{}]);
  SLOT.rows[list].push(row);
  drawSlotDialog();
  focusSlotControl(`slot:${row.key}:label`);
  rememberSlotDraft();
}
/* Up and Down swap the row with its neighbour, the keyboard staying on the
   same button; Remove takes the row away (never a list's only one), the
   keyboard on the next row's label, or on Add when it was the last. */
function slotRowAction(kind, key) {
  const found = findSlotRow(key);
  if (!found || SLOT.pending || SLOT.step !== 'rows') return;
  const { list, index } = found;
  const rows = SLOT.rows[list];
  if (kind === 'remove') {
    if (rows.length < 2) return;
    rows.splice(index, 1);
    SLOT.marks.delete(key);
    drawSlotDialog();
    const next = rows[index];
    focusSlotControl(next ? `slot:${next.key}:label` : `slot-add:${list}`);
  } else {
    const to = index + (kind === 'up' ? -1 : 1);
    if (to < 0 || to >= rows.length) return;
    [rows[index], rows[to]] = [rows[to], rows[index]];
    drawSlotDialog();
    focusSlotControl(`slot:${key}:${kind}`);
  }
  rememberSlotDraft();
}
/* The draft set aside: the saved columns, the keyboard on the first label. */
function startFromSavedSlots() {
  if (SLOT.pending || SLOT.step !== 'rows' || TW.scenarioId !== SLOT.scenarioId) return;
  SLOT_DRAFTS.delete(SLOT.scenarioId);
  Object.assign(SLOT, { rows: savedSlotRows(), base: slotSignature(), marks: new Map() });
  $('twSlotDraft').hidden = true;
  dialogSay($('twSlotDialog'), '');
  drawSlotDialog();
  $('twSlotDialog').querySelector('#twSlotEditor input[data-field="label"]')?.focus();
}

/* The server's list of what the change leaves outside the columns, and the
   rules it takes away, as a step of this dialog (never a dialog over it).
   Resolves true on Save anyway; false on Back, or when the dialog closes. */
function reviewSlotChange(details) {
  return new Promise(resolve => {
    Object.assign(SLOT, { review: { resolve }, step: 'review', pending: false });
    $('twSlotReviewBody').innerHTML = window.TimetableSlotConfig.confirmationHtml(details, { parked: true });
    syncSlotDialog();
    $('twSlotReviewTitle').focus();
  });
}
function answerSlotReview(go) {
  const review = SLOT.review;
  if (!review) return;
  SLOT.review = null;
  review.resolve(go);
}
/* A save goes out: the keyboard waits on the body (the rows go inert and
   Save turns off under it). */
function beginSlotWrite() {
  SLOT.pending = true;
  $('twSlotBody').focus({ preventScroll: true });
  syncSlotDialog();
}

/* Save (and Save anyway). What is sent is the rows in their order now, each
   list's row keys kept so a refused column is marked on the row sent at its
   index. A refusal is said in the dialog: the fields the server names are
   marked and the first takes the keyboard; a page hold's words go when it
   does; any other failure is "The columns were not saved." with Save back
   under the keyboard. The rows stay as they are, and so does the draft. On
   success the draft goes, the dialog closes (the keyboard back on the ⋯
   menu), the board is read again (E17) and what was saved is said. Escape
   while the save is out closes the dialog: the save still ends, and says how
   where the user is (D17a); a confirmation it then needs is not given. */
async function saveSlotDialog() {
  const dialog = $('twSlotDialog');
  if (!slotDialogOpen() || SLOT.pending) return;
  if (SLOT.review) {
    beginSlotWrite();
    answerSlotReview(true);
    return;
  }
  // A list with no row would be saved as the server's defaults: nothing is
  // sent (the server's columns always have rows, so only an empty list from
  // elsewhere could get here).
  if (SLOT_LISTS.some(list => !SLOT.rows[list].length)) {
    dialogSay(dialog, $('twSlotOneRow').textContent.trim(), 'warning');
    return;
  }
  const SC = window.TimetableSlotConfig;
  const session = SLOT.token;
  const scenarioId = SLOT.scenarioId;
  const sent = Object.fromEntries(SLOT_LISTS.map(list => [list, SLOT.rows[list].map(row => row.key)]));
  const body = Object.fromEntries(SLOT_LISTS.map(list => [list, SC.rowsToPayload(SLOT.rows[list])]));
  SLOT.marks = new Map();
  applySlotMarks();
  SLOT.held = '';
  dialogSay(dialog, '');
  beginSlotWrite();
  const left = () => session !== SLOT.token || !slotDialogOpen();
  let failure = null;
  let reported = '';
  let escaped = false;
  const data = await SC.save({
    send: async extra => {
      const result = await dialogWrite(dialog, `/ops/tw/scenarios/${scenarioId}/slots/update/`, { ...body, ...extra });
      if (result.data) return { data: result.data, error: null };
      if (result.code === 'VALIDATION_SLOTS' || result.code === 'SLOT_EDIT_NEEDS_CONFIRMATION') {
        return { data: null, error: result.error || { code: result.code } };
      }
      failure = result;
      return { data: null, error: null };
    },
    invalid: errors => { if (!left()) markSlotErrors(errors, sent); },
    confirm: details => {
      if (!left()) return reviewSlotChange(details);
      escaped = true;
      return false;
    },
    report: text => { reported = text; },
  });
  if (session === SLOT.token) Object.assign(SLOT, { pending: false, step: 'rows' });
  if (data) {
    await slotsSaved(data, { dialog, session, scenarioId });
    return;
  }
  const words = failure ? SLOT_REFUSALS[failure.code] || SLOT_WORDS.notSaved : reported || (escaped ? SLOT_WORDS.notSaved : '');
  if (left()) {
    // Left while out: said where the user is — this dialog open again,
    // another one, or a toast, adding where the edits are when they are
    // kept and no slot dialog shows them.
    const kept = !slotDialogOpen() && SLOT_DRAFTS.has(scenarioId);
    if (words) dialogSay(dialog, kept ? `${/[.!?]$/.test(words) ? words : `${words}.`} ${SLOT_WORDS.kept}` : words, 'warning');
    return;
  }
  if (failure && ['published', 'job', 'busy'].includes(failure.code)) SLOT.held = failure.code;
  syncSlotDialog();
  applySlotMarks();
  if (words) dialogSay(dialog, words, 'warning');
  // The keyboard: on the first field the server refused, else back on Save
  // (it waited on the body, or on Back, gone now), unless the user moved to
  // a way out meanwhile.
  const marked = dialog.querySelector('#twSlotEditor [aria-invalid="true"]');
  const save = $('twSlotSave');
  if (marked) marked.focus();
  else if (!save.disabled && !document.activeElement?.matches?.('#twSlotDialog [data-dialog-close]')) save.focus();
}
/* Saved: the draft goes, the dialog closes, the board is read again with the
   scenario's new columns, and what was saved is said where the user is —
   with how many meetings now sit under their tables, outside the columns. */
async function slotsSaved(data, { dialog, session, scenarioId }) {
  SLOT_DRAFTS.delete(scenarioId);
  if (session === SLOT.token && slotDialogOpen()) window.UXControls.dialog.close(dialog, 'close');
  if (TW.scenarioId === scenarioId) {
    TW.scenario = { ...TW.scenario, ...(data.scenario || {}) };
    if (TW.boardId) await selectBoard(TW.boardId);
    else renderGrid();
  }
  const saved = data.scenario || {};
  const lectures = (saved.effective_slot_config || saved.slot_config || []).length;
  const labs = (saved.effective_lab_slot_config || saved.lab_slot_config || []).length;
  const parked = Number(data.hidden_count) || 0;
  dialogSay(dialog, parked > 0 ? SLOT_WORDS.parked(lectures, labs, parked) : SLOT_WORDS.saved(lectures, labs), parked > 0 ? 'warning' : 'success');
}

(function wireSlotDialog() {
  const dialog = $('twSlotDialog');
  if (!dialog) return;
  const save = $('twSlotSave');
  save.dataset.saveLabel = save.textContent.trim();
  // A <form method="dialog"> closes itself on submit: the page saves, and
  // closes it once the columns are saved.
  $('twSlotForm').addEventListener('submit', event => {
    event.preventDefault();
    saveSlotDialog();
  });
  dialog.addEventListener('input', event => {
    if (event.target.matches?.('input[data-field]')) editSlotField(event.target);
  });
  dialog.addEventListener('click', event => {
    const button = event.target.closest?.('button');
    if (!button) return;
    // An aria-disabled button stays a button: slotRowAction itself never
    // moves a row past its list's ends nor removes a list's only row.
    if (button.matches('[data-row-action]')) slotRowAction(button.dataset.rowAction, button.closest('tr[data-row-key]')?.dataset.rowKey);
    else if (button.matches('[data-slot-add]')) addSlotRow(button.dataset.slotAdd);
    else if (button.id === 'twSlotFromSaved') startFromSavedSlots();
    else if (button.id === 'twSlotBack') answerSlotReview(false);
  });
  // Closed while the review waits (Cancel, Escape): nothing is saved.
  dialog.addEventListener('ux-dialog-close', () => answerSlotReview(false));
})();

/* ── Elective Mapping Dialog ── */
$('twMapElectives').addEventListener('click', async () => {
  // The open scenario's term when there is one: the scope fields can have been
  // moved on to prepare another term.
  const open = (typeof TW !== 'undefined' && TW && TW.scenario) || {};
  const year = String(open.academic_year || $('twYear').value).trim();
  const term = String(open.term || $('twTerm').value).trim();
  if (!year || !term) {
    notify.error(IS_AR ? 'أدخل السنة والفصل أولا' : 'Enter the year and term first');
    return;
  }
  const programme = await electiveMappingProgramme();
  if (!programme) return;

  // Load catalogue + current mappings + actual placeholders in parallel
  let catalogue = [], currentMappings = [], placeholderCodes = [];
  try {
    const [catData, mapData, phData] = await Promise.all([
      twFetch(`/ops/electives/catalogue/?programme=${encodeURIComponent(programme)}`),
      twFetch(`/ops/electives/mapping/?academic_year=${encodeURIComponent(year)}&term=${encodeURIComponent(term)}&programme=${encodeURIComponent(programme)}`),
      twFetch(`/ops/electives/placeholders/?programme=${encodeURIComponent(programme)}`),
    ]);
    if (!catData || !mapData || !phData) {
      throw new Error(IS_AR ? 'تعذّر تحميل الربط. أعد المحاولة.' : 'Mappings could not be loaded. Try again.');
    }
    catalogue = (catData && catData.items) || [];
    currentMappings = (mapData && mapData.items) || [];
    placeholderCodes = (phData && phData.items) || [];
  } catch (e) {
    notify.error(e.message);
    return;
  }

  const represented = new Set();
  const complete = currentMappings.every(mapping => {
    const pair = JSON.stringify([mapping.placeholder_code, mapping.course_code]);
    const visible = placeholderCodes.some(slot => slot.course_code === mapping.placeholder_code)
      && catalogue.some(course => course.course_code === mapping.course_code && course.id === mapping.elective_id);
    if (!visible || represented.has(pair)) return false;
    represented.add(pair);
    return true;
  });
  if (!complete) {
    notify.error(IS_AR
      ? 'بعض الروابط المحفوظة لا يمكن عرضها. أصلح ملكية المقررات أو متطلبات الخطة أو الروابط المكررة قبل تعديل هذا النطاق.'
      : 'Some saved mappings cannot be displayed. Repair catalogue ownership, plan placeholders, or duplicate mappings before editing this scope.');
    return;
  }

  if (!catalogue.length) {
    notify.error(IS_AR ? 'لا يوجد مقررات اختيارية — استيردها من إدارة قواعد البيانات أولا' : 'No elective catalogue found — import from DB Admin first');
    return;
  }

  if (!placeholderCodes.length) {
    notify.error(IS_AR ? 'لا يوجد مقررات اختيارية في الخطة' : 'No elective placeholders found in programme plan');
    return;
  }

  const relevantPlaceholders = placeholderCodes.map(p => p.course_code);

  // Build current mapping lookup: placeholder → [course_codes]
  const mapLookup = {};
  currentMappings.forEach(m => {
    if (!mapLookup[m.placeholder_code]) mapLookup[m.placeholder_code] = [];
    mapLookup[m.placeholder_code].push(m.course_code);
  });

  // Build placeholder info lookup
  const phInfo = {};
  placeholderCodes.forEach(p => { phInfo[p.course_code] = p; });

  // Build dialog body. Catalogue and plan text are data, so every piece is
  // safeHtml (it escapes each value); the pieces join with no added space.
  const rows = relevantPlaceholders.map(ph => {
    const info = phInfo[ph] || {};
    const selected = mapLookup[ph] || [];
    return [
      safeHtml`<div class="u-border" style="margin-bottom:12px; padding:8px; border-radius:var(--radius-sm)">`,
      safeHtml`<div class="fw-bold" style="color:var(--royal); margin-bottom:4px">${ph} <span class="fs-sm text-t4" style="font-weight:400">Term ${info.programme_term || '?'} · ${info.type || 'Elective'} · ${info.credit_hours || 3}cr</span></div>`,
      catalogue.map(c => [
        safeHtml`<label class="d-flex align-items-center fs-md u-cursor-pointer" style="gap:6px; padding:2px 0">`,
        safeHtml`<input type="checkbox" class="elec-chk" data-ph="${ph}" data-code="${c.course_code}" ${selected.includes(c.course_code) ? 'checked' : ''}>`,
        safeHtml`<span class="font-mono fw-semibold">${c.course_code}</span>`,
        safeHtml`<span class="text-t3">${c.course_name}</span>`,
        safeHtml`<span class="text-t4 fs-xs" style="margin-inline-start:auto">${c.prerequisites_csv || 'no prereq'}</span>`,
        safeHtml`</label>`,
      ]),
      safeHtml`</div>`,
    ];
  });
  const body = safeHtml`<div class="fs-md text-t3 mb-2">${IS_AR ? 'اختر المقررات لكل فتحة اختيارية' : 'Select courses for each elective slot'}</div><div style="max-height:400px;overflow-y:auto">${rows}</div>`;

  const result = await dlg.confirm({
    title: IS_AR ? `ربط الاختيارية — ${programme} ${year}/${term}` : `Map Electives — ${programme} ${year}/${term}`,
    body,
    confirmText: IS_AR ? 'حفظ' : 'Save Mapping',
    kind: 'info',
  });

  if (!result) return;

  // Collect checked items
  const mappings = [];
  document.querySelectorAll('.elec-chk:checked').forEach(chk => {
    mappings.push({
      placeholder_code: chk.dataset.ph,
      course_code: chk.dataset.code,
    });
  });

  const data = await twFetch('/ops/electives/mapping/set/', {
    method: 'POST',
    headers: {'Content-Type': 'application/json'},
    body: JSON.stringify({academic_year: year, term: parseInt(term), programme, mappings}),
  });
  if (data && data.ok) {
    notify.success(IS_AR ? `تم حفظ ${data.total} ربط` : `${data.total} mappings saved`);
  }
});

/* A mapping belongs to one programme in one term: the open scenario's
   programme when it has one; otherwise the user names it. */
async function electiveMappingProgramme() {
  const scenarioProgrammes = ((TW && TW.scenario && TW.scenario.programs) || [])
    .map(code => String(code).trim().toUpperCase()).filter(Boolean);
  if (scenarioProgrammes.length === 1) return scenarioProgrammes[0];
  const known = scenarioProgrammes.length ? scenarioProgrammes
    : [...document.querySelectorAll('input[name="twGenProgramme"]')].map(box => box.value.trim().toUpperCase()).filter(Boolean);
  const typed = await dlg.confirm({
    title: IS_AR ? 'ربط المقررات الاختيارية' : 'Elective mapping',
    inputLabel: IS_AR ? 'لأي برنامج؟' : 'For which programme?',
    inputPlaceholder: known.join(', '),
    confirmText: IS_AR ? 'متابعة' : 'Continue',
  });
  if (!typed || typed === true) return '';
  return String(typed).trim().toUpperCase().split(',')[0].trim();
}

/* ── V2 Optimiser ── */
async function runOptimiseV2(mode = 'current') {
  if (!TW.scenarioId) { notify.error(IS_AR ? 'اختر سيناريو' : 'No scenario selected'); return; }
  if (!workspaceCanEdit()) { notify.warning(IS_AR ? 'السيناريو غير متاح للتعديل حاليا.' : 'This scenario cannot be edited right now.'); return; }
  const token = beginWorkspaceOperation('optimise');
  if (!token) return;

  // Both modes now poll for minutes, during which the registrar can switch
  // scenario. Capture the target up front and refuse to apply results to a
  // different one — the results dialog and refresh below both read TW.scenarioId,
  // so without this they would describe scenario A while showing scenario B.
  const scenarioAtStart = TW.scenarioId;
  const btn = $('twOptimise');
  const menuBtn = $('twOptimiseMenu');
  const label = $('twOptimiseLabel') || btn;
  btn.disabled = true;
  menuBtn.disabled = true;
  const origLabel = label.textContent;
  const modeLabel = mode === 'full' ? (IS_AR ? 'إعادة بناء…' : 'Rebuilding…') : (IS_AR ? 'جارٍ التحسين…' : 'Optimising…');
  btn.classList.add('is-working');
  label.textContent = modeLabel;

  // Build request payload based on mode
  const payload = { mode };
  if (mode === 'full') {
    payload.strategies = ['compact', 'morning', 'balanced', 'load_balanced', 'optimal', 'hybrid', 'adaptive'];
  }
  payload.run_local_search = true;
  payload.max_iterations = 50;
  payload.run_chain_search = true;
  payload.run_cpsat_polish = true;
  payload.cpsat_time_limit = 60;

  try {
    const data = await runOptimiseRequest(mode, payload, label, modeLabel, token);

    if (TW.scenarioId !== scenarioAtStart) {
      notify.warning(IS_AR
        ? 'تغيّر السيناريو أثناء التحسين؛ لم يتم عرض النتائج.'
        : 'Scenario changed while optimising — results not applied to the current view.');
      return;
    }

    if (!data || !data.ok) {
      if (data?.error?.code === 'STATUS_UNCONFIRMED') {
        notify.warning(IS_AR ? 'حالة التحسين غير مؤكدة؛ تستمر متابعة المخطط.' : 'Optimisation status unconfirmed; the planner card continues monitoring.');
        return;
      }
      // Surface the real error code + message from the backend envelope
      // instead of the generic "failed" so the registrar can tell which
      // failure class they hit. twFetch() already toasts on HTTP non-2xx
      // and returns null in that case, so we only raise an extra toast
      // when data is present (2xx with {ok:false}). Persist the last 20
      // errors in localStorage under 'tw.optimiseErrors' so the context
      // outlives the toast and can be copied into a bug report.
      const err = (data && data.error) || {};
      const code = err.code || (data ? 'UNKNOWN' : 'HTTP_ERROR');
      const msg = err.message || (IS_AR ? 'فشل التحسين' : 'Optimisation failed');
      const details = err.details || null;
      if (data) {
        const label = IS_AR ? 'فشل التحسين' : 'Optimisation failed';
        notify.error(`${label}: ${code} — ${msg}`);
      }
      console.error('[runOptimiseV2]', { code, message: msg, details, scenarioId: TW.scenarioId, mode });
      try {
        const key = 'tw.optimiseErrors';
        const history = JSON.parse(localStorage.getItem(key) || '[]');
        history.unshift({
          at: new Date().toISOString(),
          scenarioId: TW.scenarioId,
          mode,
          code,
          message: msg,
          details,
        });
        localStorage.setItem(key, JSON.stringify(history.slice(0, 20)));
      } catch (_) { /* localStorage full / blocked — ignore */ }
      return;
    }

    const o = data.optimisation;
    const score = o.final_score;
    const assigned = o.total_students - o.unresolved_students;

    // Layout-aware score decode — mirrors timetable_student_assignment.decode_score.
    // Legacy 6/7-tuple keeps today's meaning; the tiered 9-tuple ranks by course
    // tier. `unresolved`/`clashes`/`gap` are the cross-layout fields the summary
    // rows and before/after deltas read, so both layouts render correct numbers.
    // For the tiered layout, position 4 is the BLENDED student-cost
    // (real_gap + budget*soft); recover the pure gap using the server-sent budget.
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

    // Build results dialog
    let body = `<div style="font-size:.82rem;line-height:1.6">`;
    body += renderRunSeed(o) + renderInstructorOutcome(o) + renderSecondaryRecoveryOutcome(o);
    if (o.safety_blocked) {
      body += `<div style="padding:10px;margin-bottom:10px;color:var(--danger)">${IS_AR ? 'لم تُطبق النتيجة: أعيد الجدول لحماية التسجيل والقيود وأيام المدرسين.' : 'Result not applied: the board was restored to protect enrolment, hard constraints and instructor days.'}</div>`;
    }

    // Summary cards
    body += `<div style="display:grid;grid-template-columns:1fr 1fr 1fr;gap:8px;margin-bottom:12px">`;
    body += `<div class="text-center" style="padding:10px; border-radius:var(--radius-sm); background:rgba(10,142,110,.08)">`;
    body += `<div class="text-t4 text-caps" style="font-size:.68rem">${IS_AR ? 'تم تعيينهم' : 'Assigned'}</div>`;
    body += `<div class="fw-bold text-teal" style="font-size:1.3rem">${assigned}<span class="fs-12 text-t3" style="font-weight:400">/${o.total_students}</span></div></div>`;
    body += `<div class="text-center" style="padding:10px; border-radius:var(--radius-sm); background:rgba(217,119,6,.08)">`;
    body += `<div class="text-t4 text-caps" style="font-size:.68rem">${IS_AR ? 'غير محلول' : 'Unresolved'}</div>`;
    body += `<div class="fw-bold" style="font-size:1.3rem; color:var(--amber)">${o.unresolved_students}</div></div>`;
    body += `<div class="text-center" style="padding:10px; border-radius:var(--radius-sm); background:rgba(99,102,241,.08)">`;
    body += `<div class="text-t4 text-caps" style="font-size:.68rem">${IS_AR ? 'الوقت' : 'Time'}</div>`;
    body += `<div class="fw-bold" style="font-size:1.3rem; color:var(--royal)">${o.elapsed_seconds || '?'}s</div></div>`;
    body += `</div>`;

    // Candidate comparison table
    if (o.all_scores && o.all_scores.length > 1) {
      body += `<div style="margin-bottom:10px"><span class="fs-sm fw-bold text-caps" style="color:var(--royal)">${IS_AR ? 'مقارنة المرشحين' : 'Candidate Comparison'} (${o.candidates_evaluated} strategies)</span>`;
      body += `<table class="w-100 fs-sm" style="border-collapse:collapse; margin-top:4px">`;
      body += `<tr class="text-t4" style="border-bottom:1px solid var(--line)"><th style="text-align:start;padding:3px 4px">Strategy</th><th class="text-end" style="padding:3px 4px">Tier-A</th><th class="text-end" style="padding:3px 4px">Unresolved</th><th class="text-end" style="padding:3px 4px">Clashes</th><th class="text-end" style="padding:3px 4px">Gaps</th><th class="text-end" style="padding:3px 4px">Quality</th></tr>`;
      o.all_scores.forEach(s => {
        const d = decodeScore(s.score);
        const isBest = s.id === o.best_candidate_id;
        const style = isBest ? 'background:rgba(10,142,110,.06);font-weight:600' : '';
        body += `<tr style="border-bottom:1px solid var(--line);${style}">`;
        body += `<td style="padding:3px 4px">${s.id.replace(/_\d+$/, '')}${isBest ? ' ★' : ''}</td>`;
        body += `<td class="font-mono" style="text-align:end; padding:3px 4px">${d.highrisk}</td>`;
        body += `<td class="font-mono" style="text-align:end; padding:3px 4px">${d.unresolved}</td>`;
        body += `<td class="font-mono" style="text-align:end; padding:3px 4px; color:${d.clashes>0?'var(--danger)':'var(--teal)'}">${d.clashes}</td>`;
        body += `<td class="font-mono" style="text-align:end; padding:3px 4px">${esc(d.gap.toLocaleString('en-US'))}</td>`;
        body += `<td class="font-mono" style="text-align:end; padding:3px 4px">${esc(Number(s.quality_penalty || 0).toLocaleString('en-US'))}</td>`;
        body += `</tr>`;
      });
      body += `</table></div>`;
    }

    // Final score breakdown
    const scoreLabel = o.mode === 'current'
      ? (IS_AR ? 'النتيجة بعد التحسين' : 'Score After Optimisation')
      : `${IS_AR ? 'النتيجة النهائية' : 'Final Score'} (${o.best_candidate_id.replace(/_\d+$/, '')}${o.local_search_applied ? ' + local search' : ''})`;
    body += `<div style="margin-bottom:10px"><span class="fs-sm fw-bold text-caps text-teal">${scoreLabel}</span>`;
    body += `<table class="w-100 fs-md" style="border-collapse:collapse; margin-top:4px">`;
    if (score && score.length === 9) {
      // Tiered objective breakdown (course-tier-aware).
      const trow = (label, val, danger) => {
        const clr = danger && val > 0 ? 'color:var(--danger)' : (danger ? 'color:var(--teal)' : '');
        body += `<tr style="border-bottom:1px solid var(--line)"><td class="text-t3" style="padding:3px 0">${label}</td><td class="fw-semibold font-mono" style="text-align:end; ${clr}">${esc(val.toLocaleString('en-US'))}</td></tr>`;
      };
      trow(IS_AR ? 'طلاب الخطر (Tier-1/2)' : 'High-risk unresolved (T1/T2)', score[0], true);
      trow(IS_AR ? 'تعارضات زمنية' : 'Time clashes', score[1], true);
      trow(IS_AR ? 'مقررات أساسية غير معينة (Tier-1)' : 'Tier-1 unassigned (core)', score[2], true);
      trow(IS_AR ? 'Tier-2 فوق الحد المسموح' : 'Tier-2 over tolerance', score[3], true);
      trow(IS_AR ? 'تكلفة الطالب (فراغ + عام)' : 'Student cost (gap + gen-ed)', score[4], false);
      trow(IS_AR ? 'غير محلول (اختياري/ضمن الحد)' : 'Soft unresolved (T3 / within-tol)', score[5], false);
      trow(IS_AR ? 'احتياط مستخدم' : 'Reserve used', score[6], false);
      trow(IS_AR ? 'تشتّت أقسام المقرر' : 'Same-course spread', score[7], false);
    } else {
      const labels = [
        IS_AR ? 'طلاب الخطر A' : 'Tier-A unresolved',
        IS_AR ? 'طلاب غير محلولين' : 'Unresolved students',
        IS_AR ? 'مقررات غير معينة' : 'Unassigned courses',
        IS_AR ? 'تعارضات زمنية' : 'Time clashes',
        IS_AR ? 'دقائق فراغ' : 'Gap minutes',
        IS_AR ? 'احتياط مستخدم' : 'Reserve used',
      ];
      for (let i = 0; i < 6; i++) {
        const val = i === 4 ? score[i].toLocaleString('en-US') : score[i];
        const clr = (i === 3 && score[i] > 0) ? 'color:var(--danger)' : (i === 3 ? 'color:var(--teal)' : '');
        body += `<tr style="border-bottom:1px solid var(--line)"><td class="text-t3" style="padding:3px 0">${labels[i]}</td><td class="fw-semibold font-mono" style="text-align:end; ${clr}">${val}</td></tr>`;
      }
    }
    body += `</table></div>`;

    // Before → After summary (current mode only)
    const quality = o.quality_score || {};
    if (quality.penalty != null) {
      const rows = Object.entries(quality.components || {})
        .filter(([, value]) => Number(value || 0) > 0)
        .sort((a, b) => Number(b[1] || 0) - Number(a[1] || 0))
        .map(([name, value]) => `<span style="padding:2px 8px;border-radius:999px;background:rgba(80,104,240,.08);color:var(--royal);font-size:11px">${name.replace(/_/g, ' ')}: ${esc(Number(value || 0).toLocaleString('en-US'))}</span>`)
        .join('');
      body += `<div style="margin-bottom:10px"><span class="fs-sm fw-bold text-caps" style="color:var(--royal)">${IS_AR ? 'جودة الجدول' : 'Timetable quality'}</span>`;
      body += `<div style="display:flex;gap:4px;flex-wrap:wrap;margin-top:4px"><span style="padding:2px 8px;border-radius:999px;background:rgba(10,142,110,.08);color:var(--teal);font-size:11px">Penalty: ${esc(Number(quality.penalty || 0).toLocaleString('en-US'))}</span>${rows}</div></div>`;
    }

    if (o.mode === 'current' && o.baseline_score) {
      const bs = decodeScore(o.baseline_score);
      const fs = decodeScore(o.final_score);
      const gotBetter = !o.safety_blocked && (instructorScheduleImproved(o) || secondaryRecoveryImproved(o) || fs.unresolved < bs.unresolved || fs.clashes < bs.clashes || fs.gap < bs.gap);
      if (gotBetter) {
        body += `<div class="fs-md mb-2" style="padding:8px 10px; border-radius:var(--radius-sm); background:rgba(10,142,110,.1); border:1px solid rgba(10,142,110,.2)">`;
        body += `<div class="fw-bold text-teal" style="margin-bottom:4px">&#x2714; ${IS_AR ? 'تم التحسين' : 'Board Improved'}</div>`;
        body += `<div>Unresolved: <b>${bs.unresolved}</b> &rarr; <b class="text-teal">${fs.unresolved}</b></div>`;
        if (bs.clashes !== fs.clashes) body += `<div>Clashes: <b>${bs.clashes}</b> &rarr; <b class="text-teal">${fs.clashes}</b></div>`;
        body += `<div>Gap minutes: <b>${esc(bs.gap.toLocaleString('en-US'))}</b> &rarr; <b>${esc(fs.gap.toLocaleString('en-US'))}</b></div>`;
        body += `</div>`;
      } else {
        body += `<div class="fs-md mb-2" style="padding:8px 10px; border-radius:var(--radius-sm); background:rgba(99,102,241,.06)">`;
        body += `<span class="fw-semibold" style="color:var(--royal)">&#x2501; ${IS_AR ? 'لم يتم العثور على تحسين تلقائي' : 'No automatic improvement was found'}</span>`;
        body += `</div>`;
      }
    }

    // Local search improvement indicator
    if (o.local_search_applied && o.score_before_local_search) {
      const before = decodeScore(o.score_before_local_search);
      const after = decodeScore(o.final_score);
      const improved = before.unresolved !== after.unresolved || before.gap !== after.gap;
      if (improved) {
        body += `<div class="fs-12 mb-2" style="padding:6px 10px; border-radius:var(--radius-sm); background:rgba(10,142,110,.08)">`;
        body += `<span class="text-teal fw-semibold">${IS_AR ? 'مؤشرات الطلاب أثناء التحسين' : 'Student metrics during optimisation'}:</span> `;
        body += `unresolved ${before.unresolved} → ${after.unresolved}, gaps ${before.gap.toLocaleString('en-US')} → ${after.gap.toLocaleString('en-US')}`;
        body += `</div>`;
      } else {
        body += `<div class="fs-12 mb-2" style="padding:6px 10px; border-radius:var(--radius-sm); background:rgba(99,102,241,.06)">`;
        body += `<span class="text-royal">&#x2501; ${IS_AR ? 'مؤشرات الطلاب لم تتغير أثناء التحسين' : 'Student metrics unchanged during optimisation'}</span>`;
        body += `</div>`;
      }
    }

    // Courses that left students without a section (shared with split view).
    body += window.TimetableHotspots?.html(o, IS_AR) || '';

    // Reserve-heavy sections
    body += reservePressureHtml(o);

    body += `</div>`;

    const dlgTitle = mode === 'full'
      ? (IS_AR ? 'نتائج إعادة البناء' : 'Full Rebuild Results')
      : (IS_AR ? 'نتائج التحسين' : 'Optimise Current Results');

    await dlg.confirm({
      title: dlgTitle,
      body,
      confirmText: IS_AR ? 'إغلاق' : 'Close',
      kind: 'info',
    });

    // The grid refresh now happens in `finally` so it also covers the failure
    // and rollback paths, which mutate placement ids just the same.
    const modeMsg = mode === 'full'
      ? `Rebuilt: ${o.best_candidate_id.replace(/_\d+$/, '')} won`
      : 'Optimised current board';
    if (o.safety_blocked) notify.warning(IS_AR ? 'لم تُطبق النتيجة' : 'Result not applied');
    else notify.success(IS_AR ? 'اكتمل التحسين' : `${modeMsg} (${o.elapsed_seconds}s)`);

  } catch (e) {
    notify.error(e.message || String(e));
  } finally {
    label.textContent = origLabel;
    btn.classList.remove('is-working');

    // Refresh after every outcome, not just success, unless the job may still be
    // running (the planner card watches it then). A run publishes its result in
    // one step at the end, and this page can miss that, for example when the
    // answer is lost. Leaving the stale grid up means the next drag targets a
    // placement id that no longer exists. The undo/redo stacks hold those same
    // dead ids, so they are cleared too: an undo across an optimise boundary was
    // never coherent.
    if (TW.scenarioId === scenarioAtStart && !ACTIVE_PLANNER_STATUSES.has(TW.plannerJob?.status)) {
      TW.undoStack = [];
      TW.redoStack = [];
      updateUndoRedoButtons();
      try {
        await onScenarioChange();
      } catch (_) { /* refresh is best-effort */ }
    }

    // Re-enable LAST. onScenarioChange is several seconds of board / conflict /
    // capacity / budget loads on a large scenario; re-enabling before it settles
    // hands the registrar a live button over a half-loaded grid, and one more
    // click dispatches a second ~7-minute run. Previously the refresh sat inside
    // `try` with the button still disabled, so moving it here reopened that
    // window — this closes it again.
    finishWorkspaceOperation(token);
  }
}

/* The Optimise result's reserve-pressure chips. A section label is data, so
   it goes through safeHtml; nothing when no section leans on reserve seats. */
function reservePressureHtml(o) {
  const heavy = o.reserve_heavy_sections;
  if (!heavy || !(heavy.length > 0)) return safeHtml``;
  return safeHtml`<div><span class="fs-sm fw-bold text-caps" style="color:var(--amber)">${IS_AR ? 'ضغط احتياطي' : 'Reserve Pressure'}</span><div class="d-flex flex-wrap" style="gap:4px; margin-top:4px">${heavy.slice(0, 8).map(s => safeHtml`<span class="fs-sm fw-semibold" style="padding:2px 8px; border-radius:999px; background:rgba(217,119,6,.1); color:var(--amber)">${s.section} ${Math.round(s.ratio*100)}%</span>`)}</div></div>`;
}
/* End V2 optimiser. */
