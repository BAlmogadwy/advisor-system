/* The fourth step of "Term setup": who may teach each course (core/services/term_setup.py).

   The names are the ones of the page "Instructors" and are saved at its address: a list for each
   programme and side, for every term. The students of some programmes sit in a course together,
   so here it is one course: a teacher is added to the lists of all of them, and taken off all.
   What is added and taken off stands on the lists as they are on file, also when somebody else
   has saved one meanwhile.

     step(page)   the step, in its panel of core/templates/core/term_setup.html

   `page` is the page's side of the work:
     read(url), write(url, body)   {data}, or {code, message, details} when it failed
     changed(words)                a teacher was added or taken off
     go(step)                      to another step
     noCourse(row)                 the words for an elective that has no course yet */
(function () {
  'use strict';
  const AR = document.documentElement.lang === 'ar';
  const WORDS = AR ? {
    of: (n, all) => `${n} من ${all}`, sections: 'الشعب', without: 'بلا مدرس', covered: 'لكل شعبة مدرس',
    given: n => pluralAr(n, { zero: 'بلا شعب', one: 'شعبة واحدة', two: 'شعبتان', few: '{n} شعب', many: '{n} شعبة', other: '{n} شعبة' }),
    facts: { courses: 'المقررات', sections: 'الشعب', need: 'ساعات التدريس المطلوبة', have: 'ساعات المدرسين' },
    teacher: 'مدرس', add: code => `إضافة مدرس إلى ${code}`, close: 'إغلاق القائمة', drop: (name, code) => `إزالة ${name} من ${code}`, inactive: 'غير نشط',
    first: 'اختر مقررها أولاً', others: n => `تدرّسها أقسام أخرى: ${n}`,
    find: 'الاسم أو القسم', noMatch: 'لا يوجد مدرس مطابق.', nobodyElse: 'كل المدرسين مضافون من قبل.', reading: 'جارٍ قراءة المدرسين…', retry: 'أعد المحاولة',
    hours: n => pluralAr(n, { zero: 'بلا ساعات', one: 'ساعة واحدة', two: 'ساعتان', few: '{n} ساعات', many: '{n} ساعة', other: '{n} ساعة' }),
    free: n => pluralAr(n, { zero: 'لا ساعات متاحة', one: 'ساعة واحدة متاحة', two: 'ساعتان متاحتان', few: '{n} ساعات متاحة', many: '{n} ساعة متاحة', other: '{n} ساعة متاحة' }),
    added: (name, code) => `أُضيف إلى ${code}: ${name}`, removed: (name, code) => `أُزيل من ${code}: ${name}`,
  } : {
    of: (n, all) => `${n} of ${all}`, sections: 'Sections', without: 'Without a teacher', covered: 'Every section has a teacher',
    given: n => `${n} section${n === 1 ? '' : 's'}`,
    facts: { courses: 'Courses', sections: 'Sections', need: 'Hours to teach', have: 'Teachers’ hours' },
    teacher: 'Teacher', add: code => `Add a teacher to ${code}`, close: 'Close the list', drop: (name, code) => `Take ${name} off ${code}`, inactive: 'Inactive',
    first: 'Choose its course first', others: n => `Taught by other departments: ${n}`,
    find: 'Name or department', noMatch: 'No teacher matches.', nobodyElse: 'Every teacher is on it already.', reading: 'Reading the teachers…', retry: 'Try again',
    hours: n => `${n} h`, free: n => (n ? `${n} h free` : 'No hours free'),
    added: (name, code) => `Added to ${code}: ${name}`, removed: (name, code) => `Taken off ${code}: ${name}`,
  };
  const SAVE = '/ops/instructors/course-assignments/set/', EVERYBODY = '/ops/instructors/list/?picker=1';
  const BY_NAME = new Intl.Collator('ar');
  const isolate = text => `\u2066${text}\u2069`;
  const nameOf = one => (AR && one.full_name_ar) || one.full_name;
  const total = (rows, number) => rows.reduce((sum, row) => sum + number(row), 0);
  const icon = path => safeHtml`<svg viewBox="0 0 24 24" width="14" height="14" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${path}</svg>`;
  const CROSS = icon(safeHtml`<path d="M7 7l10 10M17 7L7 17"/>`), PLUS = icon(safeHtml`<path d="M12 5v14M5 12h14"/>`), CHECK = icon(safeHtml`<path d="M5 12.5l4.5 4.5L19 7.5"/>`);

  /* ── The lists on file, and what is being changed in them ────── */

  function lists() {
    const onFile = new Map();    // by programme and course, as the server answered last
    const changes = new Map();   // by the same, for a teacher whether they are added or taken off
    const keyOf = one => `${one.program} ${one.course_code}`;
    const there = key => onFile.get(key).instructors.map(one => one.id);

    /* From now on a list names a teacher, or does not. What is on file already is no change. */
    function set(key, id, wanted) {
      const its = new Map(changes.get(key));
      if (there(key).includes(id) === wanted) its.delete(id); else its.set(id, wanted);
      if (its.size) changes.set(key, its); else changes.delete(key);
    }
    /* The teachers of a list, with what is being changed in it. */
    function named(key) {
      const its = [...(changes.get(key) || [])];
      const gone = its.filter(([, wanted]) => !wanted).map(([id]) => id);
      return [...there(key).filter(id => !gone.includes(id)), ...its.filter(([, wanted]) => wanted).map(([id]) => id)];
    }
    /* Lists as they are on file by now. Answers those that are being changed here and that
       somebody else has saved meanwhile. */
    function take(some) {
      return some.filter(list => {
        const key = keyOf(list), before = onFile.get(key), its = changes.get(key);
        onFile.set(key, list);
        its?.forEach((wanted, id) => set(key, id, wanted));
        return its && before.version !== list.version;
      });
    }
    return {
      keyOf, set, named, take,
      changing: key => changes.has(key),
      clear() { onFile.clear(); changes.clear(); },
      undo() { changes.clear(); },
      /* The lists that are being changed, as the save takes them. */
      unsaved: () => [...changes.keys()].sort().map(key => {
        const { program, course_code: code, version, instructors } = onFile.get(key);
        const most = new Map(instructors.map(one => [one.id, one.max_sections]));
        return { program, course_code: code, instructors: named(key).map(id => ({ id, max_sections: most.get(id) ?? null })), seen: version };
      }),
    };
  }

  /* ── The step ────────────────────────────────────────────────── */

  function step(page) {
    const panel = q('tsPeople');
    const names = lists();
    const known = new Map();   // everybody whose name was told, by id
    let setup = { side: '', near: [] };
    let seen = false, may = false;   // whether this person sees who teaches, and may name them
    let rows = [];             // the courses, each with who teaches it
    let hours = new Map();     // by teacher, what they have and the most they can have
    let open = '';             // the course a teacher is being looked for
    let everybody = null;      // whom there is to choose from, by id
    let reading = false, failed = '', offering = '';

    const rowOf = element => rows.find(row => row.name === element.closest('[data-row]')?.dataset.row);
    const trOf = row => [...panel.querySelectorAll('[data-row]')].find(tr => tr.dataset.row === row.name);
    const named = row => [...new Set(row.keys.flatMap(names.named))];
    // An elective without a course has nobody to be named for it.
    const ours = () => rows.filter(row => row.ours && row.keys);
    function takeLists(some) {
      some.forEach(list => list.instructors.forEach(one => known.set(one.id, one)));
      return names.take(some);
    }

    function chipHtml(row, id) {
      const one = known.get(id), number = row.ours && one.is_active ? row.given[id] : undefined, name = nameOf(one);
      return safeHtml`<li class="ts-chip"><bdi>${name}</bdi>${!one.is_active && safeHtml` <small data-tone="warning">${WORDS.inactive}</small>`}
        ${number !== undefined && safeHtml` <small class="ts-each" title="${WORDS.given(number)}"><span aria-hidden="true">${number}</span><span class="visually-hidden">${WORDS.given(number)}</span></small>`}
        ${may && safeHtml`<button type="button" data-drop="${id}" aria-label="${WORDS.drop(name, row.course_code)}">${CROSS}</button>`}</li>`;
    }
    function cellsHtml(row) {
      const isOpen = open === row.name;
      return safeHtml`<th scope="row" role="rowheader"><bdi class="el-code">${row.course_code}</bdi></th>
        <td role="cell"><bdi>${courseDisplayName(row.course_name)}</bdi></td>
        <td role="cell" class="n" data-label="${WORDS.sections}">${row.num_sections}</td>
        ${!row.keys ? safeHtml`<td role="cell" colspan="${row.ours ? 2 : 1}">${row.choose ? safeHtml`<button type="button" class="ts-link" data-choose>${WORDS.first}</button>` : safeHtml`<span class="ts-pill">${page.noCourse(row)}</span>`}</td>`
          : safeHtml`<td role="cell"><ul class="ts-names">${named(row).map(id => chipHtml(row, id))}
            ${may && row.keys.length > 0 && safeHtml`<li><button type="button" class="ts-add" data-open aria-expanded="${isOpen ? 'true' : 'false'}" aria-label="${isOpen ? WORDS.close : WORDS.add(row.course_code)}">${!isOpen && PLUS}${isOpen ? WORDS.close : WORDS.teacher}</button></li>`}</ul></td>
          ${row.ours && safeHtml`<td role="cell" class="n" data-label="${row.without ? WORDS.without : WORDS.covered}">${row.without ? safeHtml`<span class="ts-pill">${row.without}</span>`
            : safeHtml`<span class="ts-ok">${CHECK}<span class="visually-hidden">${WORDS.covered}</span></span>`}</td>`}`}`;
    }

    const written = new WeakMap();   // by row, its cells as they stand
    /* A row that is as it was is not touched, and neither is the list that is open under it. */
    function put(body, some) {
      const there = () => [...body.querySelectorAll('[data-row]')];
      if (there().map(tr => tr.dataset.row).join('|') !== some.map(row => row.name).join('|')) {
        if (body.querySelector('.ts-pick')) close();
        body.innerHTML = String(safeHtml`${some.map(row => safeHtml`<tr role="row" data-row="${row.name}" data-code="${row.course_code}"></tr>`)}`);
      }
      there().forEach((tr, index) => {
        const cells = cellsHtml(some[index]), at = document.activeElement;
        tr.toggleAttribute('data-changed', Boolean(some[index].keys?.some(names.changing)));
        if (written.get(tr) === String(cells)) return;
        const held = tr.contains(at) && (at.dataset.drop ? `[data-drop="${at.dataset.drop}"]` : 'button:not([data-drop])');
        tr.innerHTML = String(cells);
        written.set(tr, String(cells));
        if (held) (tr.querySelector(held) || tr.querySelector('button'))?.focus();
      });
    }
    function draw() {
      const own = rows.filter(row => row.ours), others = rows.filter(row => !row.ours);
      q('tsGiving').hidden = !seen;
      q('tsNotSeen').hidden = seen;
      put(q('tsGivenOurs'), own);
      put(q('tsGivenOthers'), others);
      q('tsGiven').hidden = !own.length;
      q('tsNoneOurs').hidden = own.length > 0;
      q('tsElsewhere').hidden = !others.length;
      q('tsElsewhere').querySelector('summary').textContent = WORDS.others(others.length);
      q('tsNamesOnly').hidden = may;

      const weeks = [...new Set(ours().flatMap(named))].map(id => known.get(id)).filter(one => one.is_active)
        .map(one => ({ ...weekOf(one), name: nameOf(one), counted: hours.has(one.id) })).sort((one, two) => BY_NAME.compare(one.name, two.name));
      // What they can teach is known when each of them has a limit.
      const have = weeks.length > 0 && weeks.every(one => one.most) && total(weeks, one => one.most);
      const facts = [['courses', ours().length], ['sections', total(ours(), row => row.num_sections)], ['need', total(ours(), row => row.num_sections * row.hours)], have && ['have', have]].filter(Boolean);
      q('tsGivenFacts').innerHTML = String(safeHtml`${facts.map(([name, value]) => safeHtml`<div><dt>${WORDS.facts[name]}</dt><dd>${value}</dd></div>`)}`);
      // It keeps its place from the beginning, so that the first name moves nothing.
      q('tsHours').hidden = !ours().length;
      q('tsNobodyNamed').hidden = weeks.length > 0;
      q('tsHours').querySelector('ul').innerHTML = String(safeHtml`${weeks.map(one => safeHtml`<li><bdi>${one.name}</bdi>${one.most && safeHtml`<i class="el-bar" style="--w: ${Math.round(100 * one.has / one.most)}"></i>`}<span>${one.most ? WORDS.of(one.has, one.most) : one.counted && WORDS.hours(one.has)}</span></li>`)}`);
      if (open) drawOffer();
    }

    /* ── Whom to add ── */

    /* The hours of somebody: those the numbers give them, and the most they can have, where this
       person may know it. Who was added since the numbers came has none yet. */
    const weekOf = one => hours.get(one.id) || { has: 0, most: everybody?.get(one.id)?.max_weekly_hours };
    function freeOf(one) {
      const { has, most } = weekOf(one);
      return most ? WORDS.free(most - has) : '';
    }
    const offer = window.TimetableElectives.chooser(panel, { none: () => failed || (everybody ? WORDS.nobodyElse : WORDS.reading), noMatch: WORDS.noMatch },
      button => change(rows.find(row => row.name === open), Number(button.dataset.add), true));
    /* Those of the department first. */
    function drawOffer() {
      const on = named(rows.find(row => row.name === open)), near = one => one.programmes.some(code => setup.near.includes(code));
      const some = [...(everybody?.values() || [])].filter(one => !on.includes(one.id)).sort((one, two) => near(two) - near(one) || BY_NAME.compare(nameOf(one), nameOf(two)));
      const html = String(safeHtml`${some.map(one => safeHtml`<li data-filter="${foldSearch(`${one.full_name} ${one.full_name_ar} ${one.department}`)}"><button type="button" class="el-row el-option ts-one" data-add="${one.id}"><bdi class="el-name">${nameOf(one)}</bdi><bdi class="el-note">${one.department.split(/\s*[,;،]\s*/).join(', ')}</bdi><span class="ts-free">${freeOf(one)}</span></button></li>`)}`);
      const list = offer.list(), held = list.contains(document.activeElement) && document.activeElement.dataset.add;
      if (html !== offering) {
        const at = list.scrollTop;
        list.innerHTML = offering = html;
        list.scrollTop = at;
        if (held) (list.querySelector(`[data-add="${held}"]`) || offer.field()).focus();
      }
      panel.querySelector('[data-teachers-retry]').hidden = !failed;
      offer.narrow();
    }
    /* What did not come is asked for again when somebody wants it. */
    async function read(again = false) {
      if (everybody || reading || (failed && !again)) return;
      reading = true;
      failed = '';
      const result = await page.read(EVERYBODY);
      reading = false;
      if (result.data) {
        everybody = new Map(result.data.instructors.map(one => [one.id, one]));
        everybody.forEach((one, id) => known.set(id, one));
      } else failed = result.message;
      if (open) drawOffer();
    }
    function close() {
      open = offering = '';
      panel.querySelector('.ts-pick')?.remove();
    }
    function toggle(row) {
      const again = open === row.name;
      close();
      if (!again) {
        open = row.name;
        const pick = document.createElement('tr');
        pick.className = 'ts-pick';
        pick.setAttribute('role', 'row');
        pick.innerHTML = String(safeHtml`<td role="cell" colspan="${row.ours ? 5 : 4}"><div class="el-offer" id="tsPick"><div class="fb-search fb-sm el-find"><input type="search" aria-label="${WORDS.find}" placeholder="${WORDS.find}" autocomplete="off"></div>
          <ul class="el-options"></ul><p class="ux-choice-status" role="status"></p><p><button type="button" class="btn btn-sm btn-neutral" data-teachers-retry>${WORDS.retry}</button></p></div></td>`);
        trOf(row).after(pick);
        read(true);
      }
      draw();
      (again ? trOf(row).querySelector('[data-open]') : offer.field()).focus();
    }
    function change(row, id, wanted) {
      row.keys.forEach(key => names.set(key, id, wanted));
      draw();
      const words = wanted ? WORDS.added : WORDS.removed;
      page.changed(words(isolate(nameOf(known.get(id))), isolate(row.course_code)));
    }

    panel.addEventListener('click', event => {
      const button = event.target.closest('button');
      if (!button || !panel.contains(button)) return;
      const row = rowOf(button);
      if ('open' in button.dataset) toggle(row);
      else if ('choose' in button.dataset) page.go(2);
      else if ('teachersRetry' in button.dataset) {
        offer.field().focus();
        read(true);
        drawOffer();
      } else if (button.dataset.add) offer.pick(button);
      else if (button.dataset.drop) {
        const drops = () => [...trOf(row).querySelectorAll('[data-drop]')], at = drops().indexOf(button);
        change(row, Number(button.dataset.drop), false);
        (drops()[at] || drops().at(-1) || trOf(row).querySelector('[data-open]')).focus();
      }
    });

    return {
      draw, read: () => read(),
      /* Another choice: nothing of the one before it stays. `near` are the programmes whose own
         teachers are offered first. */
      begin(side, near) {
        setup = { side, near };
        names.clear();
        close();
        rows = [];
        hours = new Map();
      },
      /* The numbers of the server's answer: its courses, who teaches them (null when this person
         may not see it), and what they may change. Answers the lists that are being changed here
         and that somebody else has saved meanwhile. */
      take(sections, found, { teachers, electives }) {
        seen = Boolean(found);
        may = teachers;
        const taught = new Map((found?.courses || []).map(one => [`${one.course_key} ${one.course_code}`, one]));
        const moved = takeLists([...taught.values()].flatMap(one => one.lists));
        rows = found ? sections.filter(row => !row.off_timetable).map(row => {
          const name = `${row.course_key} ${row.course_code}`, its = taught.get(name);
          const choose = row.limit_programmes.some(code => electives[code]?.includes(setup.side));
          return { ...row, ...its, name, choose, keys: its && its.lists.map(names.keyOf) };
        }) : [];
        hours = new Map((found?.people || []).map(one => [one.id, { has: one.hours, most: one.max_weekly_hours }]));
        return moved;
      },
      /* The courses whose teachers are being changed, and the lists as they would be saved. */
      changed: () => [...new Set(names.unsaved().map(one => one.course_code))],
      unsaved: names.unsaved,
      undo() { names.undo(); draw(); },
      async save() {
        const result = await page.write(SAVE, { section: setup.side, lists: names.unsaved() });
        takeLists(result.data?.lists || result.details?.lists || []);
        return result;
      },
      /* Our courses that need a teacher, and their sections that have none. */
      courses: () => ours().length,
      missing: () => total(ours(), row => row.without),
      /* Escape in the list: first the text typed goes, then the list closes. Whether it did either. */
      stepBack() {
        if (!open || !q('tsPick').contains(document.activeElement)) return false;
        if (!offer.clear()) toggle(rows.find(row => row.name === open));
        return true;
      },
    };
  }

  window.TermSetupTeachers = { step };
})();
