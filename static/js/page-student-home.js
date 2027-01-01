/* page-student-home.js: one timetable of the student at a time.

   A tab (ux-controls.js gives it its keys) shows what belongs to its timetable, each part marked
   data-of with the timetable's place: the week, the word about where it comes from, its courses. */
'use strict';

(() => {
  const tabs = [...document.querySelectorAll('.hm [role="tab"][data-show]')];
  const parts = [...document.querySelectorAll('.hm-of[data-of]')];

  function show(place) {
    for (const tab of tabs) tab.classList.toggle('active', tab.dataset.show === place);
    for (const part of parts) part.hidden = part.dataset.of !== place;
  }

  for (const tab of tabs) tab.addEventListener('click', () => show(tab.dataset.show));
})();
