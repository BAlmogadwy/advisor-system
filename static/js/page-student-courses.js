/* page-student-courses.js: the list of a student's courses (student_courses.html).

   A tab shows its groups, and the field finds a course in all of them by its code or its name.
   On a computer a course opens beside the list: the panel is filled from the course's own page, so
   what is said of it is said once, by the server. Where there is no room for the panel, or the
   page cannot be read, the link leads to that page. */
'use strict';

(() => {
  const list = document.getElementById('clList');
  if (!list) return;
  const side = document.getElementById('clSide');
  const facts = document.getElementById('clFacts');
  const find = document.getElementById('clFind');
  const nothing = document.getElementById('clNothing');
  const tabs = [...document.querySelectorAll('[role="tab"][data-show]')];
  const rows = [...list.querySelectorAll('.cl-row')];
  const groups = [...list.querySelectorAll('.cl-group')];
  const beside = window.matchMedia('(min-width: 1025px)');

  // ── the tabs, and the field ──
  let shown = list.dataset.show;

  function show(place) {
    shown = place;
    for (const tab of tabs) tab.classList.toggle('active', tab.dataset.show === place);
    list.dataset.show = place;
    list.setAttribute('aria-labelledby', `clTab-${place}`);
    list.scrollTop = 0;
  }

  for (const tab of tabs) {
    tab.addEventListener('click', () => {
      find.value = '';
      look();
      show(tab.dataset.show);
    });
  }

  const said = new Map(rows.map((row) => [
    row, foldSearch(`${row.dataset.code} ${row.querySelector('.cl-code').textContent} ${row.querySelector('.cl-name').textContent}`),
  ]));

  /* While something is looked for, every group is searched, whichever tab is open. */
  function look() {
    const wanted = foldSearch(find.value);
    let any = false;
    for (const row of rows) {
      row.hidden = Boolean(wanted) && !said.get(row).includes(wanted) && !said.get(row).replaceAll(' ', '').includes(wanted.replaceAll(' ', ''));
      any = any || !row.hidden;
    }
    for (const group of groups) group.hidden = Boolean(wanted) && !group.querySelector('.cl-row:not([hidden])');
    list.dataset.show = wanted ? 'all' : shown;
    nothing.hidden = any || !wanted;
  }
  find.addEventListener('input', look);
  look();

  // ── the course beside the list ──
  const kept = new Map();
  let turn = 0;

  /* The plan map opens with the course that was chosen here, as the list does with the map's. */
  const map = document.querySelector('.view-seg a:not([aria-current])');
  const asked = new URL(window.location.href).searchParams.get('course');
  const carry = (code) => { map.search = code ? `?${new URLSearchParams({ course: code })}` : ''; };
  carry(asked);

  function mark(row) {
    for (const other of rows) {
      const chosen = other === row;
      other.classList.toggle('selected', chosen);
      const link = other.querySelector('a.row-code');
      if (chosen) link.setAttribute('aria-current', 'true'); else link.removeAttribute('aria-current');
    }
    const url = new URL(window.location.href);
    if (row) url.searchParams.set('course', row.dataset.code); else url.searchParams.delete('course');
    window.history.replaceState(null, '', url);
    carry(row && row.dataset.code);
  }

  async function read(link) {
    const response = await fetch(link.href, { credentials: 'same-origin', headers: { Accept: 'text/html' } });
    // Signed out meanwhile: the server's own page says so.
    if (response.redirected) return null;
    const page = new DOMParser().parseFromString(await response.text(), 'text/html');
    const course = page.getElementById('cdFacts');
    if (!course) return null;
    // Read without scripts, the words for a page without scripts are real ones.
    course.querySelectorAll('noscript').forEach((node) => node.remove());
    // The page has the code in its bar. Here it stands with the name.
    const title = course.querySelector('.cd-main .cd-title');
    if (title) {
      const code = document.createElement('a');
      code.className = 'cd-code';
      code.href = link.href;
      const word = document.createElement('bdi');
      word.dir = 'ltr';
      word.textContent = link.closest('.cl-row').dataset.code;
      code.append(word);
      title.prepend(code, ' ');
    }
    return { course, ok: response.ok };
  }

  async function open(row) {
    const link = row.querySelector('a.row-code');
    turn += 1;
    const mine = turn;
    mark(row);
    let course = kept.get(row.dataset.code);
    if (!course) {
      side.hidden = false;
      side.setAttribute('aria-busy', 'true');
      let found = null;
      try {
        found = await read(link);
      } catch (_error) {
        found = null;
      }
      if (mine !== turn) return;
      side.removeAttribute('aria-busy');
      if (!found) {
        window.location.assign(link.href);
        return;
      }
      course = found.course;
      if (found.ok) kept.set(row.dataset.code, course);
    }
    facts.replaceChildren(course);
    side.hidden = false;
    side.scrollTop = 0;
  }

  function close() {
    const row = list.querySelector('.cl-row.selected');
    turn += 1;
    side.hidden = true;
    side.removeAttribute('aria-busy');
    mark(null);
    if (row) row.querySelector('a.row-code').focus();
  }

  const first = list.querySelector('.cl-row.selected');
  if (first && facts.firstElementChild) {
    kept.set(first.dataset.code, facts.firstElementChild);
    if (beside.matches) first.scrollIntoView({ block: 'nearest' });
  }

  list.addEventListener('click', (event) => {
    const row = event.target.closest('.cl-row');
    if (!row || !beside.matches || event.target.closest('button')) return;
    // A new tab or window, or words being chosen with the mouse.
    if (event.ctrlKey || event.metaKey || event.shiftKey || event.altKey || String(window.getSelection())) return;
    event.preventDefault();
    open(row);
  });
  document.getElementById('clClose').addEventListener('click', close);
  side.addEventListener('keydown', (event) => {
    if (event.key === 'Escape' && !event.defaultPrevented) close();
  });
})();
