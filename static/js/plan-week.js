/* plan-week.js — the parts every page about a student's timetable plan draws alike:
 * the icons, the words for a class time, and the week.
 *
 * API (all nodes are built with createElement; nothing here writes HTML text):
 *   PlanWeek.icon(name, size, weight)  -> <svg>
 *   PlanWeek.ltr(text)                 -> <bdi dir="ltr">, for a code, a label or a time
 *   PlanWeek.when(meetings, language)  -> nodes: "Mon, Wed 10:30–11:45 · Thu 10:45–12:25"
 *   PlanWeek.clashes(classes)          -> [[code, code], …], each pair once
 *   PlanWeek.render(host, classes, options)
 *
 * A class is {code, name, section, day, start, end, online, kind, hue}. `kind` says what the
 * timetable does to the course: "new", "chg" (another section) or "own" (as the student has it).
 * Options: language ("en" | "ar"), foot (false drops the line under each day), size ("mini"),
 * own (the words for kind "own", which differ for a registration and a forecast).
 *
 * The drawn week is for the eye: rows of five minutes, one column a day. A screen reader gets
 * the same classes as a list in day order, because a grid of boxes has no reading order.
 *
 * An online class has its own row under the days. It is held in the evening more often than not,
 * and drawing it to scale would push the campus day into the top half of the page. Whether a
 * class is online is a fact the server sends; it is never guessed here from the hour.
 */
