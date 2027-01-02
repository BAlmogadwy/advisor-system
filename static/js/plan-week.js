/* plan-week.js — one student's week, drawn the same on every page that shows it, and the small
 * parts those pages share: the icons, the colour of a course, the words for a class time.
 *
 * What the week looks like is plan-week.css. A page loads the two with partials/week_files.html,
 * and a script of its own that draws a week is deferred, so that it runs after this one.
 *
 * A week the server puts in the page (partials/week.html) is drawn from here, and the page needs
 * no script for it. A page whose week changes while it is open calls render().
 *   PlanWeek.render(host, classes, options)   draws a week in place of what `host` holds
 *   PlanWeek.draw(root)                       draws the weeks the server put in `root`
 *   PlanWeek.key(said, language, classes)     -> nodes, what each mark means: {new: "added", …}
 *   PlanWeek.swatch(hue)                      -> the colour of a course, beside its name
 *   PlanWeek.icon(name, size, weight)         -> <svg>
 *   PlanWeek.ltr(text)                        -> <bdi dir="ltr">, for a code, a label or a time
 *   PlanWeek.when(meetings, language)         -> nodes: "Mon, Wed 10:30–11:45 · Thu 10:45–12:25"
 *   PlanWeek.clashes(classes)                 -> [[code, code], …], each pair once
 *   PlanWeek.opens(classes)                   -> when the first of them on campus starts, in minutes
 *   PlanWeek.saysEnds(root)                   -> whether each class that changes says when it ends
 * All nodes are built with createElement; nothing here writes HTML text.
 *
 * Where a server's week has a key, the words stand in the frame: data-marks='{"new": "added", …}'
 * on its .wk-lg. The key is drawn with the week, after the title there.
 *
 * A class is {code, name, section, room, day, start, end, online, hue, kind, key}.
 *   hue    1 to 10, the colour of its course; without one it is grey
 *   name   shown where a class has the height and the width for it, like its room
 *   room   where a page gives it, it is shown
 *   key    tells its course from another of the same code; without one, the code does
 *   kind   what the timetable does to its course: "new", "chg" (another section than the student
 *          has), "same" (it could change and did not) or "own" (it stays as the student has it).
 *          Without one there is nothing to say of it. "alt" is no class but a section the course
 *          could have: drawn dashed, and neither counted nor read out.
 * Options: language ("en" | "ar"); size ("mini": a code and a section to a class, no line under
 * the days); own (the words for kind "own", which differ for a registration and a forecast);
 * press (item => null, or {label, …attributes} of the button that the class then is); opens (the
 * earliest start, in minutes, of the weeks this one is compared with).
 *
 * A week starts at the hour of its first class on campus. Weeks that are looked at side by side, or
 * one after the other in the same place, start together: each is told when the earliest of them
 * opens, or the same hour would stand at another height in each. A server's week says it in
 * data-opens.
 *
 * The drawn week is for the eye: rows of five minutes, one column a day. A screen reader gets
 * the same classes as a list in day order, because a grid of boxes has no reading order. Where
 * classes can be pressed they are that list themselves, and each says its day and its time.
 *
 * An online class has its own row under the days. It is held in the evening more often than not,
 * and drawing it to scale would push the campus day into the top half of the page. Whether a
 * class is online is a fact the server sends; it is never guessed here from the hour.
 */
