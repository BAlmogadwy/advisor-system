/* The elective courses of a term: the courses each elective of a plan offers, with a list
   for the men and one for the women (core/services/elective_lists.py). In three parts:

     lists(page, year, term)        what is on file, and what this person is changing in it
     board(box, changed, options)   draws the electives of one plan and side into `box`, where
                                    courses are added, taken away and copied from the other side
     start(page)                    the window "Elective courses" of the timetable workspace and
                                    its split view (core/partials/timetable_electives.html)
     chooser(box, words, pick)      a list to choose from, under a field that narrows it

   The page "Term setup" draws the same boards, with how many students need each elective and how
   many of them can take each course.

   AI2 is a later version of AI and offers what AI offers, and what its own list adds: the
   courses of AI stand on both and are changed on the list of AI.

   `page` is the page's side of the work:
     read(url)          a GET: {data}, or {code} when it failed
     write(url, body)   a POST that saves: {data}, or {code, message} when it was refused
     hold()             why nothing can be saved now, or ''
     say(words, bad)    what came of a save, once the window is gone */
(function () {
  'use strict';
  const AR = document.documentElement.lang === 'ar';
  const WORDS = AR ? {
    title: (year, term) => `المقررات الاختيارية · ${year}، الفصل ${term}`, join: '، ',
    level: n => `المستوى ${n}`,
    credits: n => pluralAr(n, { one: 'ساعة معتمدة واحدة', two: 'ساعتان معتمدتان', few: '{n} ساعات معتمدة', many: '{n} ساعة معتمدة', other: '{n} ساعة معتمدة' }),
    needs: 'يتطلب', from: 'من قائمة', also: 'مضاف إلى', none: 'لم يُختر مقرر',
    add: 'إضافة مقرر', close: 'إغلاق القائمة', copy: { M: 'نسخ من قائمة الطالبات', F: 'نسخ من قائمة الطلاب' }, remove: code => `إزالة ${code}`,
    find: 'الرمز أو الاسم', noMatch: 'لا يوجد مقرر مطابق.', noneFits: 'لا يوجد في دليل المقررات الاختيارية مقرر آخر يناسبه.',
    misfit: 'لم يعد يناسب هذا المقرر الاختياري. يُزال عند الحفظ.', misfitThere: 'لا يناسب هذا المقرر الاختياري، وهو من قائمة',
    gone: 'لم تعد هذه في الخطة، وتُزال عند الحفظ:',
    course: 'المقرر', name: 'الاسم', can: 'يمكنهم أخذه', canMeans: 'معنى «يمكنهم أخذه»', of: (n, all) => `${n} من ${all}`,
    need: n => (n ? `الطلاب الذين يحتاجونه: ${n}` : 'لا يحتاجه أي طالب'), covered: 'لكل طالب مقرر', without: n => `طلاب بلا مقرر: ${n}`,
    idle: n => `غير مطلوبة في هذا الفصل: ${n}`, idleAll: 'لا يحتاج أي طالب إلى مقرر اختياري في هذا الفصل.',
    reading: 'جارٍ قراءة المقررات الاختيارية…', failed: 'تعذّرت قراءة المقررات الاختيارية.', retry: 'أعد المحاولة', noPlans: 'لا يوجد برنامج في خطته مقررات اختيارية.',
    viewOnly: 'يمكنك عرض هذه القائمة، ولا تشمل أدوارك تعديلها.',
    added: (codes, slot) => `أُضيف إلى ${slot}: ${codes}`, removed: (code, slot) => `أُزيل من ${slot}: ${code}`,
    unsaved: names => `لم يُحفظ بعد: ${names}`, saving: 'جارٍ الحفظ…', saved: names => `حُفظت المقررات الاختيارية: ${names}`, notSaved: names => `لم يُحفظ: ${names}.`,
    changed: names => `غيّر شخص آخر هذه القائمة أثناء تعديلك: ${names}. تعديلاتك الآن على القائمة الجديدة. راجعها ثم احفظ.`,
    outdated: names => `تغيّرت الخطة أو المقررات أثناء تعديلك: ${names}. هذه هي القائمة الآن. راجعها ثم احفظ.`,
  } : {
    title: (year, term) => `Elective courses · ${year}, term ${term}`, join: ', ',
    level: n => `Level ${n}`, credits: n => `${n} credit hour${n === 1 ? '' : 's'}`,
    needs: 'Needs', from: 'From the list of', also: 'Already in', none: 'No course chosen',
    add: 'Add a course', close: 'Close the list', copy: { M: 'Copy from women', F: 'Copy from men' }, remove: code => `Remove ${code}`,
    find: 'Code or name', noMatch: 'No course matches.', noneFits: 'No other course of the electives catalogue fits.',
    misfit: 'Does not fit this elective any more. It goes when you save.', misfitThere: 'Does not fit this elective. It is on the list of',
    gone: 'Not in the plan any more. They go when you save:',
    course: 'Course', name: 'Name', can: 'Can take it', canMeans: 'What “Can take it” means', of: (n, all) => `${n} of ${all}`,
    need: n => (n ? `${n} student${n === 1 ? ' needs' : 's need'} it` : 'No student needs it'), covered: 'Every student has a course', without: n => `Students without a course: ${n}`,
    idle: n => `Not needed in this term: ${n}`, idleAll: 'No student needs an elective in this term.',
    reading: 'Reading the electives…', failed: 'The electives could not be read.', retry: 'Try again', noPlans: 'No programme has electives in its plan.',
    viewOnly: 'You can view this list. Your roles do not include changing it.',
    added: (codes, slot) => `Added to ${slot}: ${codes}`, removed: (code, slot) => `Removed from ${slot}: ${code}`,
    unsaved: names => `Not saved yet: ${names}`, saving: 'Saving…', saved: names => `Electives saved: ${names}`, notSaved: names => `Not saved: ${names}.`,
    changed: names => `Somebody else has changed this list meanwhile: ${names}. Your changes are on the new list now. Look at it, then save.`,
    outdated: names => `The plan or the courses have changed meanwhile: ${names}. This is the list now. Look at it, then save.`,
  };
  // Refused because the list or the plan is another one by now: it is read again.
  const OUTDATED = { LIST_CHANGED: WORDS.changed, INVALID_MAPPING: WORDS.outdated };
  const SIDES = ['M', 'F'];
  const otherSide = side => (side === 'M' ? 'F' : 'M');
  const isolate = text => `\u2066${text}\u2069`;
  const same = (one, two) => one.size === two.size && [...one].every(each => two.has(each));

  /* ── What is on file, and what is being changed ──────────────── */

  // One course in one elective. No code has a space in it.
  const pair = (slot, code) => `${slot} ${code}`;
  const pairs = rows => new Set(rows.map(([slot, code]) => pair(slot, code)));

  function lists(page, year, term) {
    const plans = new Map();    // by programme, as the server answered
    const drafts = new Map();   // by programme and side, the pairs of a list that is being changed
    let mayAll = {};            // by programme, the sides this person may save
    const key = (programme, side) => `${programme} ${side}`;
    const own = (programme, side) => drafts.get(key(programme, side)) || pairs(plans.get(programme).lists[side].own);
    // The courses it has from the plan it is a later version of, as this person is changing them.
    const base = (plan, side) => drafts.get(key(plan.base, side)) || pairs(plan.lists[side].base);
    const all = (plan, side) => new Set([...base(plan, side), ...own(plan.programme, side)]);
    const inSlot = (set, slot) => [...set].map(one => one.split(' ')).filter(([at]) => at === slot).map(([, code]) => code).sort();
    const fits = (plan, slot, code) => plan.slots.some(one => one.code === slot && one.fits.includes(code));

    /* A list that says what is on file again is not being changed any more. */
    function keep(plan, side, chosen) {
      if (same(chosen, pairs(plan.lists[side].own))) drafts.delete(key(plan.programme, side));
      else drafts.set(key(plan.programme, side), chosen);
    }

    /* What the server answered about a programme. When it answered before, what this person added
       and took away stands on the lists as they are now. Answers the sides whose list somebody
       else has saved meanwhile. */
    function take(plan) {
      const before = plans.get(plan.programme);
      mayAll = plan.programmes;
      plans.set(plan.programme, plan);
      plans.forEach(one => { if (one.base === plan.programme) SIDES.forEach(side => { one.lists[side].base = plan.lists[side].own; }); });
      if (!before) return [];
      // A course that is gone by now still has its name.
      plan.courses = { ...before.courses, ...plan.courses };
      SIDES.forEach(side => {
        const draft = drafts.get(key(plan.programme, side));
        if (!draft) return;
        const then = pairs(before.lists[side].own);
        const now = pairs(plan.lists[side].own);
        then.forEach(one => { if (!draft.has(one)) now.delete(one); });
        draft.forEach(one => { if (!then.has(one)) now.add(one); });
        keep(plan, side, now);
      });
      return SIDES.filter(side => before.lists[side].version !== plan.lists[side].version);
    }

    /* Read the lists of a programme (without one of that name: of the first), or read them
       again. Answers {programme}, or {code} when they could not be read. */
    async function read(programme) {
      const query = new URLSearchParams({ academic_year: year, term, programme });
      const result = await page.read(`/ops/electives/mapping/?${query}`);
      if (!result.data) return { code: result.code || 'NETWORK' };
      take(result.data);
      return { programme: result.data.programme };
    }

    /* One side's list, elective by elective: its courses, those that could be added, and
       those of the other side when it has none. */
    function view(programme, side) {
      const plan = plans.get(programme);
      const [inherited, chosen, theirs] = [base(plan, side), all(plan, side), all(plan, otherSide(side))];
      const course = code => ({ code, name: courseDisplayName(plan.courses[code]?.name), asks: plan.courses[code]?.asks || [] });
      return {
        electives: plan.slots.map(slot => {
          const codes = inSlot(chosen, slot.code);
          return {
            ...slot,
            courses: codes.map(code => ({ ...course(code), fits: slot.fits.includes(code), from: inherited.has(pair(slot.code, code)) ? plan.base : '' })),
            others: slot.fits.filter(code => !codes.includes(code)).map(code => ({
              ...course(code), also: plan.slots.map(one => one.code).filter(one => chosen.has(pair(one, code))),
            })),
            copy: codes.length ? [] : inSlot(theirs, slot.code).filter(code => slot.fits.includes(code)),
          };
        }),
        gone: [...own(programme, side)].sort().map(one => one.split(' ')).filter(([at]) => !plan.slots.some(slot => slot.code === at)),
      };
    }

    function set(programme, side, slot, codes, chosen) {
      const now = new Set(own(programme, side));
      codes.forEach(code => (chosen ? now.add(pair(slot, code)) : now.delete(pair(slot, code))));
      keep(plans.get(programme), side, now);
    }

    const changed = () => [...drafts.keys()].sort().map(one => one.split(' ')).map(([programme, side]) => ({ programme, side }));
    /* Whether something is still to be saved in a list. After a save that was refused nothing is
       when the list on file, read again, is the one that was chosen: the answer of a save can get
       lost. */
    const left = ({ programme, side }) => drafts.has(key(programme, side));

    /* A list as a save sends it. What fits no more goes with the save. */
    function mappings(programme, side) {
      const plan = plans.get(programme);
      return [...own(programme, side)].map(one => one.split(' ')).filter(([slot, code]) => fits(plan, slot, code))
        .map(([slot, code]) => ({ placeholder_code: slot, course_code: code }));
    }

    /* Save every list that was changed, one after the other. Answers for each
       {programme, side}, with {code, message} when it was refused. */
    async function save() {
      const answers = [];
      for (const { programme, side } of changed()) {
        const plan = plans.get(programme);
        const list = mappings(programme, side);
        const { data, code = 'NETWORK', message = '' } = await page.write('/ops/electives/mapping/set/',
          { academic_year: year, term, programme, section: side, seen: plan.lists[side].version, mappings: list });
        if (data) {
          const saved = list.map(one => [one.placeholder_code, one.course_code]);
          drafts.delete(key(programme, side));
          Object.assign(plan.lists[side], { version: data.version, own: saved });
          plans.forEach(one => { if (one.base === programme) one.lists[side].base = saved; });
        }
        answers.push(data ? { programme, side } : { programme, side, code, message });
      }
      return answers;
    }

    return {
      take, read, view, set, changed, left, mappings, save,
      undo: () => drafts.clear(),
      has: programme => plans.has(programme),
      programmes: () => Object.keys(mayAll),
      may: (programme, side) => Boolean(mayAll[programme]?.includes(side)),
    };
  }

  const named = some => some.map(one => isolate(`${one.programme} (${one.side})`)).join(WORDS.join);
  /* Why lists were not saved, each reason once with the lists it is about. `again` are the
     programmes whose lists on file are shown by now. */
  function why(refused, again) {
    const reasons = new Map();
    refused.forEach(one => {
      const shown = again.has(one.programme) && OUTDATED[one.code];
      const reason = shown || one.message;
      reasons.set(reason, { shown, some: [...(reasons.get(reason)?.some || []), one] });
    });
    return [...reasons].map(([reason, { shown, some }]) => (shown ? shown(named(some))
      : [WORDS.notSaved(named(some)), reason].filter(Boolean).join(' '))).join(' ');
  }

  /* ── The electives of one plan and side ──────────────────────── */

  const icon = path => safeHtml`<svg viewBox="0 0 24 24" width="15" height="15" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" aria-hidden="true"><path d="${path}"/></svg>`;
  const PLUS = icon('M12 5v14M5 12h14');
  const CROSS = icon('M18 6 6 18M6 6l12 12');
  // "80(HOURS)" asks for credit hours that were passed, anything else for a course.
  const asked = one => {
    const hours = /^(\d+)\(HOURS?\)$/i.exec(one);
    return hours ? WORDS.credits(Number(hours[1])) : one;
  };
  const codesHtml = codes => codes.map((code, index) => safeHtml`${index > 0 && WORDS.join}<bdi>${code}</bdi>`);

  const SIGN = safeHtml`<svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M12 21a9 9 0 1 0 0-18 9 9 0 0 0 0 18zM12 11v5M12 8h.01"/></svg>`;

  /* `changed(words)`: a course was added or taken away, and what to say about it.
     `needs(programme, slot)`: {students, can: {course: students}, without} for an elective that
     students need in this term; `without` is null while it is being counted. Where it is given
     every course has its number, and the electives nobody needs are put aside. `means` is the id
     of the words behind the sign at "Can take it", `level` the level of the electives' headings. */
  function board(box, changed, { needs = null, means = '', level = 3 } = {}) {
    let shown = null;   // {lists, programme, side} while something is drawn
    let open = '';      // the elective whose courses are offered
    let order = [];     // those courses: first the ones that most students can take
    box.classList.add('el-board');
    const slotOf = element => element.closest('[data-elective]')?.dataset.elective || '';
    const part = (slot, name) => [...box.querySelectorAll(`[data-part="${name}"]`)].find(one => slotOf(one) === slot);
    const idOf = elective => `elective-${shown.programme}-${elective.code}`;
    const view = () => shown.lists.view(shown.programme, shown.side);
    const mayChange = () => shown.lists.may(shown.programme, shown.side);
    const needOf = slot => needs?.(shown.programme, slot);

    function noteHtml(course) {
      const doubt = !course.fits && (course.from ? WORDS.misfitThere : WORDS.misfit);
      return safeHtml`<span class="ux-meta el-note">${course.asks.length > 0 && safeHtml`<span>${WORDS.needs} ${codesHtml(course.asks.map(asked))}</span>`}
        ${course.from && !doubt && safeHtml`<span>${WORDS.from} <bdi>${course.from}</bdi></span>`}
        ${course.also?.length > 0 && safeHtml`<span>${WORDS.also} ${codesHtml(course.also)}</span>`}
        ${doubt && safeHtml`<span class="el-doubt"><span class="ux-tone-icon" data-tone="warning" aria-hidden="true"></span> ${doubt}${course.from && safeHtml` <bdi>${course.from}</bdi>.`}</span>`}</span>`;
    }
    const courseHtml = course => safeHtml`<bdi class="el-code">${course.code}</bdi><bdi class="el-name">${course.name}</bdi>${noteHtml(course)}${needs && safeHtml`<span class="el-can" data-can="${course.code}"></span>`}`;
    // Above the numbers of a list, as the name of their column.
    const canHtml = () => safeHtml`<span class="el-label">${WORDS.can} <button type="button" class="ux-info" aria-label="${WORDS.canMeans}" aria-describedby="${means}">${SIGN}</button></span>`;
    function coursesHtml(elective) {
      const needed = Boolean(needOf(elective.code));
      // Where students need it, what is missing stands at the end of its line.
      if (!elective.courses.length) return needed ? '' : safeHtml`<p class="el-none">${WORDS.none}</p>`;
      return safeHtml`${needed && safeHtml`<div class="el-row el-labels"><span aria-hidden="true">${WORDS.course}</span><span aria-hidden="true">${WORDS.name}</span>${canHtml()}</div>`}<ul class="el-courses">${elective.courses.map(course => safeHtml`<li class="el-row">${courseHtml(course)}
        ${mayChange() && !course.from && safeHtml`<button type="button" class="btn btn-sm btn-neutral btn-icon" data-elective-drop="${course.code}" aria-label="${WORDS.remove(course.code)}">${CROSS}</button>`}</li>`)}</ul>`;
    }
    function actionsHtml(elective) {
      if (!mayChange()) return '';
      const isOpen = open === elective.code;
      return safeHtml`<button type="button" class="btn btn-sm btn-neutral" data-elective-open aria-expanded="${isOpen ? 'true' : 'false'}" aria-controls="${idOf(elective)}">${!isOpen && PLUS}${isOpen ? WORDS.close : WORDS.add}</button>
        ${elective.copy.length > 0 && safeHtml`<button type="button" class="btn btn-sm btn-neutral" data-elective-copy>${WORDS.copy[shown.side]}</button>`}`;
    }
    const offerHtml = elective => safeHtml`<div class="el-search"><div class="fb-search fb-sm el-find"><input type="search" aria-label="${WORDS.find}" placeholder="${WORDS.find}" autocomplete="off"></div>${needOf(elective.code) && canHtml()}</div>
      <ul class="el-options">${optionsHtml(elective)}</ul><p class="ux-choice-status" role="status"></p>`;
    const optionsHtml = elective => [...elective.others].sort((one, two) => order.indexOf(one.code) - order.indexOf(two.code)).map(course => safeHtml`<li data-filter="${foldSearch(`${course.code} ${course.name}`)}"><button type="button" class="el-row el-option" data-elective-add="${course.code}">${courseHtml({ ...course, fits: true })}</button></li>`);

    function electiveHtml(elective) {
      const actions = safeHtml`<div class="el-actions" data-part="actions">${actionsHtml(elective)}</div>`;
      return safeHtml`<section class="el-elective" data-elective="${elective.code}" aria-labelledby="${idOf(elective)}-name">
        <div class="el-head"><h3 id="${idOf(elective)}-name" aria-level="${level}"><bdi class="el-code">${elective.code}</bdi> <bdi>${courseDisplayName(elective.name)}</bdi></h3>
          <p class="ux-meta">${elective.level && safeHtml`<span>${WORDS.level(elective.level)}</span>`}${elective.credit_hours && safeHtml`<span>${WORDS.credits(elective.credit_hours)}</span>`}</p>${needs && safeHtml`<p class="el-need" data-part="need"></p>`}</div>
        <div data-part="courses">${coursesHtml(elective)}</div>
        ${needs ? safeHtml`<div class="el-foot">${actions}<p class="el-state" data-part="state"></p></div>` : actions}
        <div class="el-offer" id="${idOf(elective)}" data-part="offer" hidden></div></section>`;
    }
    function draw() {
      const { electives, gone } = view();
      const aside = needs ? electives.filter(one => !needOf(one.code)) : [];
      const wanted = electives.filter(one => !aside.includes(one));
      box.innerHTML = String(safeHtml`${needs && !wanted.length && safeHtml`<p class="el-idle-all">${WORDS.idleAll}</p>`}${wanted.map(electiveHtml)}
        ${aside.length > 0 && safeHtml`<details class="el-idle"><summary>${WORDS.idle(aside.length)}</summary>${aside.map(electiveHtml)}</details>`}
        ${gone.length > 0 && safeHtml`<p class="el-doubt"><span class="ux-tone-icon" data-tone="warning" aria-hidden="true"></span> ${WORDS.gone} ${codesHtml(gone.map(([slot, code]) => `${slot}: ${code}`))}</p>`}`);
      electives.forEach(count);
    }
    /* The numbers of an elective, where its rows have a place for them. */
    function count(elective) {
      if (!needs) return;
      const need = needOf(elective.code);
      const { students = 0, can = {}, without = 0 } = need || {};
      part(elective.code, 'courses').closest('[data-elective]').querySelectorAll('[data-can]').forEach(cell => {
        const some = can[cell.dataset.can] || 0;
        cell.innerHTML = String(students ? safeHtml`<i class="el-bar" data-tone="${some < 0.6 * students ? 'warning' : 'ok'}" style="--w: ${Math.round(100 * some / students)}"></i>
          <span>${WORDS.of(some, students)}</span> <span class="visually-hidden">${WORDS.can}</span>` : '');
      });
      part(elective.code, 'need').textContent = need ? WORDS.need(students) : '';
      const missing = !elective.courses.length ? WORDS.none : without ? WORDS.without(without) : '';
      part(elective.code, 'state').innerHTML = String(students && (missing || without === 0) ? safeHtml`<span class="ux-tone-icon" data-tone="${missing ? 'warning' : 'ok'}" aria-hidden="true"></span> ${missing || WORDS.covered}` : '');
      part(elective.code, 'state').dataset.tone = missing ? 'warning' : 'ok';
    }
    /* One elective after a change in it. The field above its courses stays as it is. */
    function redraw(slot) {
      const { electives } = view();
      const elective = electives.find(one => one.code === slot);
      part(slot, 'courses').innerHTML = String(coursesHtml(elective));
      part(slot, 'actions').innerHTML = String(actionsHtml(elective));
      // A course added in one elective is pointed out in the list of another.
      if (open) offer.list().innerHTML = String(safeHtml`${optionsHtml(electives.find(one => one.code === open))}`);
      electives.forEach(count);
      if (open) offer.narrow();
    }
    const opener = slot => part(slot, 'actions')?.querySelector('[data-elective-open]');
    const offer = chooser(box, { none: () => WORDS.noneFits, noMatch: WORDS.noMatch }, button => change(open, [button.dataset.electiveAdd], true));

    function toggle(slot) {
      const before = open;
      open = before === slot ? '' : slot;
      const { electives } = view();
      const can = (open && needOf(open)?.can) || {};
      order = [...electives.find(one => one.code === slot).fits].sort((one, two) => (can[two] || 0) - (can[one] || 0));
      [before, open].filter(Boolean).forEach(one => {
        const place = part(one, 'offer');
        const elective = electives.find(each => each.code === one);
        place.hidden = one !== open;
        place.innerHTML = place.hidden ? '' : String(offerHtml(elective));
        part(one, 'actions').innerHTML = String(actionsHtml(elective));
        count(elective);
      });
      if (open) offer.narrow();
      (open ? offer.field() : opener(slot)).focus();
    }
    function change(slot, codes, chosen) {
      shown.lists.set(shown.programme, shown.side, slot, codes, chosen);
      redraw(slot);
      changed(chosen ? WORDS.added(codes.map(isolate).join(WORDS.join), isolate(slot)) : WORDS.removed(isolate(codes[0]), isolate(slot)));
    }

    box.addEventListener('click', event => {
      const button = event.target.closest('button');
      const slot = button && slotOf(button);
      if (!slot || !shown) return;
      const { electiveAdd, electiveDrop } = button.dataset;
      if ('electiveOpen' in button.dataset) toggle(slot);
      else if ('electiveCopy' in button.dataset) {
        change(slot, view().electives.find(one => one.code === slot).copy, true);
        opener(slot).focus();
      } else if (electiveAdd) offer.pick(button);
      else if (electiveDrop) {
        const buttons = () => [...part(slot, 'courses').querySelectorAll('[data-elective-drop]')];
        const at = buttons().indexOf(button);
        change(slot, [electiveDrop], false);
        (buttons()[at] || buttons().at(-1) || opener(slot)).focus();
      }
    });

    return {
      show(lists, programme, side) {
        const at = document.activeElement;
        const held = box.contains(at) && slotOf(at);
        open = '';
        shown = { lists, programme, side };
        draw();
        // Drawn again while somebody worked in it: the keyboard stays with its elective.
        if (held) opener(held)?.focus();
      },
      /* `needs` has other numbers. What is written and where the keyboard is stay as they are;
         an elective that students need by now comes out of those put aside. */
      update() {
        const aside = box.querySelector('.el-idle');
        view().electives.forEach(elective => {
          const section = part(elective.code, 'need').closest('[data-elective]');
          if (aside?.contains(section) && needOf(elective.code)) aside.before(section);
          count(elective);
        });
        if (!aside) return;
        const left = aside.querySelectorAll('[data-elective]').length;
        if (left) aside.querySelector('summary').textContent = WORDS.idle(left); else aside.remove();
      },
      clear() {
        open = '';
        shown = null;
        box.replaceChildren();
      },
      /* Escape in the courses offered: first the text typed goes, then they close. Whether
         it did either. */
      stepBack() {
        if (!open || !part(open, 'offer').contains(document.activeElement)) return false;
        if (!offer.clear()) toggle(open);
        return true;
      },
    };
  }

  /* ── A list to choose from, under a field that narrows it ────── */

  /* One list at a time is open in `box`: its field (.el-find), its rows (.el-options), each with
     the words it is found by (data-filter) and a button, and the line that says why there is none.
     `pick` gets the button of the row that was chosen. */
  function chooser(box, words, pick) {
    const list = () => box.querySelector('.el-options'), field = () => box.querySelector('.el-find > input');
    const left = () => [...list().querySelectorAll('li:not([hidden]) > button')];
    /* Only the rows with every word typed. */
    function narrow() {
      const typed = foldSearch(field().value).split(' '), rows = [...list().children], line = list().nextElementSibling;
      rows.forEach(row => { row.hidden = !typed.every(word => row.dataset.filter.includes(word)); });
      const none = !rows.length ? words.none() : rows.every(row => row.hidden) ? words.noMatch : '';
      if (line.textContent !== none) line.textContent = none;
    }
    /* Whether there was a text to clear. */
    function clear() {
      if (!field().value) return false;
      field().value = '';
      narrow();
      return true;
    }
    box.addEventListener('input', event => { if (event.target === field()) narrow(); });
    // Enter chooses the one row left, and never saves.
    box.addEventListener('keydown', event => {
      if (event.key !== 'Enter' || event.isComposing || event.target !== field()) return;
      event.preventDefault();
      if (left().length !== 1) return;
      pick(left()[0]);
      clear();
    });
    return {
      list, field, narrow, clear,
      /* A press on a row: the keyboard goes to the row that comes into its place. */
      pick(button) {
        const at = left().indexOf(button);
        pick(button);
        (left()[at] || left().at(-1) || field()).focus();
      },
    };
  }

  /* ── The window ──────────────────────────────────────────────── */

  function start(page) {
    const $ = name => document.getElementById(`electives${name}`);
    const dialog = $('Dialog');
    const layer = window.UXControls?.dialog;
    if (!dialog || !layer) return null;
    const sides = [...dialog.querySelectorAll('input[name="electivesSide"]')];
    /* While the window is open. `wanted` is the programme that was asked for, `programme` the
       one that is shown; `back` is what had the focus when the question came up. */
    let session = null;
    const electives = board($('Board'), words => {
      $('Status').textContent = words;
      $('Ask').hidden = true;
      say('');
      sync();
    });

    function say(text) {
      $('Alert').textContent = text;
      $('Alert').hidden = !text;
    }
    function draw() {
      const { lists: known, wanted, programme, side, failed } = session;
      const codes = known.programmes().length ? known.programmes() : [wanted].filter(Boolean);
      const select = $('Programme');
      if ([...select.options].map(one => one.value).join() !== codes.join()) select.innerHTML = String(safeHtml`${codes.map(code => safeHtml`<option value="${code}">${code}</option>`)}`);
      select.value = programme || wanted;
      sides.forEach(radio => { radio.checked = radio.value === side; });
      $('State').innerHTML = String(failed ? safeHtml`${failed} <button type="button" class="btn btn-sm btn-neutral" data-electives-retry>${WORDS.retry}</button>`
        : safeHtml`${!programme ? WORDS.reading : !known.may(programme, side) && WORDS.viewOnly}`);
      if (programme) electives.show(known, programme, side); else electives.clear();
      $('Ask').hidden = true;
      sync();
    }
    function sync() {
      if (!session || !layer.isOpen(dialog)) return;
      const { pending } = session;
      const left = session.lists.changed();
      const hold = pending ? WORDS.saving : page.hold();
      // While it saves, the button keeps the keyboard: it is there again when the save is refused.
      $('Save').disabled = !pending && Boolean(hold || !left.length);
      $('Save').setAttribute('aria-disabled', String(pending));
      dialog.querySelectorAll('[data-electives-work]').forEach(one => { one.inert = pending; });
      const note = left.length ? hold || WORDS.unsaved(named(left)) : '';
      if ($('Note').textContent !== note) $('Note').textContent = note;
    }

    /* Show a programme, reading it first when it is not known yet or has to be read again. */
    async function show(wanted, { again = false } = {}) {
      const mine = session;
      Object.assign(mine, { wanted, failed: '' });
      if (again || !mine.lists.has(wanted)) {
        mine.programme = '';
        draw();
        const result = await mine.lists.read(wanted);
        if (session !== mine || mine.wanted !== wanted) return;
        if (result.code) {
          mine.failed = result.code === 'BAD_PROGRAMME' ? WORDS.noPlans : WORDS.failed;
          draw();
          return;
        }
        mine.wanted = result.programme;
      }
      mine.programme = mine.wanted;
      // The side of the open timetable, or else the one this person may change.
      mine.side ||= SIDES.find(side => mine.lists.may(mine.programme, side)) || 'M';
      draw();
    }
    function open({ year, term, programme = '', side = '' }, returnFocus) {
      session = { lists: lists(page, year, term), wanted: programme, programme: '', side: SIDES.includes(side) ? side : '', failed: '', pending: false, back: null };
      $('Title').textContent = WORDS.title(isolate(year), isolate(term));
      $('Ask').hidden = true;
      $('Status').textContent = '';
      say('');
      const opened = layer.open(dialog, { initialFocus: () => $('Programme'), returnFocus, mayClose });
      if (opened) show(programme); else session = null;
      return opened;
    }

    async function save() {
      const mine = session;
      sync();
      if (!mine || mine.pending || $('Save').disabled) return;
      mine.pending = true;
      $('Ask').hidden = true;
      say('');
      sync();
      const answers = await mine.lists.save();
      // A list that is another one by now is read again.
      const again = new Set(answers.filter(one => one.code in OUTDATED).map(one => one.programme));
      for (const programme of again) {
        if (session === mine && (await mine.lists.read(programme)).code) again.delete(programme);
      }
      const refused = answers.filter(mine.lists.left);
      const saved = answers.filter(one => !refused.includes(one));
      mine.pending = false;
      if (session === mine && refused.length) {
        // The first that was refused is shown.
        mine.side = refused[0].side;
        show(refused[0].programme);
        say([saved.length && `${WORDS.saved(named(saved))}.`, why(refused, again)].filter(Boolean).join(' '));
        return;
      }
      if (session === mine) layer.close(dialog, 'done');
      // The window is gone by now, or was left while the save was out.
      if (saved.length) page.say(WORDS.saved(named(saved)), false);
      if (refused.length) page.say(why(refused, new Set()), true);
    }
    /* Nothing that was changed is lost without a question. */
    function mayClose() {
      if (session.pending || !session.lists.changed().length) return true;
      session.back = document.activeElement;
      $('Ask').hidden = false;
      $('Stay').focus();
      return false;
    }
    function stay() {
      $('Ask').hidden = true;
      (session.back?.isConnected ? session.back : $('Save')).focus();
    }
    $('Stay').addEventListener('click', stay);
    $('Leave').addEventListener('click', () => layer.close(dialog, 'cancel'));

    $('Programme').addEventListener('change', event => { say(''); show(event.target.value); });
    dialog.addEventListener('change', event => {
      if (event.target.name !== 'electivesSide') return;
      say('');
      session.side = event.target.value;
      draw();
    });
    dialog.addEventListener('click', event => {
      if (!event.target.closest?.('[data-electives-retry]')) return;
      $('Programme').focus();
      show(session.wanted, { again: true });
    });
    dialog.addEventListener('keydown', event => {
      if (event.isComposing || event.defaultPrevented) return;
      // Enter on a side never saves.
      if (event.key === 'Enter' && event.target.matches('input[type="radio"]')) event.preventDefault();
      if (event.key !== 'Escape') return;
      if (!$('Ask').hidden) { event.preventDefault(); stay(); } else if (electives.stepBack()) event.preventDefault();
    });
    $('Form').addEventListener('submit', event => {
      event.preventDefault();
      save();
    });
    dialog.addEventListener('ux-dialog-close', event => {
      if (event.target !== dialog) return;
      session = null;
      electives.clear();
    });
    return { open, sync };
  }

  window.TimetableElectives = { lists, board, chooser, start, named, why, OUTDATED, WORDS };
})();