(function (global) {
  'use strict';

  const SVG = 'http://www.w3.org/2000/svg';
  const STEP = 5;
  const OPEN = 8 * 60;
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
    pen: 'M4 20h4L19 9l-4-4L4 16z',
    info: 'M12 21a9 9 0 1 0 0-18 9 9 0 0 0 0 18zM12 11v5M12 8h.01',
    warn: 'M12 4l9 16H3zM12 10v4M12 17h.01',
    send: 'M21 3L10 14M21 3l-7 18-4-7-7-4z',
    msg: 'M21 15a3 3 0 0 1-3 3H8l-4 3V6a3 3 0 0 1 3-3h11a3 3 0 0 1 3 3z',
    clock: 'M12 21a9 9 0 1 0 0-18 9 9 0 0 0 0 18zM12 7v5l3 2',
  };

  const TEXT = {
    en: {
      short: { SUN: 'Sun', MON: 'Mon', TUE: 'Tue', WED: 'Wed', THU: 'Thu', FRI: 'Fri', SAT: 'Sat' },
      long: { SUN: 'Sunday', MON: 'Monday', TUE: 'Tuesday', WED: 'Wednesday', THU: 'Thursday', FRI: 'Friday', SAT: 'Saturday' },
      comma: ', ',
      mark: { new: 'New', chg: 'Changed' },
      said: { new: 'new', chg: 'another section', own: 'registered' },
      online: 'Online',
      section: 'section',
      free: 'Free',
      onlineOnly: 'Online only',
      ends: 'ends',
      classes: (n) => `${n} class${n === 1 ? '' : 'es'}`,
      list: 'Classes by day',
    },
    ar: {
      short: { SUN: 'الأحد', MON: 'الاثنين', TUE: 'الثلاثاء', WED: 'الأربعاء', THU: 'الخميس', FRI: 'الجمعة', SAT: 'السبت' },
      long: { SUN: 'الأحد', MON: 'الاثنين', TUE: 'الثلاثاء', WED: 'الأربعاء', THU: 'الخميس', FRI: 'الجمعة', SAT: 'السبت' },
      comma: '، ',
      mark: { new: 'جديد', chg: 'تغيّر' },
      said: { new: 'جديد', chg: 'تغيّرت شعبته', own: 'مسجّل' },
      online: 'عن بُعد',
      section: 'شعبة',
      free: 'فارغ',
      onlineOnly: 'عن بُعد فقط',
      ends: 'تنتهي',
      classes: (n) => ({ 1: 'محاضرة', 2: 'محاضرتان' }[n] || (n <= 10 ? `${n} محاضرات` : `${n} محاضرة`)),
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
    for (const [key, value] of Object.entries(set)) svg.setAttribute(key, String(value));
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

  function minutes(clock) {
    const match = /^(\d{1,2}):(\d{2})/.exec(String(clock || '').trim());
    return match ? Number(match[1]) * 60 + Number(match[2]) : null;
  }

  function usable(classes) {
    return (classes || []).map((item) => ({ ...item, from: minutes(item.start), to: minutes(item.end) }))
      .filter((item) => DAYS.includes(item.day) && item.from !== null && item.to !== null && item.to > item.from)
      .sort((a, b) => DAYS.indexOf(a.day) - DAYS.indexOf(b.day) || a.from - b.from || a.to - b.to);
  }

  const range = (item) => `${item.start}–${item.end}`;

  /* Classes at the same hour on different days are said once. */
  function when(meetings, language) {
    const words = textFor(language);
    const groups = new Map();
    for (const item of usable(meetings)) {
      const key = `${range(item)}|${item.online ? 1 : 0}`;
      const group = groups.get(key) || { item, days: [] };
      group.days.push(words.short[item.day]);
      groups.set(key, group);
    }
    const parts = [];
    for (const { item, days } of groups.values()) {
      if (parts.length) parts.push(' · ');
      parts.push(el('span', 'stp-nb', `${days.join(words.comma)} `, ltr(range(item)), item.online ? ` (${words.online})` : null));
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

  function at(node, column, row, rowEnd) {
    if (column) node.style.gridColumn = String(column);
    node.style.gridRow = rowEnd ? `${row} / ${rowEnd}` : String(row);
    return node;
  }

  function block(item, words, own) {
    const box = el('div', `plb-b stp-b${item.online ? ' stp-b--on' : ''}`);
    if (item.hue) box.dataset.hue = String(item.hue);
    box.dataset.kind = item.kind;
    box.dataset.code = item.code;
    // The word on a computer, its sign on a phone, where a day is 65 pixels wide.
    const mark = item.kind === 'own'
      ? icon('lock', 12, 2.2)
      : [el('span', 'stp-mk', words.mark[item.kind]), icon(item.kind === 'new' ? 'plus' : 'swap', 12, 2.6)];
    box.append(
      el('span', 'stp-b1', el('span', 'plb-cd', ltr(item.code)), mark),
      el('span', 'stp-b2', ltr(item.section || '—')),
      // One left-to-right run in two parts: a phone may break it, or leave the second part out.
      el('span', 'stp-b3', isolate(el('span', '', `${item.start}–`), el('span', '', item.end))),
    );
    // Under an hour and a quarter there is no room for three lines.
    if (!item.online && item.to - item.from < 75) box.dataset.short = 'true';
    box.title = `${item.code} ${item.name || ''} · ${item.section || ''} · ${range(item)} · ${item.kind === 'own' ? own : words.said[item.kind]}`;
    return box;
  }

  function spoken(classes, words, own) {
    const list = el('ul', 'sr-only');
    list.setAttribute('aria-label', words.list);
    for (const item of classes) {
      list.append(el('li', '',
        `${words.long[item.day]} `, ltr(range(item)), ': ', ltr(item.code),
        item.name ? ` ${item.name}` : null,
        item.section ? [`${words.comma}${words.section} `, ltr(item.section)] : null,
        item.online ? `${words.comma}${words.online}` : null,
        `${words.comma}${item.kind === 'own' ? own : words.said[item.kind]}`));
    }
    return list;
  }

  function render(host, classes, options) {
    const opts = options || {};
    const words = textFor(opts.language);
    const own = opts.own || words.said.own;
    const all = usable(classes);
    const campus = all.filter((item) => !item.online);
    const online = all.filter((item) => item.online);
    const days = DAYS.filter((day) => WEEKDAYS.includes(day) || all.some((item) => item.day === day));
    const from = Math.min(OPEN, ...campus.map((item) => Math.floor(item.from / 60) * 60));
    const until = Math.max(CLOSE, ...campus.map((item) => Math.ceil(item.to / 60) * 60));
    const rows = (until - from) / STEP;
    const row = (mins) => 2 + (mins - from) / STEP;

    const week = el('div', `stp-wk${opts.size ? ` stp-wk--${opts.size}` : ''}`);
    week.setAttribute('aria-hidden', 'true');
    week.style.setProperty('--stp-days', String(days.length));
    week.style.setProperty('--stp-rows', String(rows));

    days.forEach((day, i) => {
      const line = el('div', 'stp-vl');
      line.style.gridColumn = String(i + 2);
      week.append(line, at(el('div', 'stp-dh', words.short[day]), i + 2, 1));
    });
    for (let mins = from; mins <= until; mins += 60) {
      week.append(at(el('div', 'stp-hl'), null, row(mins)));
      if (mins < until) week.append(at(el('div', 'stp-tm', ltr(`${String(mins / 60).padStart(2, '0')}:00`)), null, row(mins)));
    }
    let foot = rows + 2;
    if (online.length) {
      week.append(at(el('div', 'stp-hl stp-hl--on'), null, foot), at(el('div', 'stp-onl', words.online), 1, foot));
    }
    days.forEach((day, i) => {
      for (const item of inLanes(campus.filter((one) => one.day === day))) {
        const box = at(block(item, words, own), i + 2, Math.floor(row(item.from)), Math.ceil(row(item.to)));
        if (item.lanes > 1) {
          box.style.setProperty('--stp-lane', String(item.lane));
          box.style.setProperty('--stp-lanes', String(item.lanes));
          box.dataset.clash = 'true';
        }
        week.append(box);
      }
      const evening = online.filter((one) => one.day === day);
      if (evening.length) week.append(at(el('div', 'stp-onc', evening.map((item) => block(item, words, own))), i + 2, foot));
    });
    if (opts.foot !== false) {
      if (online.length) foot += 1;
      days.forEach((day, i) => {
        const there = campus.filter((item) => item.day === day);
        const last = there.reduce((latest, item) => (latest && latest.to >= item.to ? latest : item), null);
        const home = online.some((item) => item.day === day);
        week.append(at(el('div', 'stp-df',
          el('b', '', last ? words.classes(there.length) : (home ? words.onlineOnly : words.free)),
          last ? el('span', '', `${words.ends} `, ltr(last.end)) : null), i + 2, foot));
      });
    }
    host.replaceChildren(week, spoken(all, words, own));
    return week;
  }

  global.PlanWeek = { WEEKDAYS, DAYS, el, icon, ltr, when, clashes, render, text: textFor };
})(typeof window !== 'undefined' ? window : this);
