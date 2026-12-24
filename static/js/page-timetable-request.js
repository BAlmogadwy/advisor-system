/* page-timetable-request.js — the drawn week of a timetable request, for the student who sent
 * it and for the staff who answer it.
 *
 * The page arrives with the week as lines of text. Where this script runs they give way to the
 * drawing, which carries the same classes as a list for a screen reader (plan-week.js).
 */
(function () {
  'use strict';

  const root = document.getElementById('ttrRoot');
  const host = document.getElementById('ttrWeek');
  const data = document.getElementById('ttrWeekData');
  const lines = document.getElementById('ttrWeekLines');
  if (!root || !host || !data || !lines || !window.PlanWeek) return;
  const classes = JSON.parse(data.textContent);
  // Courses without a time on file cannot be drawn, and the lines still name them.
  if (!classes.length) return;
  window.PlanWeek.render(host, classes, { language: root.dataset.language, foot: false, size: 'mini' });
  host.hidden = false;
  lines.hidden = true;
})();
