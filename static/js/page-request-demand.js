/* page-request-demand.js: what students ask for, added up.

   1. THE TABS. Each shows one part of the page. An address that names a part, or something in it,
      opens its tab, and a pressed tab is written to the address.
   2. THE DEPARTMENT. A choice opens its page at once.
   3. ONE COURSE. The panel beside the courses is list-page.js. The name of a course leads to an
      address of its own, where the course is the whole page: with room for the panel it opens there
      instead, and a course that came with the address stays open as one of the list. */
'use strict';

(() => {
  const room = window.matchMedia('(min-width: 1025px)');
  const write = (change) => {
    const url = new URL(window.location.href);
    change(url);
    window.history.replaceState(window.history.state, '', url);
  };

  // ── the tabs ──
  const tabs = document.getElementById('rqdTabs');
  const parts = [...document.querySelectorAll('.rqd-panel')];

  function show(part) {
    for (const one of parts) {
      one.classList.toggle('active', one === part);
      tabs.querySelector(`[aria-controls="${one.id}"]`).classList.toggle('active', one === part);
    }
  }

  function follow() {
    const named = document.getElementById(window.location.hash.slice(1));
    const part = named?.closest('.rqd-panel');
    if (!part || part.classList.contains('active')) return;
    show(part);
    named.scrollIntoView();
  }

  if (tabs) {
    tabs.addEventListener('click', (event) => {
      const part = document.getElementById(event.target.closest('[role="tab"]')?.getAttribute('aria-controls'));
      if (!part) return;
      show(part);
      write((url) => { url.hash = part === parts[0] ? '' : part.querySelector('.rqd-title').id; });
    });
    window.addEventListener('hashchange', follow);
    follow();
  }

  // ── the department ──
  const pick = document.getElementById('rqdPick');
  if (pick) {
    pick.addEventListener('change', () => pick.requestSubmit());
    // Back at this page, the browser may still have the choice that led away from it.
    window.addEventListener('pageshow', (event) => { if (event.persisted) pick.reset(); });
  }

  // ── one course ──
  const panel = document.getElementById('rqdCourse');
  const list = document.querySelector('[data-beside="asked-courses"]');
  if (!panel || !list) return;
  let byKey = false;

  list.addEventListener('click', (event) => {
    const link = event.target.closest('a[href]');
    if (!link || !room.matches || event.ctrlKey || event.metaKey || event.shiftKey || event.altKey || String(window.getSelection())) return;
    event.preventDefault();
    byKey = event.detail === 0;
    link.closest('[data-ref]').click();
  });
  // Who opened it with the keyboard goes on in it; closing it leads back to the row.
  panel.addEventListener('beside:open', () => {
    if (byKey) panel.querySelector('.beside-close').focus();
    byKey = false;
  });

  function settle() {
    const part = panel.closest('[data-one]');
    if (!part || !room.matches) return;
    part.removeAttribute('data-one');
    const row = list.querySelector('.selected');
    write((url) => {
      url.searchParams.delete('course');
      url.searchParams.set('open', row.dataset.ref);
      if (url.hash === `#${panel.id}`) url.hash = '';
    });
    row.scrollIntoView({ block: 'nearest' });
  }
  settle();
  room.addEventListener('change', settle);
})();