(function (global) {
  'use strict';

  const SVG = 'http://www.w3.org/2000/svg';
  const STEP = 5;
  const OPEN = 8 * 60; // only where nothing is on campus
  const CLOSE = 15 * 60;
  const WEEKDAYS = ['SUN', 'MON', 'TUE', 'WED', 'THU'];
  const DAYS = WEEKDAYS.concat(['FRI', 'SAT']);

  const PATHS = {
    plus: 'M12 5v14M5 12h14',
    minus: 'M5 12h14',
    x: 'M6 6l12 12M18 6L6 18',
    check: 'M5 12.5l4.5 4.5L19 7.5',
    swap: 'M7 7h12l-3-3M17 17H5l3 3',
    down: 'M6 9l6 6 6-6',
    next: 'M9 6l6 6-6 6',
    lock: 'M6 11h12v9H6zM8.5 11V8a3.5 3.5 0 0 1 7 0v3',
    cap: 'M2 10l10-5 10 5-10 5zM6 12v5c0 1 2.7 2.5 6 2.5s6-1.5 6-2.5v-5',
    copy: 'M9 9h11v11H9zM5 15H4V4h11v1',
    info: 'M12 21a9 9 0 1 0 0-18 9 9 0 0 0 0 18zM12 11v5M12 8h.01',
    warn: 'M12 4l9 16H3zM12 10v4M12 17h.01',
    send: 'M21 3L10 14M21 3l-7 18-4-7-7-4z',
    msg: 'M21 15a3 3 0 0 1-3 3H8l-4 3V6a3 3 0 0 1 3-3h11a3 3 0 0 1 3 3z',
    clock: 'M12 21a9 9 0 1 0 0-18 9 9 0 0 0 0 18zM12 7v5l3 2',
  };

  /* The sign of each kind: in the class, and with its words in the key. */
  const SIGN = { new: 'plus', chg: 'swap', same: 'check', own: 'lock' };

  const TEXT = {
    en: {
      short: { SUN: 'Sun', MON: 'Mon', TUE: 'Tue', WED: 'Wed', THU: 'Thu', FRI: 'Fri', SAT: 'Sat' },
      long: { SUN: 'Sunday', MON: 'Monday', TUE: 'Tuesday', WED: 'Wednesday', THU: 'Thursday', FRI: 'Friday', SAT: 'Saturday' },
      comma: ', ',
      said: { new: 'new', chg: 'another section', same: 'registered section', own: 'registered' },
      online: 'Online',
      section: 'section',
      room: 'room',
      overlap: 'overlaps another class',
      free: 'Free',
      onlineOnly: 'Online only',
      ends: 'ends',
      list: 'Classes by day',
    },
    ar: {
      short: { SUN: 'الأحد', MON: 'الاثنين', TUE: 'الثلاثاء', WED: 'الأربعاء', THU: 'الخميس', FRI: 'الجمعة', SAT: 'السبت' },
      long: { SUN: 'الأحد', MON: 'الاثنين', TUE: 'الثلاثاء', WED: 'الأربعاء', THU: 'الخميس', FRI: 'الجمعة', SAT: 'السبت' },
      comma: '، ',
      said: { new: 'جديد', chg: 'تغيّرت شعبته', same: 'الشعبة المسجّلة', own: 'مسجّل' },
      online: 'عن بُعد',
      section: 'شعبة',
      room: 'قاعة',
      overlap: 'تتداخل مع محاضرة أخرى',
      free: 'فارغ',
      onlineOnly: 'عن بُعد فقط',
      ends: 'تنتهي',
      list: 'المحاضرات حسب اليوم',
    },
  };

  function textFor(language) {
    return String(language || '').toLowerCase().startsWith('ar') ? TEXT.ar : TEXT.en;
  }

  /* An element with a class and its children. A missing child is no child. */
  function el(tag, className, ...children) {
    const node = document.createElement(tag);
    if (className) node.className = className;
    node.append(...children.flat(Infinity).filter((child) => child !== null && child !== undefined && child !== false && child !== ''));
    return node;
  }

  function icon(name, size, weight) {
    const svg = document.createElementNS(SVG, 'svg');
    const set = { viewBox: '0 0 24 24', width: size || 16, height: size || 16, fill: 'none', stroke: 'currentColor', 'stroke-width': weight || 2, 'stroke-linecap': 'round', 'stroke-linejoin': 'round', 'aria-hidden': 'true' };
    for (const [name_, value] of Object.entries(set)) svg.setAttribute(name_, String(value));
    const path = document.createElementNS(SVG, 'path');
    path.setAttribute('d', PATHS[name] || '');
    svg.append(path);
    return svg;
  }

  function isolate(...children) {
    const node = el('bdi', '', children);
    node.dir = 'ltr';
    return node;
  }
  const ltr = (text) => isolate(String(text));

  /* A course code in its two parts, its letters and its number. */
  const parts = (code) => /^(\D+)(\d.*)$/.exec(String(code))?.slice(1) || [String(code)];
  /* The code of a class: where that has half a day, the number may go under the letters. */
  const inParts = (code) => isolate(parts(code).flatMap((part, i) => (i ? [el('wbr'), part] : [part])));

  /* A part that shows what something else says. */
  function silent(node) {
    node.setAttribute('aria-hidden', 'true');
    return node;
  }

  function swatch(hue) {
    const node = silent(el('i', 'wk-sw'));
    if (hue) node.dataset.hue = String(hue);
    return node;
  }

  function mark(kind, size) {
    if (kind === 'alt') return silent(el('i', 'wk-dash'));
    return SIGN[kind] ? icon(SIGN[kind], size, kind === 'own' ? 2 : 2.2) : null;
  }

  /* What the signs of these classes mean, in the order the words are given. A kind that none of
     them has is left out. */
  function key(said, language, classes) {
    return Object.entries(said).filter(([kind]) => classes.some((item) => item.kind === kind))
      .map(([kind, text]) => el('span', '', mark(kind, 13), text));
  }

  function minutes(clock) {
    const match = /^(\d{1,2}):(\d{2})/.exec(String(clock || '').trim());
    return match ? Number(match[1]) * 60 + Number(match[2]) : null;
  }

  /* The classes with a day and a time, through the week. A section that has two rooms at one hour
     has one class then. */
  function usable(classes) {
    const found = new Map();
    for (const item of classes || []) {
      const [from, to] = [minutes(item.start), minutes(item.end)];
      if (!DAYS.includes(item.day) || from === null || to === null || to <= from) continue;
      const id = [item.key || item.code, item.name, item.section, item.kind, Boolean(item.online), item.day, from, to].join('|');
      const { rooms } = found.get(id) || { rooms: new Set() };
      if (item.room) rooms.add(item.room);
      found.set(id, { ...item, from, to, rooms, room: [...rooms].join(' / ') });
    }
    return [...found.values()].sort((a, b) => DAYS.indexOf(a.day) - DAYS.indexOf(b.day) || a.from - b.from || a.to - b.to);
  }

  const range = (item) => `${item.start}–${item.end}`;

  /* Days and their hour: one piece of the words for a class time. */
  const time = (days, hour, more) => el('span', 'wk-nb', days, days && hour ? ' ' : null, hour ? ltr(hour) : null, more);

  /* Classes at the same hour on different days are said once. */
  function when(meetings, language) {
    const words = textFor(language);
    const groups = new Map();
    for (const item of usable(meetings)) {
      const hour = `${range(item)}|${item.online ? 1 : 0}`;
      const group = groups.get(hour) || { item, days: [] };
      group.days.push(words.short[item.day]);
      groups.set(hour, group);
    }
    const parts = [];
    for (const { item, days } of groups.values()) {
      if (parts.length) parts.push(' · ');
      parts.push(time(days.join(words.comma), range(item), item.online ? ` (${words.online})` : null));
    }
    return parts;
  }

  /* Two courses whose classes overlap. Only what the student is registered in can hold one:
     no timetable is built with a clash. */
  function clashes(classes) {
    const pairs = new Map();
    const all = usable(classes);
    all.forEach((one, i) => {
      for (const other of all.slice(i + 1)) {
        if (other.day !== one.day || other.from >= one.to) break;
        if (other.code !== one.code) {
          const pair = [one.code, other.code].sort();
          pairs.set(pair.join('|'), pair);
        }
      }
    });
    return [...pairs.values()];
  }

  function opens(classes) {
    const starts = usable(classes).filter((item) => !item.online).map((item) => item.from);
    return starts.length ? Math.min(...starts) : null;
  }

  /* Classes that overlap stand side by side: each gets a lane of its day's column. */
  function inLanes(classes) {
    let group = [];
    let reach = -1;
    const close = () => {
      const count = group.reduce((most, item) => Math.max(most, item.lane + 1), 0);
      group.forEach((item) => { item.lanes = count; });
      group = [];
    };
    for (const item of classes) {
      if (item.from >= reach) close();
      const taken = new Set(group.filter((other) => other.to > item.from).map((other) => other.lane));
      item.lane = 0;
      while (taken.has(item.lane)) item.lane += 1;
      group.push(item);
      reach = Math.max(reach, item.to);
    }
    close();
    return classes;
  }

  /* A dashed one stands behind the classes of its day. It is drawn where the longest part of it is
     in sight, so that what it says is never half covered, and says nothing where none of it is. */
  function inSight(item, held) {
    const free = held.reduce((parts, { from, to }) => parts.flatMap((part) => [
      { ...part, to: Math.min(part.to, from) }, { ...part, from: Math.max(part.from, to) },
    ].filter((rest) => rest.to > rest.from)), [item]);
    return free.reduce((most, part) => (part.to - part.from > most.to - most.from ? part : most), free[0] || { ...item, behind: true });
  }

  function at(node, column, row, rowEnd) {
    if (column) node.style.gridColumn = String(column);
    node.style.gridRow = rowEnd ? `${row} / ${rowEnd}` : String(row);
    return node;
  }

  /* A class in words: "Sunday 09:00–10:15: CS205 Databases, section M1, room B12, new". It is
     the class's line in the list, its label and what a pointer over it shows. */
  function sentence(item, words) {
    const more = [
      item.section ? [`${words.section} `, ltr(item.section)] : null,
      item.online ? words.online : null,
      item.room && !item.online ? [`${words.room} `, el('bdi', '', item.room)] : null,
      item.kind ? words.said[item.kind] : null,
      item.lanes > 1 || item.met ? words.overlap : null,
    ];
    return [
      `${words.long[item.day]} `, ltr(range(item)), ': ', ltr(item.code), item.name ? ` ${item.name}` : null,
      more.filter(Boolean).map((part) => [words.comma, part]),
    ];
  }
  const plain = (nodes) => el('span', '', nodes).textContent;

  // Arabic letters want a higher line, on an English page too.
  function named(name) {
    const node = el('bdi', 'wk-nm', name);
    if (/[\u0600-\u06FF]/.test(name)) node.lang = 'ar';
    return node;
  }

  function block(item, words, press) {
    const alt = item.kind === 'alt';
    const action = press && !alt ? press(item) : null;
    const box = el(action ? 'button' : 'div', `wk-b${item.online ? ' wk-b--on' : ''}`,
      el('span', 'wk-b1', el('span', 'wk-cd', inParts(item.code)), alt ? null : mark(item.kind, 12)),
      el('span', 'wk-b2', el('span', 'wk-sc', ltr(item.section || '—')), item.room && !item.online ? el('bdi', 'wk-rm', item.room) : null),
      item.name ? named(item.name) : null,
      // One left-to-right run in two parts: a narrow day may break it, or leave the second part out.
      el('span', 'wk-b3', isolate(el('span', '', `${item.start}–`), el('span', '', item.end))));
    box.dataset.code = item.key || item.code;
    if (item.kind) box.dataset.kind = item.kind;
    if (item.hue) box.dataset.hue = String(item.hue);
    if (item.behind) box.dataset.behind = 'true';
    // Under an hour and a quarter a small week has only just the room for two lines.
    if (!item.online && item.to - item.from < 75) box.dataset.short = 'true';
    if (item.lanes > 1) {
      box.style.setProperty('--wk-lane', String(item.lane));
      box.style.setProperty('--wk-lanes', String(item.lanes));
      box.dataset.half = 'true';
    }
    if (!alt && (item.lanes > 1 || item.met)) box.dataset.clash = 'true';
    if (!press) {
      box.title = plain(sentence(item, words));
    } else if (alt) {
      silent(box);
    } else if (action) {
      const { label, ...attributes } = action;
      box.type = 'button';
      for (const [name, value] of Object.entries(attributes)) box.setAttribute(name, String(value));
      // What pressing it does names the course, so the rest of the label does not again.
      box.setAttribute('aria-label', `${label}. ${plain(sentence({ ...item, name: '' }, words))}`);
    } else {
      box.setAttribute('role', 'img');
      box.setAttribute('aria-label', plain(sentence(item, words)));
    }
    return box;
  }

  /* What the classes stand on: the days, the hours and their lines, and, but for a small week,
     when each day ends. */
  function paper({ days, from, until, rows, row, campus, online }, words, small) {
    const sheet = silent(el('div', 'wk-paper'));
    days.forEach((day, i) => {
      const line = el('div', 'wk-vl');
      line.style.gridColumn = String(i + 2);
      sheet.append(line, at(el('div', 'wk-dh', words.short[day]), i + 2, 1));
    });
    for (let mins = from; mins <= until; mins += 60) {
      sheet.append(at(el('div', `wk-hl${mins === from ? ' wk-hl--on' : ''}`), null, row(mins)));
      if (mins < until) sheet.append(at(el('div', 'wk-tm', ltr(`${String(mins / 60).padStart(2, '0')}:00`)), null, row(mins)));
    }
    if (online.length) {
      sheet.append(at(el('div', 'wk-hl wk-hl--on'), null, rows + 2), at(el('div', 'wk-onl', words.online), 1, rows + 2));
    }
    if (small) return sheet;
    days.forEach((day, i) => {
      const held = (item) => item.day === day && item.kind !== 'alt';
      const there = campus.filter(held);
      const last = there.reduce((latest, item) => (latest && latest.to >= item.to ? latest : item), null);
      sheet.append(at(el('div', 'wk-df',
        last ? [`${words.ends} `, ltr(last.end)] : (online.some(held) ? words.onlineOnly : words.free)), i + 2, rows + 3));
    });
    return sheet;
  }

  /* How wide the letters of a code are beside those of Inter, which the style is made for: 1, or
     more where the reader's own font is a wider one. */
  let wide = 0;
  function wideness() {
    if (!wide) {
      const probe = el('span', '', 'MATH204');
      probe.style.cssText = 'position:absolute;visibility:hidden;white-space:nowrap;font-weight:600;font-size:100px;font-size-adjust:none';
      document.body.append(probe);
      wide = Math.max(1, probe.offsetWidth / 495);
      probe.remove();
    }
    return wide;
  }

  function render(host, classes, options) {
    const { language, size, own, press, opens: beside } = options || {};
    const text = textFor(language);
    const words = own ? { ...text, said: { ...text.said, own } } : text;
    const all = usable(classes);
    const campus = all.filter((item) => !item.online);
    const online = all.filter((item) => item.online);
    const days = DAYS.filter((day) => WEEKDAYS.includes(day) || all.some((item) => item.day === day));
    const first = Math.min(beside || Infinity, ...campus.map((item) => item.from));
    const from = Number.isFinite(first) ? Math.floor(first / 60) * 60 : OPEN;
    // An hour at least: a week with nothing on campus can stand beside one that opens late.
    const until = Math.max(CLOSE, from + 60, ...campus.map((item) => Math.ceil(item.to / 60) * 60));
    const rows = (until - from) / STEP;
    const row = (mins) => 2 + (mins - from) / STEP;

    const week = el('div', `wk-grid${size ? ` wk-grid--${size}` : ''}`,
      paper({ days, from, until, rows, row, campus, online }, words, size === 'mini'));
    week.style.setProperty('--wk-days', String(days.length));
    week.style.setProperty('--wk-rows', String(rows));
    // Online classes are drawn apart from the others, and one at the hour of another clashes too.
    for (const one of online.filter((item) => item.kind !== 'alt')) {
      for (const other of all) {
        if (other.code !== one.code && other.kind !== 'alt' && other.day === one.day && other.from < one.to && one.from < other.to) one.met = other.met = true;
      }
    }
    // The letters of the longest code: what the type size of them all is made for.
    week.style.setProperty('--wk-n', String(Math.max(5, ...all.map((item) => String(item.code).length)) * wideness()));
    week.style.setProperty('--wk-p', String(Math.max(3, ...all.flatMap((item) => parts(item.code).map((part) => part.length))) * wideness()));
    days.forEach((day, i) => {
      const there = campus.filter((item) => item.day === day);
      // The dashed ones come first: a class that shares their time stands in front of them.
      const dashed = inLanes(there.filter((item) => item.kind === 'alt'));
      const held = inLanes(there.filter((item) => item.kind !== 'alt'));
      for (const item of [...dashed.map((one) => inSight(one, held)), ...held]) {
        week.append(at(block(item, words, press), i + 2, Math.floor(row(item.from)), Math.ceil(row(item.to))));
      }
      const evening = online.filter((item) => item.day === day);
      if (evening.length) week.append(at(el('div', 'wk-onc', evening.map((item) => block(item, words, press))), i + 2, rows + 2));
    });

    const names = [...week.querySelectorAll('.wk-nm')];
    if (names.length && typeof partLongWords === 'function' && typeof ResizeObserver === 'function') {
      // A word too long for its class is parted where a reader would part it, at every width.
      new ResizeObserver(() => partLongWords(names)).observe(week);
    }

    // The frame, whose width decides the layout: the page's own where its key stands in it too.
    if (!host.closest('.wk')) host.classList.add('wk');
    if (press) {
      week.setAttribute('role', 'group');
      week.setAttribute('aria-label', words.list);
      host.replaceChildren(week);
      return week;
    }
    const list = el('ul', 'sr-only', all.filter((item) => item.kind !== 'alt').map((item) => el('li', '', sentence(item, words))));
    list.setAttribute('aria-label', words.list);
    host.replaceChildren(silent(week), list);
    return week;
  }

  /* Whether each class that is new or in another section says when it ends, as it is drawn now. A
     narrow day has room for the beginning of its classes only: the end is on a line of its own under
     it, out of sight. */
  const saysEnds = (root) => [...root.querySelectorAll('.wk-b:is([data-kind="new"], [data-kind="chg"]) > .wk-b3')].every((time) => {
    const end = time.querySelector('bdi > :last-child').getBoundingClientRect();
    return end.width > 0 && (end.top + end.bottom) / 2 < time.getBoundingClientRect().bottom;
  });

  /* Each week the server put in the page, in place of its lines. One without a readable time
     stays the lines it is. So does one that cannot be drawn, and the others are drawn. */
  function draw(root) {
    for (const host of root.querySelectorAll('[data-week]')) {
      try {
        const classes = usable(JSON.parse(document.getElementById(host.dataset.week).textContent));
        if (!classes.length) continue;
        const language = document.documentElement.lang;
        const beside = host.closest('.wk')?.querySelector('[data-marks]');
        const said = beside ? JSON.parse(beside.dataset.marks) : {};
        render(host, classes, { language, size: host.dataset.size, own: said.own, opens: Number(host.dataset.opens) });
        if (beside) beside.replaceChildren(...beside.querySelectorAll(':scope > h3'), ...key(said, language, classes));
        host.hidden = false;
        const lines = document.getElementById(`${host.dataset.week}Lines`);
        if (lines) lines.hidden = true;
      } catch (error) {
        console.error(error);
      }
    }
  }

  /* The days of a week in words (partials/week_days.html): on a phone one at a time, today first,
     or the whole week. */
  function byDay(both) {
    const buttons = [...both.querySelectorAll('.wk-day-b')];
    if (!buttons.length || !both.querySelector('.wk-grid')) return;
    const open = (day) => {
      both.dataset.view = day === 'all' ? 'all' : 'day';
      for (const button of buttons) button.setAttribute('aria-pressed', String(button.dataset.day === day));
      for (const part of both.querySelectorAll('.wk-day')) part.toggleAttribute('data-on', part.dataset.day === day);
    };
    for (const button of buttons) button.addEventListener('click', () => open(button.dataset.day));
    const today = DAYS[new Date().getDay()];
    open(buttons.some((button) => button.dataset.day === today) ? today : buttons[0].dataset.day);
  }

  global.PlanWeek = { WEEKDAYS, DAYS, el, icon, ltr, swatch, key, time, when, clashes, opens, saysEnds, render, draw, text: textFor };
  draw(document);
  document.querySelectorAll('.wk-both').forEach(byDay);
})(typeof window !== 'undefined' ? window : this);
