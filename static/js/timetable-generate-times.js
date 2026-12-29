/* The class times of a new draft, in the Generate dialog of the timetable workspace.

   One list to choose from: the default times, the open timetable's own (when it has
   some), and every list saved under a name (core/services/timetable_saved_times.py). The
   chosen one is drawn as a day beside it. "New times" and "Edit" open the editor in the
   same dialog: a start and an end for each lecture and lab, saved under a name or used
   once. The online windows and the policy columns cannot be changed there, since the
   server refuses a list without them: they go with every list as they are.

   The page keeps the dialog (its opening, its other fields, the sending). In the page as
   window.TimetableGenerateTimes; every element here is made with the DOM, never from
   markup, so a name a person typed is only ever text. */
(function () {
  'use strict';
  const AR = document.documentElement.lang === 'ar';
  const LISTS = ['slot_config', 'lab_slot_config'];
  const PAD = value => String(value).padStart(2, '0');
  const clock = total => `${PAD(Math.floor(total / 60))}:${PAD(total % 60)}`;
  const isolate = text => `${String.fromCharCode(0x2068)}${text}${String.fromCharCode(0x2069)}`;
  const DAY_END = 24 * 60;
  const STEP = 5;
  // What a new row starts as: a lecture of 75 minutes, a lab of 100, after a short break.
  const LENGTH = { slot_config: 75, lab_slot_config: 100 };
  const BREAK = { slot_config: 15, lab_slot_config: 5 };
  // No lecture starts in the midday prayer time (its start, and the first start after it).
  const PRAYER = [11 * 60 + 30, 13 * 60];

  const count = (n, english, arabic) => (AR ? pluralAr(n, arabic) : `${n} ${english}${n === 1 ? '' : 's'}`);
  const WORDS = AR ? {
    default: 'الأوقات الافتراضية', open: 'أوقات السيناريو المفتوح', draft: 'أوقات لهذه المسودة فقط',
    lectures: n => count(n, '', { zero: 'لا محاضرات', one: 'محاضرة واحدة', two: 'محاضرتان', few: '{n} محاضرات', many: '{n} محاضرةً', other: '{n} محاضرة' }),
    labs: n => count(n, '', { zero: 'لا معامل', one: 'معمل واحد', two: 'معملان', few: '{n} معامل', many: '{n} معملاً', other: '{n} معمل' }),
    by: name => `حفظها ${name}`, loading: 'جاري تحميل الأوقات المحفوظة…', failed: 'تعذّر تحميل الأوقات المحفوظة.', retry: 'إعادة المحاولة',
    lecture: 'محاضرات', lab: 'معامل', online: 'عن بُعد', listed: { slot_config: 'المحاضرات', lab_slot_config: 'المعامل', online: 'عن بُعد فقط' },
    newTitle: 'أوقات جديدة', editTitle: 'تعديل الأوقات', copyOf: name => `تبدأ من نسخة من: ${name}`, editSub: 'الجداول التي أُنشئت بها سابقاً لا تتغير.',
    start: { slot_config: n => `بداية المحاضرة ${n}`, lab_slot_config: n => `بداية المعمل ${n}` },
    end: { slot_config: n => `نهاية المحاضرة ${n}`, lab_slot_config: n => `نهاية المعمل ${n}` },
    remove: { slot_config: n => `حذف المحاضرة ${n}`, lab_slot_config: n => `حذف المعمل ${n}` },
    add: { slot_config: 'محاضرة أخرى', lab_slot_config: 'معمل آخر' },
    locked: 'أوقات ثابتة لا تتغير هنا:', lockedKind: { online_only: 'المقررات عن بُعد', policy_only: 'مقررات لها أوقات خاصة' },
    none: { slot_config: 'أضف وقت محاضرة واحداً على الأقل.', lab_slot_config: 'أضف وقت معمل واحداً على الأقل.' },
    name: 'اكتب اسماً لهذه الأوقات.', taken: 'هذا الاسم مستخدم لأوقات أخرى محفوظة. اختر اسماً آخر.', long: 'الاسم أطول من 60 حرفاً.',
    changed: 'غيّر شخص آخر هذه الأوقات أثناء تعديلك. لم يُحفظ شيء: اكتب اسماً جديداً لحفظ أوقاتك منفصلة.',
    gone: 'حُذفت هذه الأوقات أثناء تعديلك. احفظها باسم إن أردت الاحتفاظ بها.',
    notYours: 'يغيّر هذه الأوقات من حفظها فقط. احفظ أوقاتك باسم آخر.', full: 'امتلأت قائمة الأوقات المحفوظة. احذف ما لا تحتاجه أولاً.',
    notSaved: 'لم تُحفظ الأوقات. حاول مرة أخرى.', notDeleted: 'لم تُحذف الأوقات. حاول مرة أخرى.', deleteChanged: 'غيّر شخص آخر هذه الأوقات. راجعها ثم احذفها إن أردت.',
    saved: name => `حُفظت الأوقات: ${name}`, deleted: name => `حُذفت الأوقات: ${name}`,
    askDelete: name => `حذف الأوقات ${name}؟ الجداول التي أُنشئت بها تبقى كما هي.`, yesDelete: 'حذف', noDelete: 'إبقاء',
    askLeave: 'لم تُحفظ تغييراتك.', yesLeave: 'خروج دون حفظ', noLeave: 'متابعة التعديل',
    comma: '، ',
  } : {
    default: 'Default times', open: 'Times of the open scenario', draft: 'Times for this draft only',
    lectures: n => count(n, 'lecture'), labs: n => count(n, 'lab'),
    by: name => `saved by ${name}`, loading: 'Loading the saved times…', failed: 'The saved times could not be loaded.', retry: 'Try again',
    lecture: 'Lectures', lab: 'Labs', online: 'Online', listed: { slot_config: 'Lectures', lab_slot_config: 'Labs', online: 'Online only' },
    newTitle: 'New times', editTitle: 'Edit times', copyOf: name => `Starts as a copy of: ${name}`, editSub: 'Timetables already made with them do not change.',
    start: { slot_config: n => `Start of lecture ${n}`, lab_slot_config: n => `Start of lab ${n}` },
    end: { slot_config: n => `End of lecture ${n}`, lab_slot_config: n => `End of lab ${n}` },
    remove: { slot_config: n => `Remove lecture ${n}`, lab_slot_config: n => `Remove lab ${n}` },
    add: { slot_config: 'Add a lecture', lab_slot_config: 'Add a lab' },
    locked: 'Fixed times, not changed here:', lockedKind: { online_only: 'online courses', policy_only: 'courses with times of their own' },
    none: { slot_config: 'Add at least one lecture time.', lab_slot_config: 'Add at least one lab time.' },
    name: 'Give these times a name.', taken: 'Other saved times have this name. Choose another.', long: 'The name is longer than 60 characters.',
    changed: 'Someone else changed these times while you were editing. Nothing was saved: give yours a new name to keep them apart.',
    gone: 'These times were deleted while you were editing. Save them under a name to keep them.',
    notYours: 'Only the person who saved these times may change them. Save yours under another name.', full: 'The list of saved times is full. Delete some you no longer need first.',
    notSaved: 'The times were not saved. Try again.', notDeleted: 'The times were not deleted. Try again.', deleteChanged: 'Someone else changed these times. Look at them again before you delete them.',
    saved: name => `Times saved: ${name}`, deleted: name => `Times deleted: ${name}`,
    askDelete: name => `Delete the times ${name}? Timetables made with them stay as they are.`, yesDelete: 'Delete', noDelete: 'Keep them',
    askLeave: 'Your changes are not saved.', yesLeave: 'Leave without saving', noLeave: 'Keep editing',
    comma: ', ',
  };

  /* ── Times ── */
  const SC = () => window.TimetableSlotConfig;
  /* A stored time as HH:MM ("8:30" and "08:30:00" are the same column). */
  const stored = value => { const at = SC().minutes(value); return at === null ? String(value ?? '') : clock(at); };
  /* A time as typed: "9", "930", "9:30", "9.30" and Arabic digits too; null for anything else. */
  function typed(text) {
    const plain = SC().typedTime(text).trim().replace(/[.,\u066B]/, ':').replace(/^(\d{1,2})(\d\d)$/, '$1:$2').replace(/^(\d{1,2})$/, '$1:00');
    const at = SC().minutes(plain);
    return at === null ? null : clock(at);
  }
  const key = slot => `${stored(slot.start)}|${stored(slot.end)}`;
  const flagged = slot => Boolean(slot.online_only || slot.policy_only);
  /* Everything a new draft keeps of its columns: names, times and flags. */
  const signature = lists => JSON.stringify(LISTS.map(list => (lists[list] || []).map(slot => [
    String(slot.label ?? ''), stored(slot.start), stored(slot.end), Boolean(slot.online_only), Boolean(slot.policy_only)])));
  const asStored = slots => (slots || []).map(slot => ({ ...slot, start: stored(slot.start), end: stored(slot.end) }));
  const byName = rows => [...(rows || [])].sort((a, b) => a.name.localeCompare(b.name, document.documentElement.lang, { numeric: true }));
  const byTime = (a, b) => a.start.localeCompare(b.start) || a.end.localeCompare(b.end);

  /* A list with every flagged default column it lacks (matched by start and end) put
     back where the defaults have it: after the nearest earlier default column the list
     keeps, else before the nearest later one, else at the end. The server refuses a list
     without them. */
  function withDefaultFlagged(slots, defaults) {
    const out = [...(slots || [])];
    const at = slot => out.findIndex(item => key(item) === key(slot));
    (defaults || []).forEach((slot, index) => {
      if (!flagged(slot) || at(slot) >= 0) return;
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

  /* The server's refusal of the times, in words; '' when it refused something else. */
  function refusalText(error) {
    const details = error?.details || {};
    if (error?.code === 'VALIDATION_SLOTS') {
      const lines = (details.errors || []).slice(0, 6).map(item => {
        const where = item.index >= 0 ? (AR ? ` العمود ${item.index + 1}` : ` column ${item.index + 1}`) : '';
        return `${WORDS.listed[item.list] || item.list}${where}: ${SC().fieldErrorText(item)}`;
      });
      return (AR ? 'أوقات غير صحيحة: ' : 'Some times are not valid: ') + lines.join(AR ? '؛ ' : '; ');
    }
    if (error?.code === 'SLOT_FLAGS_DROPPED') {
      const dropped = details.dropped_flags || [];
      const named = flag => dropped.filter(column => (column.flags || []).includes(flag))
        .map(column => `${String.fromCharCode(0x2066)}${column.label} (${column.start}–${column.end})${String.fromCharCode(0x2069)}`).join(WORDS.comma);
      const online = named('online_only');
      const policy = named('policy_only');
      const parts = [
        online && (AR ? `نوافذ المقررات عن بُعد: ${online}` : `the online windows: ${online}`),
        policy && (AR ? `أعمدة عرض السياسة: ${policy}` : `the policy display columns: ${policy}`),
      ].filter(Boolean);
      return AR ? `يجب أن تبقى هذه الأعمدة كما هي: ${parts.join('؛ ')}. اختر أوقاتاً أخرى.`
        : `These columns must stay as they are, ${parts.join('; ')}. Choose other times.`;
    }
    if (error?.code === 'SLOTS_NEED_CLASSIC') {
      return AR ? 'المحرك الجديد يبني على شبكته الثابتة: اختر الأوقات الافتراضية أو المولد الحالي.'
        : 'The new scheduler engine builds on its own fixed grid: choose the default times or the current generator.';
    }
    return '';
  }

  /* ── Drawing ── */
  function el(tag, attributes = {}, ...inside) {
    const node = document.createElement(tag);
    Object.entries(attributes).forEach(([name, value]) => {
      if (value === false || value === null || value === undefined) return;
      if (name === 'class') node.className = value;
      else if (name === 'style') Object.entries(value).forEach(([property, to]) => node.style.setProperty(property, to));
      else node.setAttribute(name, value === true ? '' : value);
    });
    node.append(...inside.filter(one => one !== null && one !== undefined && one !== ''));
    return node;
  }
  const SVG = 'http://www.w3.org/2000/svg';
  const PATHS = { plus: 'M12 5v14M5 12h14', bin: 'M5 7h14M10 7V4h4v3M7 7l1 13h8l1-13' };
  function icon(name) {
    const svg = document.createElementNS(SVG, 'svg');
    Object.entries({ viewBox: '0 0 24 24', width: 15, height: 15, fill: 'none', stroke: 'currentColor', 'stroke-width': 2, 'stroke-linecap': 'round', 'stroke-linejoin': 'round', 'aria-hidden': 'true' })
      .forEach(([attribute, value]) => svg.setAttribute(attribute, value));
    const path = document.createElementNS(SVG, 'path');
    path.setAttribute('d', PATHS[name]);
    svg.append(path);
    return svg;
  }
  const ltr = text => el('bdi', { dir: 'ltr' }, text);
  const spans = slots => slots.map(slot => ({ from: SC().minutes(slot.start), to: SC().minutes(slot.end), slot }))
    .filter(one => one.from !== null && one.to !== null && one.to > one.from).sort((a, b) => a.from - b.from || a.to - b.to);
  /* Times that meet stand side by side: each with its lane, and how many lanes there are. */
  function lanes(items) {
    let group = [];
    let until = -1;
    items.forEach(item => {
      if (item.from >= until) { group = []; until = -1; }
      const taken = group.filter(one => one.to > item.from).map(one => one.lane);
      item.lane = 0;
      while (taken.includes(item.lane)) item.lane += 1;
      group.push(item);
      item.group = group;
      until = Math.max(until, item.to);
    });
    items.forEach(item => { item.of = Math.max(...item.group.map(one => one.lane)) + 1; });
    return items;
  }
  const kinds = lists => {
    const all = LISTS.flatMap(list => (lists[list] || []).map(slot => ({ slot, list })));
    const of = test => all.filter(test).map(one => one.slot);
    return {
      lecture: of(one => one.list === 'slot_config' && !one.slot.online_only),
      lab: of(one => one.list === 'lab_slot_config' && !one.slot.online_only),
      online: of(one => one.slot.online_only),
    };
  };

  /* A day as two thin lines, lectures over labs, to tell the lists apart at a glance. */
  function strip(lists, range) {
    const { lecture, lab } = kinds(lists);
    const percent = value => `${(value / (range.to - range.from)) * 100}%`;
    const line = (slots, kind) => el('span', { class: 'gen-strip-line', 'data-kind': kind }, ...lanes(spans(slots)).map(one => el('span', {
      class: 'gen-strip-bar',
      style: { 'inset-inline-start': percent(one.from - range.from), 'inline-size': percent(one.to - one.from),
        'inset-block-start': `${(one.lane / one.of) * 100}%`, 'block-size': `${100 / one.of}%` },
    })));
    return el('span', { class: 'gen-strip', 'aria-hidden': 'true' }, line(lecture, 'lecture'), line(lab, 'lab'));
  }

  /* The day itself: lectures, labs and the online windows beside the hours. */
  function dayPicture(lists) {
    const of = kinds(lists);
    const shown = ['lecture', 'lab', 'online'].filter(kind => kind !== 'online' || of.online.length);
    const all = shown.flatMap(kind => spans(of[kind]));
    const from = Math.min(8 * 60, ...all.map(one => Math.floor(one.from / 60) * 60));
    const to = Math.max(17 * 60, ...all.map(one => one.to)) + 5;
    const at = value => `${((value - from) / (to - from)) * 100}%`;
    const tall = one => `calc(${((one.to - one.from) / (to - from)) * 100}% - 1px)`;
    const hours = [];
    for (let hour = Math.ceil(from / 60) + 1; hour * 60 < to; hour++) hours.push(hour);
    const block = kind => one => el('span', {
      class: 'gen-block', 'data-kind': one.slot.policy_only ? 'fixed' : kind, title: isolate(`${clock(one.from)}–${clock(one.to)}`),
      style: { 'inset-block-start': at(one.from), 'block-size': tall(one),
        'inset-inline-start': `calc(${(one.lane / one.of) * 100}% + 3px)`, 'inline-size': `calc(${100 / one.of}% - ${one.of > 1 ? 5 : 6}px)` },
    }, el('span', {}, clock(one.from)), el('span', {}, clock(one.to)));
    // A column whose times meet gets more of the width.
    const drawn = Object.fromEntries(shown.map(kind => [kind, lanes(spans(of[kind]))]));
    const width = kind => `minmax(0, ${8 + 5 * Math.max(1, ...drawn[kind].map(one => one.of))}fr)`;
    const picture = el('div', { class: 'gen-day', style: { 'grid-template-columns': ['42px', ...shown.map(width)].join(' ') }, 'aria-hidden': 'true' },
      el('span', { class: 'gen-day-head' }), ...shown.map(kind => el('span', { class: 'gen-day-head' }, WORDS[kind])),
      el('span', { class: 'gen-hours' }, ...hours.filter(hour => hour % 2).map(hour => el('span', { style: { 'inset-block-start': at(hour * 60) } }, `${PAD(hour)}:00`))),
      ...shown.map(kind => el('span', { class: 'gen-track' },
        ...hours.map(hour => el('span', { class: 'gen-line', style: { 'inset-block-start': at(hour * 60) } })),
        el('span', { class: 'gen-prayer', style: { 'inset-block-start': at(PRAYER[0]), 'block-size': `${((PRAYER[1] - PRAYER[0]) / (to - from)) * 100}%` } }),
        ...drawn[kind].map(block(kind)))));
    // The same in words, for who does not see it.
    const said = [[of.lecture, 'slot_config'], [of.lab, 'lab_slot_config'], [of.online, 'online']].filter(([slots]) => slots.length)
      .map(([slots, list]) => `${WORDS.listed[list]}: ${spans(slots).map(one => isolate(`${clock(one.from)}–${clock(one.to)}`)).join(WORDS.comma)}.`).join(' ');
    return [picture, el('p', { class: 'visually-hidden' }, said)];
  }

  /* ── The dialog's part ──
     page: { defaults() -> both lists, setDefaults(both), read() -> the saved lists' answer or null,
     write(url, body, refused(error)) -> the answer or null, changed() } */
  function start(page) {
    const $ = id => document.getElementById(id);
    const dialog = $('twGenerateDialog');
    const state = { saved: null, failed: false, asked: 0, own: null, draft: null, chosen: 'default', before: '', touched: false, onlyDefault: false, editing: null, pending: false };
    const defaults = () => { const { slot_config, lab_slot_config } = page.defaults(); return { slot_config: slot_config || [], lab_slot_config: lab_slot_config || [] }; };
    const complete = lists => {
      const base = defaults();
      const lectures = asStored(lists.slot_config);
      const labs = asStored(lists.lab_slot_config);
      return {
        slot_config: withDefaultFlagged(lectures.length ? lectures : base.slot_config, base.slot_config),
        lab_slot_config: withDefaultFlagged(labs.length ? labs : base.lab_slot_config, base.lab_slot_config),
      };
    };

    /* What can be chosen, in the order it is listed. */
    function choices() {
      const out = [{ key: 'default', name: WORDS.default, lists: defaults() }];
      if (state.draft) out.push({ key: 'draft', name: WORDS.draft, lists: state.draft });
      byName(state.saved).forEach(row => out.push({ key: `saved-${row.id}`, name: row.name, typed: true, saved: row,
        lists: complete({ slot_config: row.slots, lab_slot_config: row.lab_slots }) }));
      // The open timetable's own times, unless they are in the list already.
      if (state.own && !out.some(one => signature(one.lists) === signature(state.own))) out.splice(1, 0, { key: 'open', name: WORDS.open, lists: state.own });
      return out;
    }
    const chosen = () => choices().find(one => one.key === state.chosen) || choices()[0];
    /* Where the dialog starts: the open timetable's times, by their saved name if they have one. */
    const first = () => (state.own ? choices().find(one => signature(one.lists) === signature(state.own))?.key : '') || 'default';

    /* ── Choosing ── */
    function row(choice, range) {
      const { lecture, lab } = kinds(choice.lists);
      const input = el('input', { type: 'radio', name: 'twGenTimes', value: choice.key });
      input.checked = choice.key === state.chosen;
      input.disabled = state.onlyDefault && choice.key !== 'default';
      const meta = [`${WORDS.lectures(lecture.length)} · ${WORDS.labs(lab.length)}`];
      if (choice.saved?.created_by) meta.push(' · ', WORDS.by(isolate(choice.saved.created_by)));
      return el('label', { class: 'gen-set' }, input, el('span', { class: 'gen-dot', 'aria-hidden': 'true' }),
        el('span', { class: 'gen-set-words' }, el('span', { class: 'gen-set-name' }, choice.typed ? el('bdi', {}, choice.name) : choice.name), el('span', { class: 'gen-set-meta' }, ...meta)),
        strip(choice.lists, range));
    }
    function drawList() {
      const list = $('twGenTimesList');
      const held = list.contains(document.activeElement);
      const all = choices();
      if (!all.some(one => one.key === state.chosen)) state.chosen = first();
      const ends = all.flatMap(one => { const { lecture, lab } = kinds(one.lists); return spans([...lecture, ...lab]); });
      const range = { from: Math.min(8 * 60, ...ends.map(one => one.from)), to: Math.max(18 * 60, ...ends.map(one => one.to)) };
      list.replaceChildren(...all.map(one => row(one, range)));
      if (held) list.querySelector('input:checked')?.focus();
      const note = $('twGenTimesNote');
      if (state.failed) {
        const again = el('button', { type: 'button', class: 'gen-link' }, WORDS.retry);
        again.addEventListener('click', load);
        note.replaceChildren(`${WORDS.failed} `, again);
      } else note.textContent = state.saved ? '' : WORDS.loading;
      drawChosen();
    }
    function drawChosen() {
      const now = chosen();
      const mine = Boolean(now.saved?.can_edit) && !state.onlyDefault;
      $('twGenTimesEdit').hidden = !mine;
      $('twGenTimesDelete').hidden = !mine;
      $('twGenTimesNew').disabled = state.onlyDefault;
      if (state.editing) drawEdited(); else drawDay(now.lists, now.name);
      page.changed?.();
    }
    function drawDay(lists, name) {
      $('twGenDay').replaceChildren(...dayPicture(lists));
      $('twGenDayName').textContent = name;
    }
    async function load() {
      const asked = ++state.asked;
      state.failed = false;
      if (!state.saved) tell(WORDS.loading);
      drawList();
      const answer = await page.read();
      if (asked !== state.asked) return;
      if (answer?.defaults) page.setDefaults(answer.defaults);
      if (Array.isArray(answer?.templates)) state.saved = answer.templates;
      else state.failed = true;
      if (state.failed) tell(WORDS.failed);
      else if ($('twGenTimesStatus').textContent === WORDS.loading) tell('');
      // Now their name is known, if they have one; a choice made meanwhile stays.
      if (!state.touched) state[state.onlyDefault ? 'before' : 'chosen'] = first();
      drawList();
    }

    /* ── A question, above the buttons: never a second dialog over this one ── */
    function ask({ text, yes, no, tone, then, back }) {
      const box = $('twGenAsk');
      const agree = el('button', { type: 'button', class: `btn btn-sm ${tone === 'danger' ? 'btn-danger' : 'btn-neutral'}` }, yes);
      const keep = el('button', { type: 'button', class: 'btn btn-sm btn-neutral' }, no);
      agree.addEventListener('click', () => { stopAsking(); then(); });
      keep.addEventListener('click', () => { stopAsking(); (typeof back === 'function' ? back() : back)?.focus?.(); });
      box.replaceChildren(el('p', { id: 'twGenAskText' }, text), agree, keep);
      box.hidden = false;
      keep.focus();
    }
    function stopAsking() { $('twGenAsk').hidden = true; $('twGenAsk').replaceChildren(); }
    function alert(text) {
      const line = $('twGenError');
      line.textContent = text || '';
      line.hidden = !text;
    }
    function tell(text) { if ($('twGenTimesStatus').textContent !== text) $('twGenTimesStatus').textContent = text; }

    function askDelete() {
      const now = chosen();
      if (!now.saved || state.pending) return;
      ask({ text: WORDS.askDelete(isolate(now.name)), yes: WORDS.yesDelete, no: WORDS.noDelete, tone: 'danger', back: $('twGenTimesDelete'), then: () => remove(now.saved) });
    }
    async function remove(saved) {
      let code = '';
      state.pending = true;
      alert('');
      const answer = await page.write(`/ops/tw/slot-templates/${saved.id}/delete/`, { revision: saved.revision }, error => { code = error?.code || 'FAILED'; });
      state.pending = false;
      if (answer || code === 'TEMPLATE_NOT_FOUND') {
        state.saved = (state.saved || []).filter(one => one.id !== saved.id);
        tell(WORDS.deleted(isolate(saved.name)));
      } else alert(code === 'TEMPLATE_CHANGED' ? WORDS.deleteChanged : code === 'NOT_YOURS' ? WORDS.notYours : WORDS.notDeleted);
      load();
      // The button that had the keyboard may be gone; whoever went on meanwhile is left alone.
      if (!state.editing && [null, document.body, dialog].includes(document.activeElement)) $('twGenTimesList').querySelector('input:checked')?.focus();
    }

    /* ── The editor ── */
    let serial = 0;
    function startEditing(saved) {
      if (state.pending) return;
      const from = chosen();
      const lists = {};
      const locked = {};
      LISTS.forEach(list => {
        lists[list] = from.lists[list].filter(slot => !flagged(slot)).map(slot => ({ key: `t${++serial}`, label: slot.label || '', start: slot.start, end: slot.end, was: `${slot.start}-${slot.end}` }));
        locked[list] = from.lists[list].filter(flagged);
      });
      state.editing = { saved, lists, locked, was: '', name: saved ? saved.name : '' };
      state.editing.was = JSON.stringify(payload());
      $('twGenTimesName').value = state.editing.name;
      heads(saved ? WORDS.editTitle : WORDS.newTitle, saved ? WORDS.editSub : WORDS.copyOf(isolate(from.name)));
      show(true);
      nameError('');
      LISTS.forEach(drawRows);
      drawLocked();
      drawEdited();
      $('twGenTimesName').focus();
    }
    const TITLE = { title: $('twGenTitle').textContent, sub: $('twGenSub').textContent };
    function heads(title, sub) { $('twGenTitle').textContent = title; $('twGenSub').textContent = sub; }
    function show(editing) {
      stopAsking();
      alert('');
      $('twGenChoose').hidden = editing;
      $('twGenFoot').hidden = editing;
      $('twGenEdit').hidden = !editing;
      $('twGenEditFoot').hidden = !editing;
      dialog.querySelector('.ux-dialog-body').scrollTop = 0;
    }
    function stopEditing() {
      if (!state.editing) return;
      state.editing = null;
      heads(TITLE.title, TITLE.sub);
      show(false);
      drawList();
    }
    const changed = () => Boolean(state.editing) && (JSON.stringify(payload()) !== state.editing.was || $('twGenTimesName').value.trim() !== state.editing.name);
    /* Run `then` unless there is something typed to lose: then ask first. */
    function leave(then) {
      if (state.pending) return;
      if (!changed()) { then(); return; }
      ask({ text: WORDS.askLeave, yes: WORDS.yesLeave, no: WORDS.noLeave, then, back: () => $('twGenTimesName') });
    }
    const back = () => leave(() => { stopEditing(); $('twGenTimesList').querySelector('input:checked')?.focus(); });

    const box = list => $(list === 'slot_config' ? 'twGenLectures' : 'twGenLabs');
    function drawRows(list) {
      const rows = state.editing.lists[list];
      const add = el('button', { type: 'button', class: 'gen-link', 'data-gen-add': list }, icon('plus'), WORDS.add[list]);
      add.addEventListener('click', () => addRow(list));
      box(list).replaceChildren(...rows.map((one, index) => editRow(list, one, index + 1)), add, el('p', { class: 'ux-field-error', id: `twGenError-${list}`, hidden: true }));
      $(list === 'slot_config' ? 'twGenLecturesCount' : 'twGenLabsCount').textContent = String(rows.length);
    }
    function editRow(list, one, number) {
      const length = el('span', { class: 'gen-length' }, SC().lengthText(one.start, one.end));
      const field = side => {
        const input = el('input', { type: 'text', inputmode: 'numeric', class: 'gen-time', dir: 'ltr', autocomplete: 'off', spellcheck: 'false', 'data-gen-field': side,
          'aria-label': WORDS[side][list](number), 'aria-describedby': `twGenError-${one.key}` });
        input.value = one[side];
        const set = value => { one[side] = value; length.textContent = SC().lengthText(one.start, one.end); clearRow(list, one); drawEdited(); };
        input.addEventListener('input', () => set(typed(input.value) ?? input.value.trim()));
        input.addEventListener('change', () => { input.value = one[side]; });
        input.addEventListener('keydown', event => {
          const by = { ArrowUp: STEP, ArrowDown: -STEP }[event.key];
          const at = SC().minutes(one[side]);
          if (!by || at === null || at + by < 0 || at + by >= DAY_END) return;
          event.preventDefault();
          input.value = clock(at + by);
          set(input.value);
        });
        return input;
      };
      const bin = el('button', { type: 'button', class: 'btn btn-sm btn-neutral btn-icon gen-remove', 'aria-label': WORDS.remove[list](number), title: WORDS.remove[list](number) }, icon('bin'));
      bin.addEventListener('click', () => removeRow(list, one));
      return el('div', { class: 'gen-row', 'data-gen-row': one.key },
        el('span', { class: 'gen-times', dir: 'ltr' }, field('start'), el('span', { 'aria-hidden': 'true' }, '–'), field('end')), length, bin,
        el('p', { class: 'ux-field-error', id: `twGenError-${one.key}`, hidden: true }));
    }
    function addRow(list) {
      const rows = state.editing.lists[list];
      const last = SC().minutes(rows[rows.length - 1]?.end ?? '');
      const from = rows.length ? (last === null ? null : last + BREAK[list]) : 9 * 60;
      const fits = from !== null && from + LENGTH[list] < DAY_END;
      const one = { key: `t${++serial}`, label: '', start: fits ? clock(from) : '', end: fits ? clock(from + LENGTH[list]) : '', was: '' };
      rows.push(one);
      drawRows(list);
      drawEdited();
      const input = box(list).querySelector(`[data-gen-row="${one.key}"] input`);
      input.focus();
      input.select();
    }
    function removeRow(list, one) {
      const rows = state.editing.lists[list];
      const index = rows.indexOf(one);
      rows.splice(index, 1);
      drawRows(list);
      drawEdited();
      (box(list).querySelectorAll('.gen-remove')[Math.min(index, rows.length - 1)] || box(list).querySelector('[data-gen-add]')).focus();
    }
    function drawLocked() {
      const fixed = LISTS.flatMap(list => state.editing.locked[list]);
      const line = $('twGenLocked');
      line.hidden = !fixed.length;
      const parts = ['online_only', 'policy_only'].flatMap(flag => {
        const slots = spans(fixed.filter(slot => slot[flag]));
        return slots.length ? [' ', `${WORDS.lockedKind[flag]} `, ...slots.flatMap((one, i) => [i ? WORDS.comma : '', ltr(`${clock(one.from)}–${clock(one.to)}`)]), '.'] : [];
      });
      line.lastElementChild.replaceChildren(WORDS.locked, ...parts.filter(Boolean));
    }
    const drawEdited = () => drawDay(Object.fromEntries(LISTS.map(list => [list, [...state.editing.lists[list], ...state.editing.locked[list]]])), $('twGenTimesName').value.trim() || WORDS.newTitle);

    /* Both lists as they are sent, in the order of the day, each row with where it came
       from. A name made of the times follows them; "Lab 1, Lab 2 …" is counted anew. */
    function payload() {
      const { lists, locked } = state.editing;
      const out = { from: {} };
      LISTS.forEach(list => {
        const rows = lists[list].map(one => ({ one, start: one.start, end: one.end, label: one.label === one.was ? '' : one.label })).sort(byTime);
        const numbered = list === 'lab_slot_config' && rows.every(row => !row.label || /^Lab \d+$/.test(row.label));
        const all = [...rows.map((row, index) => ({ ...row, label: numbered ? `Lab ${index + 1}` : row.label })), ...locked[list]].sort(byTime);
        out[list] = all.map(({ one, ...slot }) => slot);
        out.from[list] = all.map(slot => slot.one?.key || '');
      });
      return out;
    }
    /* What is wrong with the rows, as the server says it. */
    function check() {
      const { lists, locked } = state.editing;
      return LISTS.flatMap(list => {
        const seen = new Set(locked[list].map(key));
        return lists[list].flatMap(one => {
          const wrong = (field, message) => ({ list, row: one.key, field, message });
          const [from, to] = [SC().minutes(one.start), SC().minutes(one.end)];
          if (from === null) return [wrong('start', 'must be a time as HH:MM')];
          if (to === null) return [wrong('end', 'must be a time as HH:MM')];
          if (to <= from) return [wrong('end', 'must be after the start')];
          if (seen.has(key(one))) return [wrong('start', 'repeats another column')];
          seen.add(key(one));
          return [];
        });
      });
    }
    function clearRow(list, one) {
      const line = box(list).querySelector(`[data-gen-row="${one.key}"]`);
      line?.querySelectorAll('[aria-invalid]').forEach(input => input.removeAttribute('aria-invalid'));
      const error = line?.querySelector('.ux-field-error');
      if (error) { error.hidden = true; error.textContent = ''; }
    }
    /* Mark the wrong rows and go to the first; true when there is one. */
    function mark(errors) {
      LISTS.forEach(list => state.editing.lists[list].forEach(one => clearRow(list, one)));
      let first = null;
      errors.forEach(error => {
        const line = box(error.list)?.querySelector(`[data-gen-row="${error.row}"]`);
        if (!line) return;
        const input = line.querySelector(`[data-gen-field="${error.field}"]`) || line.querySelector('input');
        input.setAttribute('aria-invalid', 'true');
        const words = line.querySelector('.ux-field-error');
        words.textContent = SC().fieldErrorText(error);
        words.hidden = false;
        first = first || input;
      });
      first?.focus();
      return Boolean(first);
    }
    function nameError(text) {
      const input = $('twGenTimesName');
      const line = $('twGenTimesNameError');
      line.textContent = text;
      line.hidden = !text;
      if (text) { input.setAttribute('aria-invalid', 'true'); input.focus(); } else input.removeAttribute('aria-invalid');
    }
    /* The lists to use or save, or null after saying what is missing. */
    function ready() {
      alert('');
      LISTS.forEach(list => { $(`twGenError-${list}`).hidden = true; });
      if (mark(check())) return null;
      const lists = payload();
      // (The fixed online windows are no lab time: no lab is placed in them.)
      const empty = LISTS.find(list => !state.editing.lists[list].length);
      if (!empty) return lists;
      const line = $(`twGenError-${empty}`);
      line.textContent = WORDS.none[empty];
      line.hidden = false;
      box(empty).querySelector('[data-gen-add]').focus();
      return null;
    }
    const plain = lists => ({ slot_config: lists.slot_config.map(slot => ({ ...slot, label: slot.label || `${slot.start}-${slot.end}` })),
      lab_slot_config: lists.lab_slot_config.map(slot => ({ ...slot, label: slot.label || `${slot.start}-${slot.end}` })) });
    function choose(one) {
      state.chosen = one;
      state.touched = true;
      stopEditing();
      $('twGenTimesList').querySelector('input:checked')?.focus();
    }
    /* Into the draft without a name: kept in the list until the page is left. */
    function useOnce() {
      if (state.pending) return;
      const lists = ready();
      if (!lists) return;
      state.draft = plain(lists);
      choose(choices().find(one => signature(one.lists) === signature(state.draft)).key);
    }
    async function save() {
      if (state.pending || !state.editing) return;
      stopAsking();
      const mine = state.editing;
      const name = $('twGenTimesName').value.trim().replace(/\s+/g, ' ');
      nameError('');
      const lists = ready();
      if (!lists) return;
      if (!name) { nameError(WORDS.name); return; }
      let refusal = null;
      state.pending = true;
      // What is typed now would be in no list: nothing can be, until the answer is there.
      // (The keyboard waits in the dialog: from outside it, Escape would close the window.)
      const held = document.activeElement;
      dialog.querySelector('.ux-dialog-body').focus({ preventScroll: true });
      $('twGenEdit').setAttribute('aria-busy', 'true');
      $('twGenEdit').toggleAttribute('inert', true);
      ['twGenTimesSave', 'twGenTimesOnce'].forEach(id => $(id).setAttribute('aria-disabled', 'true'));
      const { saved } = mine;
      const answer = await page.write(saved ? `/ops/tw/slot-templates/${saved.id}/update/` : '/ops/tw/slot-templates/create/',
        { name, slots: lists.slot_config, lab_slots: lists.lab_slot_config, ...(saved ? { revision: saved.revision } : {}) }, error => { refusal = error || {}; });
      state.pending = false;
      $('twGenEdit').removeAttribute('aria-busy');
      $('twGenEdit').removeAttribute('inert');
      ['twGenTimesSave', 'twGenTimesOnce'].forEach(id => $(id).removeAttribute('aria-disabled'));
      if (answer?.template) {
        const { template } = answer;
        // Shown at once; then the whole list is read again, others may have saved too.
        state.saved = [...(state.saved || []).filter(one => one.id !== template.id), template];
        tell(WORDS.saved(isolate(template.name)));
        if (state.editing === mine) choose(`saved-${template.id}`);
        load();
        return;
      }
      if (state.editing !== mine) return;
      held?.focus?.();
      const code = refusal?.code;
      if (code === 'NAME_TAKEN') nameError(WORDS.taken);
      else if (code === 'NAME_TOO_LONG') nameError(WORDS.long);
      else if (code === 'VALIDATION_NAME') nameError(WORDS.name);
      else if (code === 'VALIDATION_SLOTS' && mark((refusal.details?.errors || []).map(error => ({ ...error, row: lists.from[error.list]?.[error.index] })))) return;
      else if (['TEMPLATE_CHANGED', 'TEMPLATE_NOT_FOUND', 'NOT_YOURS'].includes(code)) {
        // What was typed stays: it can be saved as a list of its own.
        mine.saved = null;
        heads(WORDS.newTitle, '');
        alert({ TEMPLATE_CHANGED: WORDS.changed, TEMPLATE_NOT_FOUND: WORDS.gone, NOT_YOURS: WORDS.notYours }[code]);
        $('twGenTimesName').focus();
        $('twGenTimesName').select();
        load();
      } else alert(code === 'TOO_MANY_SAVED' ? WORDS.full : refusalText(refusal) || WORDS.notSaved);
    }

    $('twGenTimesList').addEventListener('change', event => {
      if (event.target.name !== 'twGenTimes') return;
      state.chosen = event.target.value;
      state.touched = true;
      stopAsking();
      drawChosen();
    });
    $('twGenTimesNew').addEventListener('click', () => { stopAsking(); startEditing(null); });
    $('twGenTimesEdit').addEventListener('click', () => { if (chosen().saved) startEditing(chosen().saved); });
    $('twGenTimesDelete').addEventListener('click', askDelete);
    $('twGenTimesBack').addEventListener('click', back);
    $('twGenTimesOnce').addEventListener('click', useOnce);
    $('twGenTimesName').addEventListener('input', () => { nameError(''); drawEdited(); });
    // Escape leaves a question first, then the editor; only then the dialog. By its key, too:
    // a browser may close a dialog at the next Escape although the page stopped the first.
    const stepBack = event => {
      if ($('twGenAsk').hidden && !state.editing) return;
      event.preventDefault();
      if (!$('twGenAsk').hidden) $('twGenAsk').lastElementChild.click(); else back();
    };
    dialog.addEventListener('cancel', stepBack);
    dialog.addEventListener('keydown', event => { if (event.key === 'Escape' && !event.isComposing) stepBack(event); });

    return {
      /* The dialog opens: own = the open timetable's columns, or null. */
      open(own) {
        stopEditing();
        show(false);
        const lists = own ? complete(own) : null;
        state.own = lists && signature(lists) !== signature(defaults()) ? lists : null;
        state.touched = false;
        state.onlyDefault = false;
        state.before = '';
        state.chosen = first();
        load();
      },
      /* The new engine builds on its own grid: the default times only. What was chosen
         comes back with the other engine. `text` says so. */
      onlyDefault(on, text) {
        if (state.onlyDefault === on) return;
        state.onlyDefault = on;
        if (on) { state.before = state.chosen; state.chosen = 'default'; } else { state.chosen = state.before || 'default'; state.before = ''; }
        stopAsking();
        drawList();
        tell(text);
      },
      /* What goes with the request: nothing for the default times. */
      values: () => (state.chosen === 'default' ? null : { slot_config: chosen().lists.slot_config, lab_slot_config: chosen().lists.lab_slot_config }),
      name: () => chosen().name,
      editing: () => Boolean(state.editing),
      save, leave,
    };
  }

  window.TimetableGenerateTimes = { start, refusalText, withDefaultFlagged, typed, lanes };
})();
