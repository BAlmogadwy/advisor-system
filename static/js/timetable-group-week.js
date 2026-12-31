/* The student groups on a timetable page (owner, 2026-12-22; display only).

   A group is one whole week: one section of every course its regular students
   take, with lectures, English and labs in one table, as the programme Excel
   draws it (docs/STUDENT-GROUPS.md). The server chooses the groups
   (/ops/tw/scenarios/<id>/student-groups/); this module only places their
   classes and compares two answers. Its columns are the timetable's lecture
   slots, which a drop needs; the Excel's are the periods of the day (ADR-026).
   The clashes are the server's (timetable_student_groups.py):
   tests/test_timetable_group_week.py runs both on the same cases.

   Pure: no DOM, no page state. In the page as window.TimetableGroupWeek; in
   node as a module. */
(function (root, factory) {
  const api = factory();
  if (typeof module === 'object' && module.exports) module.exports = api;
  else root.TimetableGroupWeek = api;
}(typeof self !== 'undefined' ? self : this, function () {
  'use strict';

  const DAYS = ['SUN', 'MON', 'TUE', 'WED', 'THU', 'FRI', 'SAT'];
  const ENGLISH_MINUTES = 180;
  const dayOf = day => DAYS.indexOf(String(day || '').trim().toUpperCase().slice(0, 3));
  /* Minutes of the day, or null for a value that is no time. */
  function minutes(time) {
    const parts = /^(\d{1,2}):(\d{2})/.exec(String(time || '').trim());
    if (!parts || Number(parts[1]) > 23 || Number(parts[2]) > 59) return null;
    return Number(parts[1]) * 60 + Number(parts[2]);
  }
  /* A class's or a column's [start, end] in minutes, or null when it has none. */
  function span(startTime, endTime) {
    const start = minutes(startTime);
    const end = minutes(endTime);
    return start == null || end == null || end <= start ? null : [start, end];
  }
  /* The minutes a column shares with a span; negative: how far apart they are. */
  const shared = (slot, [start, end]) => Math.min(end, minutes(slot.end)) - Math.max(start, minutes(slot.start));

  /* The column a class is drawn in: the one it shares most minutes with (the
     earlier on a tie), else the nearest. -1 when there is no column or no time. */
  function column(slots, startTime, endTime) {
    const own = span(startTime, endTime);
    let best = -1;
    if (own) {
      (slots || []).forEach((slot, index) => {
        if (best < 0 || shared(slot, own) > shared(slots[best], own)) best = index;
      });
    }
    return best;
  }
  /* The column of a class as the page has it: one with its own time stays in the
     column its regular slot is drawn in. */
  function columnOf(slots, p) {
    const { start, end } = p.regular_slot || { start: p.start_time, end: p.end_time };
    return column(slots, start, end);
  }
  /* The first and last column a three-hour English class covers, or null for
     a class of another length (it has one column, as any other). */
  function englishColumns(slots, startTime, endTime) {
    const own = span(startTime, endTime);
    if (!own || own[1] - own[0] !== ENGLISH_MINUTES) return null;
    const over = (slots || []).map((slot, index) => (shared(slot, own) > 0 ? index : -1)).filter(index => index >= 0);
    return over.length ? [over[0], over[over.length - 1]] : null;
  }
  /* Column ranges in order, those that overlap joined: a day's merged cells. */
  function joined(ranges) {
    const out = [];
    [...ranges].sort((a, b) => a[0] - b[0]).forEach(([from, to]) => {
      const last = out[out.length - 1];
      if (last && from <= last[1]) last[1] = Math.max(last[1], to);
      else out.push([from, to]);
    });
    return out;
  }
  /* The lab times a lab dropped on a column can mean: those drawn in that
     column, else the one that shares most minutes with it. Best first. */
  function labTimes(slots, labSlots, index) {
    const target = (slots || [])[index];
    if (!target) return [];
    const near = slot => shared(target, span(slot.start, slot.end));
    const nearest = (labSlots || []).filter(slot => span(slot.start, slot.end)).sort((a, b) => near(b) - near(a));
    const own = nearest.filter(slot => column(slots, slot.start, slot.end) === index);
    return own.length ? own : nearest.slice(0, 1);
  }

  /* The pairs of classes ({ section, day, start, end }, section being its id)
     that meet at the same time, in week order: { a, b, day, start, end }. */
  function clashes(classes) {
    const found = [];
    (classes || []).forEach((a, i) => classes.slice(i + 1).forEach(b => {
      const [day, x, y] = [dayOf(a.day), span(a.start, a.end), span(b.start, b.end)];
      if (a.section === b.section || day < 0 || day !== dayOf(b.day) || !x || !y) return;
      const [from, to] = [Math.max(x[0], y[0]), Math.min(x[1], y[1])];
      if (from >= to) return;
      found.push({ a, b, day: DAYS[day], start: x[0] === from ? a.start : b.start, end: x[1] === to ? a.end : b.end });
    }));
    return found.sort((p, q) => dayOf(p.day) - dayOf(q.day) || minutes(p.start) - minutes(q.start) || p.a.section - q.a.section);
  }

  /* A group's key and its name: AI2|2|1, "AI2 2-1". */
  const key = (program, term, number) => `${program}|${term}|${number}`;
  const name = (program, term, number) => `${program} ${term}-${number}`;

  const levelsOf = answer => Object.values(answer?.boards || {}).flatMap(board => board.levels || []);
  const sectionsOf = group => group.courses.map(course => course.section_id).filter(id => id != null);

  /* A board's weeks: each group's classes as they are now, with the pairs that
     meet at the same time; then the board's sections in none of them (key
     "other", no group: no one's week, so no clash to show). `placements` are the
     board's own classes, `elsewhere` those the answer brings from other boards,
     without one that an edit since then has put on this board too. */
  function weeks(levels, placements, elsewhere) {
    const meeting = p => [p.term_section_id, dayOf(p.day), minutes(p.start_time), minutes(p.end_time)].join('|');
    const here = new Set(placements.map(meeting));
    const bySection = new Map();
    [...placements, ...elsewhere.filter(p => !here.has(meeting(p)))].forEach(p => {
      if (!bySection.has(p.term_section_id)) bySection.set(p.term_section_id, []);
      bySection.get(p.term_section_id).push(p);
    });
    const used = new Set();
    const out = levels.flatMap(level => level.groups.map(group => {
      const ids = sectionsOf(group);
      ids.forEach(id => used.add(id));
      const meetings = ids.flatMap(id => bySection.get(id) || []);
      return {
        key: key(level.program, level.term, group.number), name: name(level.program, level.term, group.number), level, group, meetings,
        clashes: clashes(meetings.map(p => ({ section: p.term_section_id, day: p.day, start: p.start_time, end: p.end_time, p }))),
      };
    }));
    const others = placements.filter(p => !used.has(p.term_section_id));
    if (others.length) out.push({ key: 'other', name: '', level: null, group: null, meetings: others, clashes: [] });
    return out;
  }

  /* Section id → the groups that use it ({ key, name }), in the answer's order. */
  function sharers(answer) {
    const by = new Map();
    levelsOf(answer).forEach(level => level.groups.forEach(group => sectionsOf(group).forEach(id => {
      if (!by.has(id)) by.set(id, []);
      by.get(id).push({ key: key(level.program, level.term, group.number), name: name(level.program, level.term, group.number) });
    })));
    return by;
  }

  /* What an answer is about, apart from the times: the sections placed, and how
     many groups each level has and why. While two answers have one shape, the
     groups a page draws still hold every section and every student. */
  function shape(answer) {
    return JSON.stringify([
      answer?.placed || [],
      levelsOf(answer).map(level => [level.program, level.term, level.regular, level.limit_course, level.limit, level.groups.length]),
    ]);
  }
  /* How many of a board's groups another answer makes of other sections. */
  function changes(held, latest) {
    const weeks = board => (board?.levels || []).flatMap(level =>
      level.groups.map(group => `${level.program}|${level.term}|${sectionsOf(group).sort((a, b) => a - b).join(',')}`));
    const left = weeks(held);
    return weeks(latest).filter(week => {
      const at = left.indexOf(week);
      if (at < 0) return true;
      left.splice(at, 1);
      return false;
    }).length;
  }

  return { column, columnOf, englishColumns, joined, labTimes, clashes, key, name, sectionsOf, weeks, sharers, shape, changes };
}));
