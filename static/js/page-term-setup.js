/* "Term setup" (core/term_setup_views.py): what a department decides before a term's timetable,
   step by step and for one side at a time.

   The page has no values of its own (ADR-038). Each step saves where the other screens save, and
   the numbers of all steps are one answer of the server, asked for again while somebody chooses.
   The electives are drawn by timetable-electives.js, as in the window of the timetable pages,
   and the teachers by term-setup-teachers.js.
   What is being set up, and the step, stand in the page's address. */
(function () {
  'use strict';
  const AR = document.documentElement.lang === 'ar';
  const ELECTIVES = window.TimetableElectives;
  const SAID = ELECTIVES.WORDS;
  const SIDES = ['M', 'F'];
  const LAST = 4;
  const MOST = 500;   // the highest limit a course can have
  const STATE = '/ops/term-setup/state/', LIMITS = '/ops/section-planning/limits/';
  const DEPARTMENTS = JSON.parse(q('tsDepartments').textContent);
  const TERMS = [...q('tsTerm').options].map(one => one.value);
  const root = q('tsRoot');
  const [SIGN, CHECK] = [uiIcon('info', 16), uiIcon('check', 12)];
  const isolate = text => `\u2066${text}\u2069`;
  const figure = n => n.toLocaleString('en-US');
  const count = (n, english, arabic) => (AR ? pluralAr(n, arabic) : `${n} ${english}${n === 1 ? '' : 's'}`);
  const sectionsOf = n => count(n, 'section', { one: 'شعبة واحدة', two: 'شعبتان', few: '{n} شعب', many: '{n} شعبة', other: '{n} شعبة' });

  const WORDS = AR ? {
    join: '، ', arrow: '←', fills: '→', term: (year, term) => `${year} الفصل ${term}`,
    students: n => `الطلاب: ${figure(n)}`, plan: 'برنامج',
    side: 'اختر شطر الطلاب (M) أو الطالبات (F).', department: 'اختر القسم.', programme: 'اختر برنامجاً واحداً على الأقل.',
    empty: n => `لم يُختر لها مقرر: ${n}`, without: n => `طلاب بلا مقرر: ${figure(n)}`, covered: 'اختيرت كلها', idle: 'غير مطلوبة',
    counting: 'جارٍ الحساب…', noElectives: 'لا مقررات اختيارية في خطط هذه البرامج.',
    facts: { students: 'الطلاب', courses: 'المقررات', sections: 'الشعب', without: 'طلاب بلا مقرر اختياري', unknown: 'طلاب بلا شطر مسجَّل', unnamed: 'شعب مقرراتكم بلا مدرس' },
    ours: 'مقررات هذا القسم', others: 'مقررات الأقسام الأخرى', group: (courses, sections) => `المقررات: ${courses}، الشعب: ${sections}`,
    hours: 'الساعات', max: 'الحد الأقصى للشعبة', each: 'في كل شعبة', was: n => `كان ${n}`, maxOf: (code, name) => `الحد الأقصى لشعبة ${code} ${name}`,
    fillsSlot: slots => `يملأ الخانة الاختيارية ${slots}`, unusable: 'لا يمكن استخدام المقررات المختارة', emptyMeans: 'معنى «لم يُختر مقرر»',
    off: n => `خارج الجدول: ${n}`,
    maxMeans: side => `${side === 'F' ? 'للطالبات' : 'للطلاب'} فقط. الرقم الرمادي هو القاعدة العامة: 25 أو 40 أو 50 مقعداً، أو حد المقرر الاختياري الذي يملؤه المقرر. اكتب فوقه لتضع حدّك، أو امسحه لتعود إليه.`,
    limits: (n, side) => `حدود لم تُحفظ بعد، ${side === 'F' ? 'للطالبات' : 'للطلاب'} فقط: ${n}`, limitsSaved: side => `حُفظت الحدود، ${side === 'F' ? 'للطالبات' : 'للطلاب'} فقط.`,
    wrong: code => `${code}: رقم صحيح من 1 إلى ${MOST}.`, limitsKept: 'لم تُحفظ الحدود.',
    limitsChanged: codes => `غيّر شخص آخر هذه الحدود أثناء تعديلك: ${codes}. راجعها ثم احفظ.`,
    unnamed: n => `شعب بلا مدرس: ${n}`, named: 'لكل شعبة مدرس', nobody: 'لا حاجة إلى مدرسين', more: (codes, n) => `${codes} و${n} أخرى`,
    names: (codes, side) => `لم يُحفظ بعد: مدرسو ${codes}، ${side === 'F' ? 'للطالبات' : 'للطلاب'} فقط`, namesSaved: side => `حُفظ المدرسون، ${side === 'F' ? 'للطالبات' : 'للطلاب'} فقط.`, namesKept: 'لم يُحفظ المدرسون.',
    namesChanged: codes => `غيّر شخص آخر هؤلاء المدرسين أثناء تعديلك: ${codes}. تعديلاتك الآن على القائمة الجديدة. راجعها ثم احفظ.`,
    noRecord: 'تعذّر تسجيل التغيير في سجل التدقيق. حاول مرة أخرى.',
    first: 'احفظ تعديلاتك أو تراجع عنها أولاً.', next: 'متابعة', saveNext: 'حفظ ومتابعة', save: 'حفظ', generate: 'توليد الجدول…',
    ready: 'توليد الجدول', open: 'فتح نافذة التوليد', stay: 'البقاء هنا',
    sum: { term: 'الفصل الدراسي', side: 'الشطر', programmes: 'البرامج' }, sides: { M: 'طلاب (M)', F: 'طالبات (F)' },
  } : {
    join: ', ', arrow: '→', fills: '←', term: (year, term) => `${year} Term ${term}`,
    students: n => `${figure(n)} student${n === 1 ? '' : 's'}`, plan: 'Programme',
    side: 'Choose Male (M) or Female (F).', department: 'Choose a department.', programme: 'Choose at least one programme.',
    empty: n => `No course chosen: ${n}`, without: n => `Students without a course: ${figure(n)}`, covered: 'All chosen', idle: 'None needed',
    counting: 'Calculating…', noElectives: 'The plans of these programmes have no electives.',
    facts: { students: 'Students', courses: 'Courses', sections: 'Sections', without: 'Students without an elective course', unknown: 'Students with no recorded section', unnamed: 'Sections of your courses without a teacher' },
    ours: 'Courses of this department', others: 'Courses of other departments', group: (courses, sections) => `${courses} course${courses === 1 ? '' : 's'}, ${sectionsOf(sections)}`,
    hours: 'Hours', max: 'Max per section', each: 'In each', was: n => `was ${n}`, maxOf: (code, name) => `Max per section of ${code} ${name}`,
    fillsSlot: slots => `Fills elective slot ${slots}`, unusable: 'The chosen courses cannot be used', emptyMeans: 'What “No course chosen” means',
    off: n => `Not on the timetable: ${n}`,
    maxMeans: side => `For ${side === 'F' ? 'women' : 'men'} only. A grey number is the general rule: 25, 40 or 50 seats, or the limit of the elective that the course fills. Type over it to set your own, or empty it to go back.`,
    limits: (n, side) => `Not saved yet: ${n} limit${n === 1 ? '' : 's'}, for ${side === 'F' ? 'women' : 'men'} only`, limitsSaved: side => `Limits saved, for ${side === 'F' ? 'women' : 'men'} only.`,
    wrong: code => `${code}: a whole number from 1 to ${MOST}.`, limitsKept: 'The limits were not saved.',
    limitsChanged: codes => `Somebody else has changed these limits meanwhile: ${codes}. Look at them, then save.`,
    unnamed: n => `Without a teacher: ${n}`, named: 'Every section has one', nobody: 'None needed', more: (codes, n) => `${codes} and ${n} more`,
    names: (codes, side) => `Not saved yet: teachers of ${codes}, for ${side === 'F' ? 'women' : 'men'} only`, namesSaved: side => `Teachers saved, for ${side === 'F' ? 'women' : 'men'} only.`, namesKept: 'The teachers were not saved.',
    namesChanged: codes => `Somebody else has changed these teachers meanwhile: ${codes}. Your changes are on the new list now. Look at it, then save.`,
    noRecord: 'The change could not be recorded in the audit log. Try again.',
    first: 'Save or undo your changes first.', next: 'Continue', saveNext: 'Save and continue', save: 'Save', generate: 'Generate timetable…',
    ready: 'Generate the timetable', open: 'Open the Generate window', stay: 'Stay here',
    sum: { term: 'Term', side: 'Section', programmes: 'Programmes' }, sides: { M: 'Male (M)', F: 'Female (F)' },
  };
  // Refused because another number is on file by now.
  const MOVED = ['preview_stale', 'limit_changed'];

  /* ── What is being set up ────────────────────────────────────── */

  let choice = null;       // {term: '1448/2', side, department, programmes}
  let step = 1;
  let answer = null;       // what the server said last about this choice
  let counted = '';        // what was not saved and is counted in its numbers, '' for nothing of now
  let countedIn = null;    // by programme and elective, the courses of those lists
  let failure = '';        // why there is no answer
  let lists = null;        // the electives of this choice, and what is being changed in them
  const boards = new Map();   // by programme, where they are drawn
  const typed = new Map();    // by course code, a limit that is typed and not saved
  const teachers = window.TermSetupTeachers.step({ read: request, write: request, changed: teachersChanged, go: goTo, noCourse });
  let busy = '';           // what the page is doing, in words: nothing can be pressed meanwhile
  let writing = false;     // a save is out
  let said = null;         // {words, bad}: what came of a press, until something else is done

  const departmentOf = code => DEPARTMENTS.find(one => one.code === code);
  /* Those of the department that this person may see, for that side. */
  const offered = ({ department, side }) => (departmentOf(department)?.programmes || []).filter(one => !side || side in one.students);
  const sidesOf = department => SIDES.filter(side => (departmentOf(department) ? [departmentOf(department)] : DEPARTMENTS)
    .some(one => one.programmes.some(each => side in each.students)));

  /* What was asked for, as far as it can be set up. What is left open has one answer, or none yet. */
  function settled({ term, side, department, programmes = [] }) {
    const its = { term: TERMS.includes(term) ? term : TERMS[0], department: departmentOf(department) ? department : '' };
    if (DEPARTMENTS.length === 1) its.department = DEPARTMENTS[0].code;
    const sides = sidesOf(its.department);
    its.side = sides.includes(side) ? side : sides.length === 1 ? sides[0] : '';
    const codes = offered(its).map(one => one.code);
    const named = codes.filter(code => programmes.includes(code));
    its.programmes = named.length ? named : codes;
    return its;
  }
  /* What the first step still needs: the words, and the field they are about. */
  function missing() {
    if (!choice.side) return [WORDS.side, q('tsSide').querySelector('input')];
    if (!choice.department) return [WORDS.department, q('tsDepartment')];
    return choice.programmes.length ? null : [WORDS.programme, q('tsProgrammes').querySelector('input')];
  }
  /* Nothing of the choice before it stays on the page. */
  function choose(its) {
    choice = its;
    lists = ELECTIVES.lists({ read: request, write: request }, ...choice.term.split('/'));
    teachers.begin(choice.side, (departmentOf(choice.department)?.programmes || []).map(one => one.code));
    answer = null;
    failure = '';
    said = null;
    typed.clear();
    boards.clear();
    q('tsPlans').replaceChildren();
    wanted += 1;
  }

  function address() {
    const [year, term] = choice.term.split('/');
    const its = { year, term, section: choice.side, department: choice.department, programs: choice.programmes.join(), step };
    return `${location.pathname}?${Object.entries(its).filter(([, value]) => value).map(([name, value]) => `${name}=${encodeURIComponent(value).replaceAll('%2C', ',')}`).join('&')}`;
  }
  function fromAddress() {
    const its = new URLSearchParams(location.search), at = Number(its.get('step'));
    return {
      its: settled({
        term: `${its.get('year')}/${its.get('term')}`, side: its.get('section'), department: its.get('department'), programmes: its.get('programs')?.split(','),
      }),
      at: q('tsSteps').querySelector(`[data-step="${at}"]`) ? at : 1,
    };
  }

  /* ── The server ──────────────────────────────────────────────── */

  /* A GET, or a POST when there is a body: {data}, or why it was refused. */
  async function request(url, body) {
    let response = null, data = null, slip = null;
    try {
      response = await fetch(url, body ? _injectCsrf({ method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) }) : {});
      data = await response.json();
    } catch (error) { slip = error; }
    if (response?.ok && data) return { data };
    const failed = window.TimetableRequestFailure.read(response?.ok ? null : response, data, slip);
    // Some addresses say why in one sentence, others with a code beside it.
    const { message, code, details } = typeof data?.error === 'string' ? { message: data.error, code: data.code } : data?.error || {};
    const own = window.TimetableSaid.refusalSaid(message);
    return {
      code: code || 'FAILED', details, status: response?.status || 0, wait: Number(response?.headers.get('Retry-After')) || 0,
      message: !failed.ended && own && (!AR || /[\u0600-\u06FF]/.test(own)) ? own : failed.text,
    };
  }

  /* What is being chosen and not saved yet, as the numbers are asked for with it. */
  const unsavedNow = () => ({ lists: Object.fromEntries(lists.changed().map(({ programme }) => [programme, lists.mappings(programme, choice.side)])), teachers: teachers.unsaved() });
  /* What stands on the page is not what was counted. */
  const stale = () => Boolean(answer) && JSON.stringify(unsavedNow()) !== counted;
  const coursesIn = (programme, slot) => lists.view(programme, choice.side).electives.find(one => one.code === slot)?.courses.map(one => one.code).join();

  /* The numbers are asked for one at a time. What was chosen meanwhile is asked for next. */
  let wanted = 0, asking = null, timer = 0;
  function ask() {
    wanted += 1;
    failure = '';
    asking ||= untilCounted().finally(() => { asking = null; });
    return asking;
  }
  function askSoon() {
    clearTimeout(timer);
    timer = setTimeout(ask, 400);
  }
  async function untilCounted() {
    for (;;) {
      clearTimeout(timer);
      if (missing() || writing) return;
      const mine = wanted, sent = unsavedNow();
      const [year, semester] = choice.term.split('/');
      const result = await request(STATE, { year, semester, section: choice.side, program: choice.programmes.join(), ...sent });
      if (mine !== wanted) continue;
      if (result.status === 429) {
        await new Promise(done => setTimeout(done, 1000 * (result.wait || 10)));
        continue;
      }
      if (result.data) {
        // Of what was changed meanwhile its numbers say nothing.
        if (JSON.stringify(unsavedNow()) === JSON.stringify(sent) && take(result.data, sent)) return;
        continue;
      }
      // The plan or its courses are others by now: what still fits is asked for.
      if (result.code === 'INVALID_MAPPING' && await readAgain(Object.keys(sent.lists)) && JSON.stringify(unsavedNow()) !== JSON.stringify(sent)) continue;
      if (mine !== wanted) continue;
      failure = result.message;
      draw();
      return;
    }
  }
  /* Numbers that were asked for before a save, or during it, can be from before it. */
  async function alone(write) {
    writing = true;
    wanted += 1;
    try { return await write(); } finally { writing = false; }
  }
  async function readAgain(programmes) {
    for (const programme of programmes) if ((await lists.read(programme)).code) return false;
    boards.forEach((board, programme) => board.show(lists, programme, choice.side));
    return true;
  }
  /* Whether its numbers are for the lists on the page. They are not when one that is being
     changed here has been saved meanwhile. By somebody else: the changes stand on the new one from
     now on. Or by a save from here whose answer got lost: then nothing is left to save. */
  function take(data, sent) {
    const before = JSON.stringify(answer?.programmes.map(one => one.lists)), rows = JSON.stringify([answer?.sections, answer?.may]);
    const changing = lists.changed();
    const others = data.programmes.filter(one => lists.take({ ...one.lists, programmes: data.may.electives }).includes(choice.side)).map(one => one.code);
    const mine = changing.filter(one => others.includes(one.programme)), left = mine.filter(lists.left);
    const renamed = teachers.take(data.sections, data.teachers, data.may).map(one => one.course_code);
    answer = data;
    counted = JSON.stringify(sent);
    const current = !stale();
    countedIn = current ? new Map(data.programmes.flatMap(one => one.lists.slots.map(slot => [`${one.code} ${slot.code}`, coursesIn(one.code, slot.code)]))) : null;
    if (left.length) said = { words: SAID.changed(ELECTIVES.named(left)), bad: true };
    else if (mine.length) said = { words: SAID.saved(ELECTIVES.named(mine)) };
    if (renamed.length) said = teachers.changed().some(code => renamed.includes(code)) ? { words: WORDS.namesChanged(few(renamed)), bad: true } : { words: WORDS.namesSaved(choice.side) };
    // What is on file by now is no change any more.
    typed.forEach((text, code) => { if (onFile(code, limitIn(text))) typed.delete(code); });
    drawPlans(JSON.stringify(data.programmes.map(one => one.lists)) !== before);
    if (JSON.stringify([data.sections, data.may]) !== rows) drawSections(); else drawSizes();
    teachers.draw();
    draw();
    return current;
  }

  /* ── The electives ───────────────────────────────────────────── */

  /* Who needs an elective, or undefined when nobody does. Nobody knows who is left without a
     course while the courses are others than the ones that were counted. */
  function needs(programme, slot) {
    const its = answer.programmes.find(one => one.code === programme).needs[slot];
    return its && { ...its, without: countedIn?.get(`${programme} ${slot}`) === coursesIn(programme, slot) ? its.without : null };
  }
  const emptySlots = () => answer.programmes.flatMap(one => Object.keys(one.needs).filter(slot => !coursesIn(one.code, slot)));

  function drawPlans(again) {
    if (!boards.size) {
      const plans = answer.programmes.filter(one => one.lists.slots.length);
      const idle = one => !Object.keys(one.needs).length;
      plans.sort((one, two) => idle(one) - idle(two));
      // Where no list can be changed it is said once, and otherwise at the name of its programme.
      const may = one => lists.may(one.code, choice.side), some = plans.some(may);
      const only = safeHtml`<p class="ts-only">${SAID.viewOnly}</p>`;
      q('tsPlans').innerHTML = String(safeHtml`${!plans.length ? safeHtml`<p class="ts-none">${WORDS.noElectives}</p>` : !some && only}
        ${plans.map(one => safeHtml`<section class="ts-plan" aria-labelledby="tsPlan-${one.code}"><div class="ts-plan-head"><h3 class="${choice.programmes.length === 1 ? 'visually-hidden' : ''}" id="tsPlan-${one.code}">${WORDS.plan} <bdi>${one.code}</bdi></h3>
          ${some && !may(one) && only}<span class="ts-can">${SAID.can}<button type="button" class="ux-info" aria-label="${SAID.canMeans}" aria-describedby="tsCanMeans">${SIGN}</button></span></div><div data-board="${one.code}"></div></section>`)}`);
      q('tsPlans').querySelectorAll('[data-board]').forEach(box => {
        const programme = box.dataset.board;
        boards.set(programme, ELECTIVES.board(box, words => electiveChanged(programme, words), { needs, level: 4 }));
      });
    } else if (!again) {
      boards.forEach(board => board.update());
      return;
    }
    boards.forEach((board, programme) => board.show(lists, programme, choice.side));
  }
  function electiveChanged(programme, words) {
    q('tsNews').textContent = words;
    said = null;
    // A later version of a plan offers what this one does.
    answer.programmes.filter(one => one.lists.base === programme).forEach(one => boards.get(one.code)?.show(lists, one.code, choice.side));
    draw();
    askSoon();
  }

  /* ── The sections and their limits ───────────────────────────── */

  const rowsOf = () => answer.sections.filter(row => !row.off_timetable), offTimetable = () => answer.sections.filter(row => row.off_timetable);
  // A limit belongs to a code, and two courses can have one code: their limits are the same.
  const rowOf = code => answer.sections.find(one => one.course_code === code);
  /* The limit the programmes have set for a course themselves, or null: the lowest holds. */
  const ownLimit = row => (Object.keys(row.programme_limits).length ? row.max_per_section : null);
  /* Whether each programme that teaches a course has this limit already, or, for null, none has one. */
  const onFile = (code, limit) => !rowOf(code)?.limit_programmes.some(one => (rowOf(code).programme_limits[one] ?? null) !== limit);
  /* What stands in a field: a limit, null for none, or undefined for what is no limit. The digits
     of any keyboard are read. */
  function limitIn(text) {
    const digits = text.replace(/[٠-٩۰-۹]/g, one => one.charCodeAt(0) & 0xF).trim();
    if (!digits) return null;
    return /^\d+$/.test(digits) && Number(digits) >= 1 && Number(digits) <= MOST ? Number(digits) : undefined;
  }
  /* The sections of a course, with the limit that stands in its field. */
  function sizeOf(row) {
    const limit = typed.has(row.course_code) ? limitIn(typed.get(row.course_code)) : undefined;
    if (limit === undefined) return { max: row.max_per_section, sections: row.num_sections, each: row.avg_per_section };
    const max = limit ?? row.default_max;
    const sections = Math.max(1, Math.ceil(row.total_students / max));
    return { max, sections, each: Math.ceil(row.total_students / sections) };
  }
  /* Why an elective has no course to plan. */
  function noCourse(row) { return row.no_course === 'not_published' ? SAID.none : WORDS.unusable; }
  const total = (rows, sections) => rows.reduce((sum, row) => sum + sections(row), 0);
  const turned = (before, now) => (before === now ? now : `${before} ${WORDS.arrow} ${now}`);

  function rowHtml(row) {
    const name = courseDisplayName(row.title), slots = row.slots.join(WORDS.join);
    const limits = Object.entries(row.programme_limits);
    const alike = !limits.length || (limits.length === row.limit_programmes.length && new Set(limits.map(([, limit]) => limit)).size === 1);
    const field = answer.may.limits && row.limit_programmes.length > 0;
    return safeHtml`<tr role="row" data-key="${row.course_key}" data-code="${row.course_code}">
      <th scope="row" role="rowheader"><bdi class="el-code">${row.course_code}</bdi></th>
      <td role="cell" class="ts-c-name"><bdi>${name}</bdi>${slots && safeHtml` <span class="ts-slot" title="${WORDS.fillsSlot(slots)}">${WORDS.fills} <bdi>${slots}</bdi></span>`}
        ${row.no_course && safeHtml` <span class="ts-together"><span class="ts-pill">${noCourse(row)}</span>${row.no_course === 'not_published' && safeHtml` <button type="button" class="ux-info" aria-label="${WORDS.emptyMeans}" aria-describedby="tsEmptyMeans">${SIGN}</button>`}</span>`}</td>
      <td role="cell" class="num" data-label="${WORDS.hours}">${row.credit_hours}</td>
      <td role="cell" class="num" data-label="${WORDS.facts.students}">${figure(row.total_students)}</td>
      <td role="cell" class="num ts-c-max" data-label="${WORDS.max}"><span class="ts-max"><small data-part="was"></small>${field
        ? safeHtml`<input type="text" inputmode="numeric" class="form-control form-control-compact" autocomplete="off" value="${ownLimit(row)}" placeholder="${row.default_max}" aria-label="${WORDS.maxOf(row.course_code, name)}">`
        : safeHtml`<span data-rule="${ownLimit(row) === null ? 'true' : 'false'}">${row.max_per_section}</span>`}</span>${!alike && safeHtml`<small class="ts-apart">${limits.map(([programme, limit], index) => safeHtml`${index > 0 && WORDS.join}<bdi>${programme}</bdi> ${limit}`)}</small>`}</td>
      <td role="cell" class="num" data-label="${WORDS.facts.sections}" data-part="sections"></td>
      <td role="cell" class="num" data-label="${WORDS.each}" data-part="each"></td></tr>`;
  }

  function drawSections() {
    const held = fieldOf(document.activeElement);
    const caret = held && [held.code, held.key, document.activeElement.selectionStart];
    const rows = rowsOf(), off = offTimetable();
    const group = (body, title, some) => {
      q(body).innerHTML = String(safeHtml`${some.length > 0 && safeHtml`<tr role="row" class="table-group-row ts-group"><th colspan="7" scope="rowgroup" role="rowheader">${title} <small></small></th></tr>`}${some.map(rowHtml)}`);
    };
    group('tsOurs', WORDS.ours, rows.filter(row => row.ours));
    group('tsOthers', WORDS.others, rows.filter(row => !row.ours));
    q('tsLimits').hidden = !rows.length;
    q('tsNobody').hidden = rows.length > 0;
    q('tsLimitsOnly').hidden = answer.may.limits;
    q('tsMaxMeans').textContent = WORDS.maxMeans(choice.side);
    q('tsOff').querySelector('summary > span').textContent = WORDS.off(off.length);
    q('tsOff').querySelector('ul').innerHTML = String(safeHtml`${off.map(row => safeHtml`<li class="row-in"><span class="row-code"><bdi>${row.course_code}</bdi></span> <span class="row-name"><bdi>${courseDisplayName(row.title)}</bdi></span> <span class="row-end">${WORDS.students(row.total_students)}</span></li>`)}`);
    typed.forEach((text, code) => fieldsOf(code).forEach(field => { field.value = text; }));
    drawSizes();
    if (!caret) return;
    const again = fieldsOf(caret[0]).find(field => fieldOf(field).key === caret[1]);
    again?.focus();
    again?.setSelectionRange(caret[2], caret[2]);
  }
  const fieldOf = element => (element?.matches?.('.ts-max > input') ? element.closest('tr').dataset : null);
  const fieldsOf = code => [...q('tsLimits').querySelectorAll('.ts-max > input')].filter(field => fieldOf(field).code === code);

  /* What follows from the limits that stand in the fields. */
  function drawSizes() {
    const rows = rowsOf();
    [['tsOurs', rows.filter(row => row.ours)], ['tsOthers', rows.filter(row => !row.ours)]].forEach(([body, some]) => {
      const head = q(body).querySelector('.ts-group small');
      if (head) head.textContent = WORDS.group(some.length, total(some, row => sizeOf(row).sections));
    });
    q('tsLimits').querySelectorAll('[data-key]').forEach(tr => {
      const row = rows.find(one => one.course_key === tr.dataset.key && one.course_code === tr.dataset.code);
      const { max, sections, each } = sizeOf(row);
      const part = name => tr.querySelector(`[data-part="${name}"]`);
      const text = typed.get(row.course_code);
      tr.toggleAttribute('data-changed', typed.has(row.course_code));
      part('was').textContent = max === row.max_per_section ? '' : WORDS.was(row.max_per_section);
      part('sections').textContent = turned(row.num_sections, sections);
      part('each').textContent = each;
      tr.querySelector('.ts-max > input')?.setAttribute('aria-invalid', String(typed.has(row.course_code) && limitIn(text) === undefined));
    });
    const facts = [['students', figure(answer.students)], ['courses', rows.length], ['sections', turned(total(rows, row => row.num_sections), total(rows, row => sizeOf(row).sections))],
      answer.without_elective && ['without', figure(answer.without_elective), 'warning'], answer.no_section && ['unknown', figure(answer.no_section), 'warning']].filter(Boolean);
    q('tsFacts').innerHTML = String(safeHtml`${facts.map(([name, value, tone]) => safeHtml`<div data-tone="${tone || ''}"><dt>${WORDS.facts[name]}</dt><dd>${value}</dd></div>`)}`);
  }
  function limitTyped(field) {
    const { code } = fieldOf(field);
    if (onFile(code, limitIn(field.value))) typed.delete(code); else typed.set(code, field.value);
    fieldsOf(code).forEach(one => { if (one !== field) one.value = field.value; });
    said = null;
    drawSizes();
    draw();
  }

  /* ── The teachers ────────────────────────────────────────────── */

  /* Each course once, and not more than four of them. */
  function few(some) {
    const codes = [...new Set(some)], named = codes.slice(0, codes.length > 4 ? 3 : 4).map(isolate).join(WORDS.join);
    return codes.length > 4 ? WORDS.more(named, codes.length - 3) : named;
  }
  function teachersChanged(words) {
    q('tsNews').textContent = words;
    said = null;
    draw();
    askSoon();
  }

  /* ── The page around the steps ───────────────────────────────── */

  /* What stands under the name of each step, and whether something is missing there. */
  function stepLines() {
    const [year, term] = choice.term.split('/');
    const what = missing() ? { words: '' } : { words: `${WORDS.term(year, term)}${WORDS.join}${isolate(choice.programmes.join(' + '))}`, tone: 'ok' };
    if (!answer) return [what, { words: '' }, { words: '' }, { words: '' }];
    const empty = emptySlots().length, needed = answer.programmes.some(one => Object.keys(one.needs).length), waiting = { words: '…' };
    const electives = empty ? { words: WORDS.empty(empty), tone: 'warning' } : !needed ? { words: WORDS.idle, tone: 'ok' } : stale() ? waiting
      : answer.without_elective ? { words: WORDS.without(answer.without_elective) } : { words: WORDS.covered, tone: 'ok' };
    // With a limit that is not saved a course can have other sections than the ones shared out.
    const unnamed = teachers.missing(), resized = rowsOf().some(row => sizeOf(row).sections !== row.num_sections);
    const names = !answer.teachers || resized ? { words: '' } : stale() ? waiting : unnamed ? { words: WORDS.unnamed(unnamed), tone: 'warning' } : { words: teachers.courses() ? WORDS.named : WORDS.nobody, tone: 'ok' };
    return [what, electives, stale() ? waiting : { words: sectionsOf(total(rowsOf(), row => sizeOf(row).sections)), tone: 'ok' }, names];
  }
  function unsaved() {
    if (lists.changed().length) return SAID.unsaved(ELECTIVES.named(lists.changed()));
    if (teachers.changed().length) return WORDS.names(few(teachers.changed()), choice.side);
    return typed.size ? WORDS.limits(typed.size, choice.side) : '';
  }
  /* The numbers did not come, and nothing is left to save: they are asked for again first. */
  const lost = () => step > 1 && Boolean(failure) && !unsaved();

  function draw() {
    const waiting = step > 1 && !answer, left = unsaved(), last = step === LAST;
    root.toggleAttribute('data-wait', waiting);
    root.toggleAttribute('data-stale', stale());
    root.querySelectorAll('[data-panel]').forEach(panel => {
      panel.hidden = Number(panel.dataset.panel) !== step;
      panel.inert = Boolean(busy);
    });
    setText(q('tsWait'), waiting ? failure || WORDS.counting : '');
    q('tsOff').hidden = step < 3 || !answer || !offTimetable().length;
    if (last && answer?.may.teachers) teachers.read();

    stepLines().forEach(({ words, tone = '' }, index) => {
      const button = q('tsSteps').querySelector(`[data-step="${index + 1}"]`), now = index + 1 === step;
      if (now) button.setAttribute('aria-current', 'step'); else button.removeAttribute('aria-current');
      button.dataset.is = now ? 'now' : tone === 'ok' ? 'done' : '';
      button.querySelector('i').innerHTML = String(safeHtml`${button.dataset.is === 'done' ? CHECK : index + 1}`);
      button.querySelector('small').dataset.tone = tone;
      setText(button.querySelector('small'), words);
    });

    q('tsSideTop').hidden = step === 1;
    SIDES.forEach(side => [q('tsSide'), q('tsSideTop')].forEach(box => {
      const radio = box.querySelector(`input[value="${side}"]`);
      radio.checked = choice.side === side;
      radio.disabled = !sidesOf(choice.department).includes(side);
    }));

    const now = busy ? { words: busy } : answer && failure && !said?.bad ? { words: [said?.words, failure].filter(Boolean).join('. '), bad: true } : said || { words: left };
    setText(q('tsSays').querySelector('span:last-child'), now.words);
    q('tsSays').toggleAttribute('data-quiet', !now.words);
    q('tsSays').dataset.tone = now.bad ? 'warning' : now.words && now.words === left ? 'unsaved' : '';
    q('tsBack').hidden = step === 1;
    q('tsUndo').hidden = !left;
    q('tsNext').hidden = last && !left && !lost() && answer?.may.timetable === false;
    q('tsNext').textContent = lost() ? SAID.retry : left ? (last ? WORDS.save : WORDS.saveNext) : last ? WORDS.generate : WORDS.next;
    ['tsUndo', 'tsNext', 'tsBack'].forEach(id => q(id).setAttribute('aria-disabled', String(Boolean(busy))));
  }
  // What did not change is not said again.
  function setText(element, words) { if (element.textContent !== String(words)) element.textContent = words; }
  function say(words, field = null) {
    said = { words, bad: true };
    draw();
    field?.focus();
  }

  function drawChoice() {
    q('tsTerm').value = choice.term;
    if (q('tsDepartment')) q('tsDepartment').value = choice.department;
    const programmes = offered(choice);
    q('tsProgrammesField').hidden = !programmes.length;
    q('tsProgrammes').innerHTML = String(safeHtml`${programmes.map(one => safeHtml`<label class="tick ts-tick"><input type="checkbox" value="${one.code}"><bdi>${one.code}</bdi>${choice.side && safeHtml`<span class="n">${WORDS.students(one.students[choice.side])}</span>`}</label>`)}`);
    q('tsProgrammes').querySelectorAll('input').forEach(box => { box.checked = choice.programmes.includes(box.value); });
  }

  /* ── From step to step ───────────────────────────────────────── */

  function go(to, words = null) {
    step = to;
    said = words;
    history.pushState(null, '', address());
    arrive();
  }
  function arrive() {
    draw();
    const panel = root.querySelector(`[data-panel="${step}"]`);
    panel.querySelector('h2').focus({ preventScroll: true });
    // What scrolls is the step or its list, or on a small window the page.
    [root.closest('main'), panel, ...panel.querySelectorAll('.table-wrap, .work, .work > *')].forEach(one => { one.scrollTop = 0; });
  }
  /* Whether the step can be left. Nothing that was changed is lost without a word. */
  function free() {
    if (busy) return false;
    if (unsaved()) say(WORDS.first);
    return !unsaved();
  }
  function goTo(to) {
    if (to === step || !free()) return;
    const needed = to > 1 && missing();
    if (needed) say(...needed); else go(to);
  }
  function chosenAgain(its, { ticks = false } = {}) {
    choose(its);
    if (!ticks) drawChoice();
    history.replaceState(null, '', address());
    draw();
    if (!missing()) (step > 1 ? ask : askSoon)();
  }
  async function next() {
    if (busy) return;
    const needed = missing();
    if (needed) { say(...needed); return; }
    if (lost()) { ask(); draw(); return; }
    if (unsaved()) {
      if (await save() && step < LAST) go(step + 1, said);
      return;
    }
    if (step < LAST) go(step + 1); else generate();
  }

  /* ── Saving ──────────────────────────────────────────────────── */

  async function save() {
    const wrong = [...typed].find(([, text]) => limitIn(text) === undefined);
    if (wrong) {
      say(WORDS.wrong(isolate(wrong[0])), fieldsOf(wrong[0])[0]);
      return false;
    }
    return during(SAID.saving, lists.changed().length ? saveLists : teachers.changed().length ? saveTeachers : saveLimits);
  }
  async function during(words, what) {
    busy = words;
    draw();
    try { return await what(); } finally { busy = ''; draw(); }
  }
  async function saveLists() {
    const current = !stale();
    const answers = await alone(lists.save);
    // A list that is another one by now is read again.
    const again = new Set();
    for (const { programme } of answers.filter(one => one.code in ELECTIVES.OUTDATED)) if (await readAgain([programme])) again.add(programme);
    const refused = answers.filter(lists.left), saved = answers.filter(one => !refused.includes(one));
    // What was counted is what is saved now, or the numbers on the page are old by now.
    counted = current && !refused.length ? JSON.stringify(unsavedNow()) : '';
    ask();
    // What goes with a save is gone by now.
    drawPlans(true);
    const good = saved.length > 0 && `${SAID.saved(ELECTIVES.named(saved))}${refused.length ? '.' : ''}`;
    said = { words: [good, refused.length > 0 && ELECTIVES.why(refused, again)].filter(Boolean).join(' '), bad: refused.length > 0 };
    return !refused.length;
  }
  async function saveLimits() {
    const body = { programs: choice.programmes, changes: [...typed].map(([code, text]) => ({ course_code: code, side: choice.side, max_capacity: limitIn(text), all_programmes: false })) };
    const onPage = new Map(answer.sections.map(row => [row.course_code, row.programme_limits]));
    const planned = await request(LIMITS, { ...body, dry_run: true });
    if (!planned.data) return notSaved(WORDS.limitsKept, planned);
    const { changes, preview_token: token } = planned.data;
    // Nobody replaces a number that was not on the page.
    let others = [...new Set(changes.filter(one => one.old !== (onPage.get(one.course_code)?.[one.program] ?? null)).map(one => one.course_code))];
    let refused = null;
    if (!others.length && changes.length) {
      const saved = await alone(() => request(LIMITS, { ...body, dry_run: false, preview_token: token }));
      if (MOVED.includes(saved.code)) others = body.changes.map(one => one.course_code); else if (!saved.data) refused = saved;
    }
    if (!others.length && !refused) typed.clear();
    const before = answer;
    await ask();
    const old = answer === before;
    if (old) counted = '';
    // The answer of a save can get lost: whether it was saved is what the new numbers say.
    if (refused && (old || typed.size)) return notSaved(WORDS.limitsKept, refused);
    if (others.length) {
      if (old) return notSaved(WORDS.limitsKept, { message: failure });
      said = { words: WORDS.limitsChanged(others.map(isolate).join(WORDS.join)), bad: true };
      return false;
    }
    // After a save the numbers from before it are not shown.
    if (old) answer = null;
    said = { words: WORDS.limitsSaved(choice.side) };
    return true;
  }
  async function saveTeachers() {
    const current = !stale(), saved = await alone(teachers.save);
    // Without anything left to save it is saved, by whomever.
    const done = Boolean(saved.data) || !teachers.changed().length;
    // What was counted is what is saved now, or the numbers on the page are old by now.
    counted = current && saved.data ? JSON.stringify(unsavedNow()) : '';
    ask();
    teachers.draw();
    if (!done && saved.code !== 'STALE') return notSaved(WORDS.namesKept, saved);
    said = done ? { words: WORDS.namesSaved(choice.side) } : { words: WORDS.namesChanged(few(saved.details.lists.map(one => one.course_code))), bad: true };
    return done;
  }
  function notSaved(what, { code = '', message }) {
    said = { words: `${what} ${code.toLowerCase() === 'audit_unavailable' ? WORDS.noRecord : message}`, bad: true };
    return false;
  }
  function undo() {
    if (busy) return;
    typed.clear();
    lists.undo();
    teachers.undo();
    said = null;
    failure = '';
    drawPlans(true);
    drawSections();
    draw();
    if (stale()) askSoon();
    (q('tsNext').hidden ? q('tsBack') : q('tsNext')).focus();
  }

  /* ── The end: today's Generate window, filled in ─────────────── */

  async function generate() {
    // The summary has the numbers as they are now. Why there are none is said where they stand.
    if (asking || !answer || stale()) await during(WORDS.counting, () => asking || ask());
    if (!answer || stale()) return;
    const [year, term] = choice.term.split('/');
    const rows = [[WORDS.sum.term, WORDS.term(year, term)], [WORDS.sum.side, WORDS.sides[choice.side]], [WORDS.sum.programmes, choice.programmes.join(', ')],
      [WORDS.facts.sections, total(rowsOf(), row => row.num_sections)], answer.without_elective && [WORDS.facts.without, figure(answer.without_elective)], teachers.missing() && [WORDS.facts.unnamed, figure(teachers.missing())]].filter(Boolean);
    const open = await dlg.confirm({
      title: WORDS.ready, body: String(safeHtml`<dl class="facts at-end ts-sum">${rows.map(([name, value]) => safeHtml`<div><dt>${name}</dt><dd><bdi>${value}</bdi></dd></div>`)}</dl>`),
      confirmText: WORDS.open, cancelText: WORDS.stay, waitForClose: true,
    });
    if (open) window.location.assign(`/timetable-workspace/?${new URLSearchParams({ generate: 1, year, term, section: choice.side, programs: choice.programmes.join() })}`);
  }

  /* ── What a press does ───────────────────────────────────────── */

  q('tsSteps').addEventListener('click', event => {
    const button = event.target.closest('[data-step]');
    if (button) goTo(Number(button.dataset.step));
  });
  q('tsBack').addEventListener('click', () => goTo(step - 1));
  q('tsNext').addEventListener('click', next);
  q('tsUndo').addEventListener('click', undo);
  q('tsForm').addEventListener('change', event => {
    const { target } = event;
    if (target === q('tsTerm')) chosenAgain({ ...choice, term: target.value });
    else if (target === q('tsDepartment')) chosenAgain(settled({ ...choice, department: target.value, programmes: [] }));
    else if (target.type === 'checkbox') chosenAgain({ ...choice, programmes: [...q('tsProgrammes').querySelectorAll('input:checked')].map(one => one.value) }, { ticks: true });
    else chosenAgain(settled({ ...choice, side: target.value }));
  });
  q('tsSideTop').addEventListener('change', event => {
    if (free()) chosenAgain(settled({ ...choice, side: event.target.value })); else draw();
  });
  q('tsLimits').addEventListener('input', event => { if (fieldOf(event.target)) limitTyped(event.target); });
  // Down the limits and up again, as in a sheet.
  q('tsLimits').addEventListener('keydown', event => {
    const by = { ArrowDown: 1, Enter: 1, ArrowUp: -1 }[event.key];
    if (!by || !fieldOf(event.target) || event.isComposing) return;
    event.preventDefault();
    const fields = [...q('tsLimits').querySelectorAll('.ts-max > input')], to = fields[fields.indexOf(event.target) + by];
    to?.focus();
    to?.select();
  });
  q('tsPlans').addEventListener('keydown', event => {
    if (event.key === 'Escape' && !event.defaultPrevented && [...boards.values()].some(board => board.stepBack())) event.preventDefault();
  });
  q('tsPeople').addEventListener('keydown', event => {
    if (event.key === 'Escape' && !event.defaultPrevented && teachers.stepBack()) event.preventDefault();
  });
  window.addEventListener('popstate', () => {
    if (!free()) { history.pushState(null, '', address()); return; }
    const { its, at } = fromAddress();
    if (JSON.stringify(its) !== JSON.stringify(choice)) {
      choose(its);
      drawChoice();
      if (!missing()) ask();
    }
    step = missing() ? 1 : at;
    said = null;
    arrive();
  });
  window.addEventListener('beforeunload', event => { if (unsaved()) event.preventDefault(); });
  // Back from another page, a browser can show this one as it was left.
  window.addEventListener('pageshow', event => { if (event.persisted) ask(); });

  const { its, at } = fromAddress();
  choose(its);
  step = missing() ? 1 : at;
  history.replaceState(null, '', address());
  drawChoice();
  if (!missing()) ask();
  draw();
})();
