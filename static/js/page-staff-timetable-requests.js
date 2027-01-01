/* page-staff-timetable-requests.js: the list of timetable requests (staff_timetable_requests.html).

   A tick narrows the list at once, and an emptied search widens it again. On a computer a request
   opens beside the list: the panel is filled from the request's own page, so what is said of it is
   said once, by the server. The name of a student leads to that page itself, here as everywhere. */
'use strict';

(() => {
  // ── what the list is narrowed to ──
  const form = document.getElementById('ttrFind');
  if (form) {
    const field = form.elements.q;
    document.querySelectorAll('input[type="checkbox"][form="ttrFind"]').forEach((tick) => {
      tick.addEventListener('change', () => form.requestSubmit());
    });
    field.addEventListener('search', () => { if (!field.value && field.defaultValue) form.requestSubmit(); });
    // Back at this page, the browser may still have the tick that led away from it.
    window.addEventListener('pageshow', (event) => { if (event.persisted) form.reset(); });
  }

  // ── the request beside the list ──
  const side = document.getElementById('ttrSide');
  if (!side) return;
  const chosen = document.getElementById('ttrChosen');
  const rows = [...document.querySelectorAll('#ttrList tr[data-ref]')];
  const beside = window.matchMedia('(min-width: 1025px)');
  const CLOSED = 'timetable-requests-beside';
  const kept = new Map();
  let turn = 0;

  const linkOf = (row) => row.querySelector('.rq-who > a');
  const remember = (closed) => {
    try {
      if (closed) localStorage.setItem(CLOSED, 'closed'); else localStorage.removeItem(CLOSED);
    } catch (_error) { /* Nothing is kept in this browser. */ }
  };
  const wasClosed = () => {
    try { return localStorage.getItem(CLOSED) === 'closed'; } catch (_error) { return false; }
  };

  function mark(row) {
    for (const other of rows) other.classList.toggle('selected', other === row);
    const url = new URL(window.location.href);
    if (row) url.searchParams.set('open', row.dataset.ref); else url.searchParams.delete('open');
    window.history.replaceState(null, '', url);
  }

  /* `how`: "1" where somebody pressed it, "first" where the list shows it by itself. */
  async function read(row, how) {
    const url = new URL(linkOf(row).href);
    url.searchParams.set('beside', how);
    const response = await fetch(url, { credentials: 'same-origin', headers: { Accept: 'text/html' } });
    if (!response.ok || response.redirected) return null;
    const part = new DOMParser().parseFromString(await response.text(), 'text/html').getElementById('ttrBeside');
    // Read without scripts, the words for a page without scripts are real ones.
    if (part) part.querySelectorAll('noscript').forEach((node) => node.remove());
    return part;
  }

  async function open(row, how) {
    turn += 1;
    const mine = turn;
    mark(row);
    side.hidden = false;
    let part = kept.get(row);
    if (!part) {
      side.setAttribute('aria-busy', 'true');
      try { part = await read(row, how); } catch (_error) { part = null; }
      if (mine !== turn) return;
      side.removeAttribute('aria-busy');
      if (!part) {
        // Signed out, or no longer theirs: the page of the request says which.
        if (how === '1') window.location.assign(linkOf(row).href); else close(false);
        return;
      }
      if (how === '1') kept.set(row, part);
    }
    chosen.replaceChildren(part);
    side.scrollTop = 0;
  }

  function close(byHand) {
    const row = rows.find((one) => one.classList.contains('selected'));
    turn += 1;
    side.hidden = true;
    side.removeAttribute('aria-busy');
    chosen.replaceChildren();
    mark(null);
    if (!byHand) return;
    remember(true);
    if (row) linkOf(row).focus();
  }

  /* The one that was open when the reader left, or the first: whoever waits longest. */
  function begin() {
    if (!beside.matches || !side.hidden) return;
    const asked = new URL(window.location.href).searchParams.get('open');
    const row = rows.find((one) => one.dataset.ref === asked) || (wasClosed() ? null : rows[0]);
    if (row) open(row, 'first');
  }

  for (const row of rows) {
    row.addEventListener('click', (event) => {
      if (!beside.matches || event.target.closest('a, button') || String(window.getSelection())) return;
      remember(false);
      open(row, '1');
    });
  }
  document.getElementById('ttrClose').addEventListener('click', () => close(true));
  side.addEventListener('keydown', (event) => {
    if (event.key === 'Escape' && !event.defaultPrevented) close(true);
  });
  beside.addEventListener('change', begin);
  begin();
})();
