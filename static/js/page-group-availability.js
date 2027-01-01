/* Group availability (core/templates/core/group_availability.html): when the students of a group are
   free. Their numbers are pasted; the server says how many of them are busy in every period of the
   week, in three grids: lectures, labs, and the whole day in steps of ten minutes.

   Only a registered timetable counts. Who has none, and who has classes without a time, is named
   beside the grid: these students may be busy at more times than it shows. */
(() => {
  'use strict';

  const cfg = window.groupAvailabilityConfig;
  const IS_AR = document.documentElement.lang === 'ar';
  const say = (en, ar) => (IS_AR ? ar : en);
  const $ = id => document.getElementById(id);
  const number = value => Math.max(0, Number(value) || 0);

  const PANELS = { lecture: 'gaPanelLecture', lab: 'gaPanelLab', timeline: 'gaPanelTimeline' };
  const TABS = [...document.querySelectorAll('.ga-tabs [role="tab"]')];
  const DAYS = {
    SUN: [say('Sun', 'الأحد'), say('Sunday', 'الأحد')],
    MON: [say('Mon', 'الإثنين'), say('Monday', 'الإثنين')],
    TUE: [say('Tue', 'الثلاثاء'), say('Tuesday', 'الثلاثاء')],
    WED: [say('Wed', 'الأربعاء'), say('Wednesday', 'الأربعاء')],
    THU: [say('Thu', 'الخميس'), say('Thursday', 'الخميس')],
  };
  const T = {
    start: say('Paste student IDs to see when they are all free', 'ألصق أرقام الطلاب لترى متى يكونون متاحين جميعًا'),
    changed: say('The IDs have changed. Show the availability again.', 'تغيّرت الأرقام. اعرض الأوقات المتاحة من جديد.'),
    computing: say('Reading the timetables…', 'جارٍ قراءة الجداول…'),
    nobody: say('None of these students has a registered timetable', 'لا جدول مسجلًا لأي من هؤلاء الطلاب'),
    noIds: say('Enter at least one student ID.', 'أدخل رقم طالب واحد على الأقل.'),
    failed: say('The timetables could not be read.', 'تعذّرت قراءة الجداول.'),
    noAnswer: say('The server did not answer. Check the connection and try again.', 'لم يستجب الخادم. تحقق من الاتصال وحاول مرة أخرى.'),
    tooMany: say('Too many requests. Wait a moment and try again.', 'طلبات كثيرة. انتظر قليلاً ثم حاول.'),
    exported: say('Exported', 'تم التصدير'),
    exportFailed: say('The export did not work.', 'تعذّر التصدير.'),
  };
  const EXPORT = $('gaExport').querySelector('span'), EXPORT_WORDS = EXPORT.textContent;

  const state = {
    result: null,    // the answer that is on the page: for the numbers that stand in the field
    times: {},       // of each grid, what can be chosen in it
    grid: 'lecture',
    chosen: null,    // {at, opener}: the time that is open beside the grid
    ask: null,       // the request for the timetables that is on its way, and the one for the file
    file: null,
  };

  const ofAll = (n, all) => say(`${n} of ${all}`, `${n} من ${all}`);
  const clock = (start, end) => safeHtml`<bdi dir="ltr">${end ? `${start}–${end}` : start}</bdi>`;

  // ── the numbers ───────────────────────────────────────────────
  /* Every run of digits is a number, whatever stands between two of them. */
  const idsOf = text => [...new Set(foldSearch(text).match(/\d+/g) || [])];

  function countIds() {
    const n = idsOf($('gaIds').value).length, most = cfg.maxStudents, over = n > most;
    $('gaCountHint').textContent = n || '';
    $('gaLimit').textContent = over ? say(`Only the first ${most} are used.`, `تُستخدم أول ${most} رقم فقط.`) : '';
    $('gaLimit').hidden = !over;
  }

  function status(words, bad = false) {
    $('gaStatus').textContent = words;
    $('gaStatus').classList.toggle('is-bad', bad);
    $('gaIds').setAttribute('aria-invalid', String(bad && words === T.noIds));
  }

  // ── nothing to show ───────────────────────────────────────────
  function inPlace(words, reading = false) {
    $('gaEmptySaid').innerHTML = reading ? safeHtml`<span class="ux-loading">${words}</span>` : safeHtml`${words}`;
    $('gaEmpty').hidden = !words;
  }

  /* The answer goes, and everything that was drawn from it. */
  function forget(words, reading) {
    close({ focus: false });
    state.result = null;
    state.times = {};
    for (const id of [...Object.values(PANELS), 'gaPeople', 'gaCaution', 'gaFlags', 'gaBands', 'gaBestTimes']) $(id).textContent = '';
    for (const id of ['gaPeople', 'gaLegend', 'gaSummary']) $(id).hidden = true;
    inPlace(words, reading);
    drawExport();
  }

  /* What is on its way is for nobody any more. */
  function stop() {
    state.ask?.abort();
    state.file?.abort();
    state.ask = state.file = null;
    $('gaCompute').disabled = false;
    drawExport();
  }

  // ── what can be chosen ────────────────────────────────────────
  /* Each period of a grid; of the whole day, the periods on end in which the same people are busy. */
  function timesOf(name) {
    const { weekdays, grids, resolved_count: all } = state.result, { slots, cells } = grids[name], times = [];
    for (const day of weekdays) {
      let last = null;
      slots.forEach((slot, row) => {
        const cell = cells[day][row], busy = number(cell.busy_count);
        const who = `${busy}: ${[...new Set(cell.occupants.map(one => one.student_id))].sort()}`;
        if (name === 'timeline' && last?.who === who) {
          last.end = slot.end;
          last.cells.push(cell);
        } else {
          last = { day, start: slot.start, end: slot.end, row, busy, free: all - busy, who, cells: [cell] };
          times.push(last);
        }
      });
    }
    return times;
  }

  /* Six shades: from almost nobody to, in one of its own, everybody. The most of each. */
  const shades = all => [...[0.25, 0.45, 0.67, 0.85].map(share => Math.floor(all * share)), all - 1, all];
  const shadeOf = (free, all) => shades(all).findIndex(most => free <= most);

  // ── drawn ─────────────────────────────────────────────────────
  /* The rows of a list; of a long one the first few, and a way to the others. */
  function list(rows, first) {
    const more = rows.length - first;
    return safeHtml`<ul class="ga-list">${rows.map((row, i) => safeHtml`<li class="${i >= first ? 'ga-rest' : ''}">${row}</li>`)}</ul>${more > 0
      && safeHtml`<button type="button" class="btn btn-sm btn-link" data-ga-more="1">${say(`${more} more`, `المزيد: ${more}`)}</button>`}`;
  }

  const nameOf = id => state.result.students.find(one => one.student_id === id)?.name || '';
  const personRow = (id, name = nameOf(id)) => safeHtml`<bdi class="ga-id" dir="ltr">${id}</bdi>${name && safeHtml`<bdi>${name}</bdi>`}`;
  const narrow = () => Boolean(window.matchMedia?.('(max-width: 1024px)').matches);

  function draw() {
    const { result } = state, all = number(result.resolved_count);
    const counted = result.students.filter(one => number(one.meeting_count) > 0);
    status(say(`Timetables found: ${ofAll(all, number(result.requested_count))}`, `الجداول الموجودة: ${ofAll(all, number(result.requested_count))}`));
    $('gaPeople').innerHTML = list(counted.map(one => personRow(one.student_id, one.name)), narrow() ? 4 : 12);
    $('gaPeople').hidden = !counted.length;
    drawUncounted(all);
    inPlace(all ? '' : T.nobody);
    if (all) {
      for (const name of Object.keys(PANELS)) {
        state.times[name] = timesOf(name);
        $(PANELS[name]).innerHTML = gridHtml(name, all);
      }
      const tops = shades(all);
      $('gaBands').innerHTML = safeHtml`${tops.map((to, i) => {
        const from = i ? tops[i - 1] + 1 : 0;
        return from <= to && safeHtml`<span><i data-shade="${i}"></i>${from === to ? to : safeHtml`<bdi dir="ltr">${from}–${to}</bdi>`}</span>`;
      })}`;
    }
    $('gaLegend').hidden = $('gaBest').hidden = !all;
    $('gaSummary').hidden = !all && !$('gaFlags').childElementCount;
    if (all) drawBest();
    drawExport();
    // Without room for all of it at once, what was asked for comes into view.
    if (narrow()) $('gaLine').scrollIntoView?.({ block: 'start' });
  }

  function gridHtml(name, all) {
    const { weekdays, grids, requested_count: asked } = state.result, { slots } = grids[name], times = state.times[name];
    const at = (day, row) => times.findLastIndex(time => time.day === day && time.row <= row);
    const caption = {
      lecture: say('Lectures, 75 minutes', 'المحاضرات، 75 دقيقة'),
      lab: say('Labs, 100 minutes', 'المعامل، 100 دقيقة'),
      timeline: say('The whole day, in steps of 10 minutes', 'اليوم كاملًا، كل 10 دقائق'),
    }[name];
    return safeHtml`<table class="ga-grid" data-grid="${name}">
      <caption class="visually-hidden">${caption}. ${say(`Free students, of ${all} registered timetables. Asked for: ${asked}.`, `الطلاب المتاحون. الجداول المسجلة: ${all}. المطلوب: ${asked}.`)}</caption>
      <thead><tr><th scope="col"><span class="visually-hidden">${say('Time', 'الوقت')}</span></th>${weekdays.map(day => safeHtml`<th scope="col">${DAYS[day][0]}</th>`)}</tr></thead>
      <tbody>${slots.map((slot, row) => safeHtml`<tr>
        <th scope="row" class="${/:[03]0$/.test(slot.start) || name !== 'timeline' ? '' : 'ga-between'}"><bdi dir="ltr">${slot.start}<span class="visually-hidden">–${slot.end}</span></bdi></th>
        ${weekdays.map(day => {
          const index = at(day, row), time = times[index], first = time.row === row, last = time.row + time.cells.length - 1 === row;
          return safeHtml`<td class="ga-cell ${first ? 'is-first' : ''} ${last ? 'is-last' : ''}"><button type="button" class="ga-cell-button" data-at="${index}" data-shade="${shadeOf(time.free, all)}" tabindex="${row || day !== weekdays[0] ? -1 : 0}" aria-controls="gaDetail" aria-expanded="false" aria-label="${DAYS[day][1]} ${slot.start}–${slot.end}. ${say(`${time.free} free, ${time.busy} busy among ${all} registered schedules.`, `متاحون: ${time.free}، مشغولون: ${time.busy}، الجداول المسجلة: ${all}.`)}">${first ? time.free : ''}</button></td>`;
        })}
      </tr>`)}</tbody></table>`;
  }

  /* The most students first; of the whole day, then the longest. Six of them. */
  function drawBest() {
    const all = number(state.result.resolved_count), times = state.times[state.grid];
    const whole = state.grid === 'timeline', best = [...times.keys()]
      .sort((a, b) => times[b].free - times[a].free || times[b].cells.length - times[a].cells.length).slice(0, 6);
    $('gaBestTimes').innerHTML = safeHtml`${best.map(at => {
      const { day, start, end, free } = times[at];
      return safeHtml`<li><button type="button" data-at="${at}" aria-controls="gaDetail" aria-expanded="false"><span>${DAYS[day][0]} ${clock(start, whole && end)}</span><span class="ga-of"><b>${free}</b> ${say('of', 'من')} ${all}</span></button></li>`;
    })}`;
    const { slots, free_for_resolved_count: everybody } = state.result.grids[state.grid];
    // Who is not counted, or only in part, may be busy then: "everyone" would be too much.
    const they = state.result.coverage_complete ? say('everyone is', 'الجميع') : say('all who are counted are', 'كل المحسوبين');
    $('gaAllFreeName').textContent = whole ? say(`Steps of 10 minutes when ${they} free`, `فترات من 10 دقائق يتاح فيها ${they}`) : say(`Times when ${they} free`, `أوقات يتاح فيها ${they}`);
    $('gaAllFree').textContent = ofAll(number(everybody), slots.length * state.result.weekdays.length);
  }

  /* Who is not in the numbers of the grid, or not with every class: in one line above it, and by name
     beside it. */
  function drawUncounted(all) {
    const { result } = state, missing = number(result.unresolved_count), partly = number(result.partial_schedule_count), asked = number(result.requested_count);
    const facts = [missing && `${say('Not counted', 'غير محسوبين')}: ${ofAll(missing, asked)}.`, partly && `${say('Counted in part', 'محسوبون جزئيًا')}: ${ofAll(partly, asked)}.`].filter(Boolean);
    const so = missing ? say('These students may be busy at any of these times.', 'قد يكون هؤلاء الطلاب مشغولين في أي من هذه الأوقات.')
      : say('These students may be busy at more times than shown.', 'قد يكون هؤلاء الطلاب مشغولين في أوقات أكثر مما يظهر.');
    $('gaCaution').innerHTML = safeHtml`${all > 0 && facts.length > 0 && safeHtml`<p class="ga-caution">${facts.join(' ')} ${so}</p>`}`;
    const part = (title, people, rows, note = '') => people?.length > 0 && safeHtml`<section class="side-sec"><h2 class="side-h">${title}<span class="n">${people.length}</span></h2>${note && safeHtml`<p>${note}</p>`}${list(rows, 8)}</section>`;
    // An advisor's answer has words of its own for the numbers that are not among their students.
    $('gaFlags').innerHTML = safeHtml`${[
      part(result.not_found_label || say('Not found', 'غير موجودين'), result.not_found, (result.not_found || []).map(id => personRow(id, ''))),
      part(say('No timetable found', 'بلا جدول'), result.no_schedule, (result.no_schedule || []).map(id => personRow(id))),
      part(say('Classes without a time', 'شعب بلا وقت'), result.partial_schedule, (result.partial_schedule || []).map(id => personRow(id)), say('Their other classes are counted.', 'شعبهم الأخرى محسوبة.')),
    ]}`;
  }

  // ── one time, and who is busy then ────────────────────────────
  const openersOf = at => document.querySelectorAll(`#${PANELS[state.grid]} [data-at="${at}"], #gaBestTimes [data-at="${at}"]`);

  /* `opener`: what has been pressed, and gets the keyboard back; `keyboard`: it was not a pointer. */
  function open(opener, keyboard) {
    const at = Number(opener.dataset.at), time = state.times[state.grid][at], inGrid = opener.matches('.ga-cell-button');
    close({ focus: false });
    state.chosen = { at, opener };
    for (const one of openersOf(at)) {
      one.setAttribute('aria-expanded', 'true');
      one.closest('.ga-cell, li').classList.add('is-chosen');
    }
    $('gaDetailTitle').innerHTML = safeHtml`${DAYS[time.day][1]} ${clock(time.start, time.end)}`;
    $('gaDetailBody').innerHTML = detailHtml(time);
    $('gaDetail').hidden = false;
    $('gaDetail').scrollTop = 0;
    // In sight, also over the sheet that a narrow window has at its foot.
    (inGrid ? opener : document.querySelector(`#${PANELS[state.grid]} [data-at="${at}"]`)).scrollIntoView?.({ block: 'nearest' });
    if (keyboard) $('gaDetailClose').focus();
  }

  function detailHtml(time) {
    const all = number(state.result.resolved_count), busy = new Map();
    for (const one of time.cells.flatMap(cell => cell.occupants)) {
      const classes = busy.get(one.student_id) || busy.set(one.student_id, new Set()).get(one.student_id);
      classes.add([one.course_code || say('Course not known', 'المقرر غير معروف'), one.section].filter(Boolean).join(' · '));
    }
    const left = Math.max(0, ...time.cells.map(cell => number(cell.occupants_truncated)));
    return safeHtml`<p>${say('Free', 'متاحون')}: ${ofAll(time.free, all)}</p>${time.busy > 0 && safeHtml`<h3 class="side-h">${say('Busy', 'مشغولون')}<span class="n">${time.busy}</span></h3>
      <ul class="ga-busy">${[...busy].map(([id, classes]) => safeHtml`<li><span class="ga-who">${nameOf(id) && safeHtml`<bdi>${nameOf(id)}</bdi>`}<bdi class="ga-id" dir="ltr">${id}</bdi></span><span class="ga-with">${[...classes].map(one => safeHtml`<bdi dir="ltr">${one}</bdi>`)}</span></li>`)}</ul>${left > 0
      && safeHtml`<p>${say(`Not listed: ${left}`, `غير مدرجين: ${left}`)}</p>`}`}`;
  }

  function close({ focus = true } = {}) {
    if (!state.chosen) return;
    const { at, opener } = state.chosen;
    state.chosen = null;
    for (const one of openersOf(at)) {
      one.setAttribute('aria-expanded', 'false');
      one.closest('.ga-cell, li').classList.remove('is-chosen');
    }
    $('gaDetail').hidden = true;
    if (focus && opener.isConnected) opener.focus();
  }

  // ── asked for ─────────────────────────────────────────────────
  const post = (url, ids, signal) => fetch(url, {
    method: 'POST', headers: csrfHeaders({ 'Content-Type': 'application/json' }), body: JSON.stringify({ student_ids: ids }), signal,
  });
  /* Why it did not work: what the server says, or that it was asked too often, or did not answer. */
  const refusalOf = async response => (response.status === 429 ? T.tooMany : (await response.json().catch(() => null))?.error);
  const silent = error => error instanceof TypeError && T.noAnswer;

  async function compute() {
    const ids = idsOf($('gaIds').value);
    stop();
    forget(ids.length ? T.computing : T.start, ids.length > 0);
    status(ids.length ? '' : T.noIds, !ids.length);
    if (!ids.length) { $('gaIds').focus(); return; }
    const mine = state.ask = new AbortController();
    $('gaCompute').disabled = true;
    let answer = null, refusal = '';
    try {
      const response = await post(cfg.computeUrl, ids, mine.signal);
      if (response.ok) answer = await response.json(); else refusal = await refusalOf(response);
    } catch (error) {
      refusal = silent(error);
    }
    if (state.ask !== mine) return;   // put away, or asked again since
    stop();
    if (answer) {
      state.result = answer;
      draw();
    } else {
      forget(T.start);
      status(refusal || T.failed, true);
    }
  }

  // ── the file with every grid ──────────────────────────────────
  function drawExport() {
    $('gaExport').disabled = !state.result || Boolean(state.file);
    $('gaExport').setAttribute('aria-busy', String(Boolean(state.file)));
    EXPORT.textContent = state.file ? say('Exporting…', 'جارٍ التصدير…') : EXPORT_WORDS;
  }

  /* The name the server gives it, without what no file name may hold. */
  function fileName(header) {
    const { academic_year: year, term } = state.result;
    let name = /filename="?([^";]+)"?/i.exec(header || '')?.[1];
    try {
      name = decodeURIComponent(/filename\*=UTF-8''([^;]+)/i.exec(header || '')?.[1] || '') || name;
    } catch { /* not written as it should be: the plain one will do */ }
    return (name || `group_availability_${year}_T${term}.xlsx`).replace(/[\\/:*?"<>|]/g, '_');
  }

  async function exportGrids() {
    const mine = state.file = new AbortController();
    drawExport();
    let content = null, refusal = '';
    try {
      const response = await post(cfg.exportUrl, state.result.students.map(one => one.student_id), mine.signal);
      if (response.ok) content = await response.blob(); else refusal = await refusalOf(response);
      if (content && state.file === mine) {
        const link = document.createElement('a'), url = URL.createObjectURL(content);
        link.href = url;
        link.download = fileName(response.headers.get('Content-Disposition'));
        link.click();
        setTimeout(() => URL.revokeObjectURL(url), 1000);
        notify.success(T.exported);
      }
    } catch (error) {
      refusal = silent(error);
    }
    if (state.file !== mine) return;
    state.file = null;
    drawExport();
    if (!content) notify.error(refusal || T.exportFailed);
  }

  // ── pressed and typed ─────────────────────────────────────────
  function show(tab) {
    close({ focus: false });
    state.grid = tab.dataset.grid;
    for (const one of TABS) {
      one.setAttribute('aria-selected', String(one === tab));
      one.tabIndex = one === tab ? 0 : -1;
      $(PANELS[one.dataset.grid]).hidden = one !== tab;
    }
    if (state.times[state.grid]) drawBest();
  }

  $('gaCompute').addEventListener('click', compute);
  $('gaExport').addEventListener('click', exportGrids);
  $('gaClear').addEventListener('click', () => {
    $('gaIds').value = '';
    stop();
    forget(T.start);
    status('');
    countIds();
    $('gaIds').focus();
  });
  $('gaIds').addEventListener('input', () => {
    const old = state.result || state.ask;
    stop();
    if (old) forget(T.changed);
    if (!idsOf($('gaIds').value).length) inPlace(T.start);
    status('');
    countIds();
  });

  for (const tab of TABS) tab.addEventListener('click', () => show(tab));
  document.querySelector('.ga-tabs').addEventListener('keydown', event => {
    const now = TABS.indexOf(event.target), onward = { ArrowRight: IS_AR ? -1 : 1, ArrowLeft: IS_AR ? 1 : -1 }[event.key];
    const to = onward ? (now + onward + TABS.length) % TABS.length : { Home: 0, End: TABS.length - 1 }[event.key];
    if (to === undefined) return;
    event.preventDefault();
    show(TABS[to]);
    TABS[to].focus();
  });

  for (const place of [document.querySelector('.ga-main'), $('gaBestTimes')]) {
    place.addEventListener('click', event => {
      const opener = event.target.closest('[data-at]');
      if (!opener) return;
      if (state.chosen?.at === Number(opener.dataset.at)) close(); else open(opener, event.detail === 0);
    });
  }
  /* One stop of the Tab key for a whole grid: the arrows go from period to period. */
  document.querySelector('.ga-main').addEventListener('keydown', event => {
    const cell = event.target.closest('.ga-cell');
    if (!cell) return;
    const row = cell.parentElement, side = { ArrowRight: IS_AR ? -1 : 1, ArrowLeft: IS_AR ? 1 : -1 }[event.key];
    const up = { ArrowUp: row.previousElementSibling, ArrowDown: row.nextElementSibling }[event.key];
    const to = side ? row.cells[cell.cellIndex + side] : up?.cells[cell.cellIndex];
    if (side || event.key === 'ArrowUp' || event.key === 'ArrowDown') event.preventDefault();
    to?.querySelector('.ga-cell-button')?.focus();
  });
  document.querySelector('.ga-main').addEventListener('focusin', event => {
    const button = event.target.closest('.ga-cell-button');
    if (!button) return;
    button.closest('table').querySelector('[tabindex="0"]').tabIndex = -1;
    button.tabIndex = 0;
  });

  $('gaDetailClose').addEventListener('click', () => close());
  document.addEventListener('keydown', event => {
    if (event.key !== 'Escape' || event.defaultPrevented || !state.chosen) return;
    event.preventDefault();
    close();
  });
  document.querySelector('.ga-page').addEventListener('click', event => {
    const more = event.target.closest('[data-ga-more]');
    if (!more) return;
    const rows = more.previousElementSibling, next = rows.querySelector('.ga-rest');
    for (const row of rows.querySelectorAll('.ga-rest')) row.classList.remove('ga-rest');
    more.remove();
    // The button is gone: the keyboard goes on with the first row that came.
    next.tabIndex = -1;
    next.focus({ preventScroll: true });
  });

  /* On a phone the bar of the page stays in sight, as high as its title makes it. */
  new ResizeObserver(([bar]) => {
    document.querySelector('.ga-page').style.setProperty('--ga-bar', `${Math.round(bar.target.offsetHeight)}px`);
  }).observe(document.querySelector('.page-header'));

  forget(T.start);
  countIds();
})();
