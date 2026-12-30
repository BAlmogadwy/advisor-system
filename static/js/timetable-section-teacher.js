/* A section's teacher, as the one-teacher rule decides it.

   Shared by the Timetable Workspace and its split view (they each had their
   own reading of `placement.teacher`, and they disagreed). The server sends
   `teacher` only with the rule on: `{id, name, status, source, reason}`, or
   null for a section its map leaves out.

   - status "tbd": no teacher yet; `reason` says why (the hint): d10,
     weekly_ceiling, clash, daily_cap, bound, availability (the teaching-time
     rules forbid this time for every eligible teacher), or same_time.
   - `with` (only with the same-time rule, on a section without a teacher): the
     sections one supposed teacher has with it, "the same as S4".
   - status "unknown": the teacher is not shown, because this English
     section has no one complete weekly pattern on every board (its meetings
     are not known); "—", and `reason` says why. Never its meeting name.
   - a name: that teacher.
   - no `teacher` key (rule off), null, or a status of "no_links" or
     "frozen_unknown": the name on the section's meetings, if any.
   - otherwise: none. A meeting row can carry a stale name, so it is used
     only where the rule says the map does not know. */
(function () {
  'use strict';
  // The page's language, as the pages read it (base.html's LANGUAGE_CODE), at
  // call time: a page may set it after this script loads.
  const isArabic = () => (typeof LANGUAGE_CODE === 'string' ? LANGUAGE_CODE : document.documentElement.lang) === 'ar';
  const REASONS = {
    d10: ['Every eligible teacher already has the most sections of this course they may teach.', 'كل المدرسين المؤهلين لديهم أقصى عدد مسموح به من شعب هذا المقرر.'],
    weekly_ceiling: ['Every eligible teacher is at the weekly limit.', 'كل المدرسين المؤهلين بلغوا الحد الأسبوعي.'],
    clash: ['Every eligible teacher is teaching at this time.', 'كل المدرسين المؤهلين لديهم محاضرة في هذا الوقت.'],
    daily_cap: ['Every eligible teacher is at the daily limit on this day.', 'كل المدرسين المؤهلين بلغوا الحد اليومي في هذا اليوم.'],
    bound: ['Any eligible teacher would get a longer week.', 'إسنادها لأي مدرس مؤهل يطيل أسبوعه.'],
    availability: ['No eligible teacher can teach at this time (teaching-time rules).', 'لا يستطيع أي مدرّس مؤهل التدريس في هذا الوقت (قواعد أوقات التدريس).'],
    incomplete_english_pattern: [
      'Teacher not shown: this English section does not have one complete weekly pattern on every board. Remove it and place it again.',
      'لم يُعرض المدرّس: ليس لهذه الشعبة الإنجليزية نمط أسبوعي كامل واحد على كل اللوحات. احذفها وضعها من جديد.',
    ],
    same_time: [
      'With a teacher here, two other sections of the course without one would be at the same time.',
      'لو أُسند لها مدرّس، لبقيت شعبتان من المقرر بلا مدرّس في وقت واحد.',
    ],
  };
  /* Why two sections of one course may not be at one time: an alarm's `same_time`,
     sent only with the same-time rule on. */
  const SAME_TIME = {
    one_teacher: ['One teacher has both sections', 'مدرّس واحد للشعبتين'],
    supposed_teacher: ['No teacher yet: one is supposed for the two', 'لا مدرّس بعد، والمفترض مدرّس واحد للشعبتين'],
    no_teacher: ['One of them has no teacher yet: it may be the same one', 'إحداهما بلا مدرّس بعد، وقد يكون المدرّس نفسه'],
    teacher_not_known: ['The teacher of one of them is not known', 'مدرّس إحداهما غير معروف'],
  };
  const sameTimeWords = alarm => (SAME_TIME[alarm?.same_time] || [])[isArabic() ? 1 : 0] || '';

  const reasonWords = reason => (REASONS[reason] || [])[isArabic() ? 1 : 0] || '';

  /* {state: "tbd" | "unknown" | "named" | "none", name, hint, partners: section names} */
  function teacherOf(placement) {
    const t = placement ? placement.teacher : null;
    const partners = (t && t.with) || [];
    if (t && (t.status === 'tbd' || partners.length)) {
      return { state: 'tbd', name: '', hint: reasonWords(t.reason), partners };
    }
    if (t && t.status === 'unknown') {
      return { state: 'unknown', name: '', hint: reasonWords(t.reason) };
    }
    const meetingName = ((placement && placement.meetings) || [])
      .map(m => String(m.instructor || '').trim()).find(Boolean) || '';
    const name = (t && t.name) || (!t || t.status === 'no_links' || t.status === 'frozen_unknown' ? meetingName : '');
    return name ? { state: 'named', name, hint: '' } : { state: 'none', name: '', hint: '' };
  }

  /* A section's name inside a sentence: its own direction, whatever stands beside it. */
  const apart = name => `${String.fromCharCode(0x2066)}${name}${String.fromCharCode(0x2069)}`;

  window.TimetableSectionTeacher = {
    teacherOf,
    REASONS,
    sameTimeWords,
    words: {
      get tbd() { return isArabic() ? 'يُحدَّد المدرس لاحقاً' : 'Teacher to be decided'; },
      /* For a teacher still to be decided (`teacherOf`): with the sections he also has. */
      tbdOf(teacher) {
        const names = (teacher.partners || []).map(apart).join(isArabic() ? '، ' : ', ');
        if (!names) return this.tbd;
        return isArabic() ? `${this.tbd}، وهو نفسه مدرّس ${names}` : `${this.tbd}, the same as ${names}`;
      },
      get none() { return isArabic() ? 'لا يوجد' : 'None'; },
      // Not known (principle 3: unknown is "—" with a reason, never a guess).
      unknown: '—',
    },
  };
})();
