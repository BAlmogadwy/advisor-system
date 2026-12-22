/* Groups inside a programme lane (programme lanes, PR 3; display only).

   A group is one cohort's week: one section of every course in the lane.
   The packing is by time, the programme Excel's for a timetable that stores no
   student demand (`_time_fit_groups(..., repeat=True)` in
   core/services/timetable_per_plan_export.py, over `_time_mask`'s five-minute
   slots; with demand the Excel draws the student groups of
   docs/STUDENT-GROUPS.md): one group per section of the course with the most;
   courses with most sections first, each taking its unused section that
   overlaps the group so far least (the first on a tie); a course whose
   sections are all used repeats its least overlapping one, so every group
   is a whole week. tests/test_timetable_lane_groups.py runs this and the
   Python on the same cases.

   A section the user put in group n by hand (its pin) is in group n; its
   course's other sections fill the other groups, and it repeats in them
   only when its course has no other section to give (every group stays a
   whole week). A pin past the last group makes the groups that many, up to
   one more per pinned section: a pin past that (left from another lane) is
   no pin. The board orders its courses by code and packs every section of
   the lane alike; the Excel packs a programme's sections in its own order
   and its "other" sections apart, so the rule is the same, not every tie.

   Pure: no DOM, no page state. In the page as window.TimetableLaneGroups; in
   node as a module. */
(function (root, factory) {
  const api = factory();
  if (typeof module === 'object' && module.exports) module.exports = api;
  else root.TimetableLaneGroups = api;
}(typeof self !== 'undefined' ? self : this, function () {
  'use strict';

  const DAY = { SUN: 0, MON: 1, TUE: 2, WED: 3, THU: 4, FRI: 5, SAT: 6 };
  const WEEK = 7 * 288;
  const minutes = time => {
    const [h, m] = String(time || '').split(':').map(Number);
    return (h || 0) * 60 + (m || 0);
  };
  const dayOf = meeting => DAY[String(meeting.day || '').toUpperCase().slice(0, 3)];

  /* A meeting's five-minute slots of the week, as `_time_mask` reads them. */
  function slots(meeting) {
    const day = dayOf(meeting);
    if (day === undefined) return [];
    const start = minutes(meeting.start);
    const end = minutes(meeting.end);
    if (end <= start) return [];
    const from = Math.max(0, Math.min(WEEK, Math.floor((day * 1440 + start) / 5)));
    const to = Math.max(0, Math.min(WEEK, Math.floor((day * 1440 + end) / 5)));
    const out = [];
    for (let slot = from; slot < to; slot++) out.push(slot);
    return out;
  }

  /* courses: [{ course, sections: [{ id, meetings: [{ day, start, end }], pin }] }],
     each course's sections in grid order; pin: the group by hand (1 = G1), or
     none. Returns the groups, each the ids of its sections. */
  function pack(courses) {
    const options = (courses || []).map(course => ({
      sections: (course.sections || []).map(section => ({
        id: section.id,
        pin: Number.isInteger(Number(section.pin)) && Number(section.pin) > 0 ? Number(section.pin) : 0,
        slots: [...new Set((section.meetings || []).flatMap(slots))],
      })),
    }));
    const most = Math.max(0, ...options.map(course => course.sections.length));
    const reach = most + options.reduce((sum, course) => sum + course.sections.filter(section => section.pin).length, 0);
    options.forEach(course => course.sections.forEach(section => { if (section.pin > reach) section.pin = 0; }));
    const furthestPin = Math.max(0, ...options.flatMap(course => course.sections.map(section => section.pin)));
    const count = Math.max(most, furthestPin);
    // Most sections first; otherwise the given order (Python's sort is stable).
    const order = options
      .map((course, index) => ({ course, index }))
      .sort((a, b) => b.course.sections.length - a.course.sections.length || a.index - b.index)
      .map(entry => entry.course);
    const used = new Map(order.map(course => [course, new Set()]));
    const groups = [];
    for (let number = 1; number <= count; number++) {
      const taken = new Uint8Array(WEEK);
      const group = [];
      const take = (course, section) => {
        group.push(section.id);
        section.slots.forEach(slot => { taken[slot] = 1; });
        used.get(course).add(section.id);
      };
      order.forEach(course => {
        const pinned = course.sections.filter(section => section.pin === number);
        if (pinned.length) {
          pinned.forEach(section => take(course, section));
          return;
        }
        const loose = course.sections.filter(section => !section.pin);
        let free = loose.filter(section => !used.get(course).has(section.id));
        // Every section used: repeat one (a whole week in every group).
        if (!free.length) free = loose.length ? loose : course.sections;
        if (!free.length) return;
        let best = free[0];
        let least = Infinity;
        free.forEach(section => {
          const overlap = section.slots.reduce((sum, slot) => sum + taken[slot], 0);
          if (overlap < least) {
            best = section;
            least = overlap;
          }
        });
        take(course, best);
      });
      groups.push(group);
    }
    return groups;
  }

  /* Each group's clashes: two of its sections meeting at one time, with the
     day and the time the second starts within the first. */
  function clashes(courses, groups) {
    const byId = new Map();
    (courses || []).forEach(course => (course.sections || []).forEach(section => byId.set(section.id, section)));
    return (groups || []).map(ids => {
      const found = [];
      for (let i = 0; i < ids.length; i++) {
        for (let j = i + 1; j < ids.length; j++) {
          const a = byId.get(ids[i]);
          const b = byId.get(ids[j]);
          const meet = a && b && firstOverlap(a.meetings || [], b.meetings || []);
          if (meet) found.push({ a: ids[i], b: ids[j], day: meet.day, start: meet.start });
        }
      }
      return found;
    });
  }
  function firstOverlap(xs, ys) {
    for (const x of xs) {
      for (const y of ys) {
        if (dayOf(x) === undefined || dayOf(x) !== dayOf(y)) continue;
        if (minutes(x.start) < minutes(y.end) && minutes(y.start) < minutes(x.end)) {
          return { day: x.day, start: minutes(x.start) >= minutes(y.start) ? x.start : y.start };
        }
      }
    }
    return null;
  }

  return { pack, clashes, slots };
}));
