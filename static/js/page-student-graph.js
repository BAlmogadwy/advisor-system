/* page-student-graph.js: the map of a student's plan (student_plan_map.html).

   prereq-graph.js draws the map. Here are the two ways to draw it, the field that finds a course,
   and the line over the map that says what the chosen course needs and leads to. */
'use strict';

(() => {
  const host = document.getElementById('scGraph');
  const data = document.getElementById('scGraphData');
  if (!host || !data || !window.PrereqGraph) return;
  const drawn = JSON.parse(data.textContent);
  const arabic = document.documentElement.lang === 'ar';
  const part = id => document.getElementById(id);
  const find = part('mapFind');
  const modes = [[part('scPgTerm'), 'term'], [part('scPgChain'), 'depth']];
  const phone = window.matchMedia('(max-width: 768px)');
  const coursePage = part('mapCode').getAttribute('href');
  const list = document.querySelector('.view-seg a:not([aria-current])');

  let map = null;
  let mode = 'term';
  let chosen = new URL(window.location.href).searchParams.get('course') || '';
  chosen = chosen.trim().toUpperCase();

  /* ── what is chosen ── */
  const NAMED = 3;

  function leadsTo(count) {
    if (arabic) {
      return pluralAr(count, {
        one: 'يؤدي إلى مقرر واحد', two: 'يؤدي إلى مقررين', few: 'يؤدي إلى {n} مقررات', many: 'يؤدي إلى {n} مقررًا', other: 'يؤدي إلى {n} مقرر',
      });
    }
    return `Leads to ${count} course${count === 1 ? '' : 's'}`;
  }

  function hoursOf(count) {
    if (arabic) return pluralAr(count, { few: '{n} ساعات', other: '{n} ساعة' });
    return `${count} hours`;
  }

  /* The address and the way to the list keep the course. */
  function keep(code) {
    const url = new URL(window.location.href);
    if (code) url.searchParams.set('course', code); else url.searchParams.delete('course');
    window.history.replaceState(null, '', url);
    list.search = code ? `?${new URLSearchParams({ course: code })}` : '';
  }

  function tell(course) {
    chosen = course ? course.code : '';
    keep(chosen);
    part('mapHint').hidden = Boolean(course);
    part('mapChosen').hidden = !course;
    if (!course) return;
    part('mapCode').setAttribute('href', coursePage.replace('CODE', encodeURIComponent(course.code)));
    part('mapCode').firstElementChild.textContent = course.label;
    part('mapName').textContent = course.name;
    part('mapName').title = course.name;
    const more = course.needs.length - NAMED;
    const needs = course.needs.slice(0, NAMED).map(code => (drawn.labelOf[code] || code)).join(', ') + (more > 0 ? ` +${more}` : '');
    part('mapNeeds').hidden = !needs && !course.hours;
    part('mapNeeds').querySelector('bdi').textContent = needs;
    part('mapHours').textContent = course.hours ? `${needs ? (arabic ? '، ' : ', ') : ''}${hoursOf(course.hours)}` : '';
    part('mapLeads').hidden = !course.leads;
    part('mapLeads').textContent = course.leads ? leadsTo(course.leads) : '';
  }

  // ── the map ──
  function draw() {
    map = window.PrereqGraph.render(drawn.items, host, {
      ...drawn,
      // A phone has the courses of a term under each other, and no room for lines.
      mode: phone.matches ? 'term' : mode,
      legend: false,
      warnings: false,
      onChoose: tell,
    });
    if (chosen) map.choose(chosen);
    map.find(find.value);
  }

  for (const [button, name] of modes) {
    button.addEventListener('click', () => {
      if (mode === name) return;
      mode = name;
      for (const [other, its] of modes) other.setAttribute('aria-pressed', String(its === name));
      draw();
    });
  }
  part('mapClear').addEventListener('click', () => {
    map.choose(null);
    host.focus();
  });
  phone.addEventListener('change', draw);

  find.addEventListener('input', () => map.find(find.value));
  find.addEventListener('keydown', event => {
    if (event.key !== 'Enter') return;
    event.preventDefault();
    const code = map.find(find.value);
    if (!code) return;
    map.choose(code);
    bring(code);
  });

  function bring(code) {
    const box = host.querySelector(`.pg-node[data-c="${CSS.escape(code)}"]`);
    if (box) box.scrollIntoView({ block: 'nearest', inline: 'nearest' });
  }

  host.tabIndex = -1;
  draw();
  if (chosen) bring(chosen);
})();
