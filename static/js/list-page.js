/* list-page.js: what the pages that are a list have in common.

   1. THE FILTERS. A tick of the search form (`form.page-find`, also one that stands elsewhere and
      names the form) narrows the list at once, and an emptied search widens it again. The fields of
      a `details.fb-more` wait for their button. The key "/" goes to the search.

   2. ONE OF THE LIST, BESIDE IT. The list says `data-beside="KEY"` and each row `data-ref`; the
      panel is partials/beside.html with the same key. On a computer a pressed row opens there: the
      panel is filled from the row's own page (the first link of the row leads to it), which the
      server is asked for with `?beside=1`, with the element that says `data-beside-part`. What is
      said of one is so said once, by the server. Without room for the panel, or without this
      script, a row leads to its page, and the name in a row always does.
      The list opens the one that was open when the reader left (`?open=` in the address), or its
      first row, which the server is told (`?beside=first`: nobody has pressed it yet); a reader who
      closed the panel finds it closed the next time.
      What was typed there and not sent stays with its row while others are looked at, and also when
      the list is read again: after another one was saved, or when it is narrowed (takeBegun,
      shared-utils.js). Its form then still names the version its reader had before them, so where
      somebody changed that one meanwhile, the server says so and nothing is done.
      A page that does more with a part listens for `beside:open` on the panel.

   3. THE TICKS. Where the rows have an `input[name="pick"]`, the tick in the head of their column
      (`data-pick-all`, there only with this script) ticks them all, and the foot says how many are
      ticked (`data-selected-count`). */
'use strict';

(() => {
  // ── the filters ──
  const form = document.querySelector('form.page-find');
  const field = form?.querySelector('input[type="search"]');
  if (form) {
    const own = [...form.elements].filter((one) => !one.closest('.fb-more'));
    own.filter((one) => one.type === 'checkbox').forEach((tick) => {
      tick.addEventListener('change', () => form.requestSubmit());
    });
    field?.addEventListener('search', () => { if (!field.value && field.defaultValue) form.requestSubmit(); });
    // Back at this page, the browser may still have the tick that led away from it.
    window.addEventListener('pageshow', (event) => { if (event.persisted) form.reset(); });
  }
  if (field) {
    document.addEventListener('keydown', (event) => {
      if (event.key !== '/' || event.ctrlKey || event.metaKey || event.altKey || event.defaultPrevented) return;
      if (event.target.closest('input, textarea, select, [contenteditable], dialog')) return;
      event.preventDefault();
      field.focus();
      field.select();
    });
  }
  // The rest of the filters: a press outside puts them away, and so does Escape.
  for (const more of document.querySelectorAll('details.fb-more')) {
    document.addEventListener('pointerdown', (event) => { if (more.open && !more.contains(event.target)) more.open = false; });
    more.addEventListener('keydown', (event) => {
      if (event.key !== 'Escape' || !more.open) return;
      event.preventDefault();
      more.open = false;
      more.querySelector('summary').focus();
    });
  }

  // ── one of the list, beside it ──
  const room = window.matchMedia('(min-width: 1025px)');

  function beside(list, panel) {
    const KEY = `list-beside:${list.dataset.beside}`;
    const inside = panel.querySelector('.beside-in');
    const rows = [...list.querySelectorAll('[data-ref]')];
    const kept = new Map(); // row -> { part, pressed }
    let turn = 0;

    const linkOf = (row) => row.querySelector('a[href]');
    const remember = (closed) => {
      try {
        if (closed) localStorage.setItem(KEY, 'closed'); else localStorage.removeItem(KEY);
      } catch (_error) { /* Nothing is kept in this browser. */ }
    };
    const wasClosed = () => {
      try { return localStorage.getItem(KEY) === 'closed'; } catch (_error) { return false; }
    };
    /* Something typed or chosen in it and not sent yet. */
    const FIELDS = 'textarea, select, input:not([type="hidden"], [type="password"], [type="file"])';
    const fieldsOf = (part) => [...part.querySelectorAll(FIELDS)];
    const isTick = (one) => one.matches('[type="checkbox"], [type="radio"]');
    const holds = (one) => (isTick(one) ? one.checked : one.value);
    const cameWith = (one) => {
      if (isTick(one)) return one.defaultChecked;
      if (!one.matches('select')) return one.defaultValue;
      // Where no option is marked, the first one is what it came with.
      return ([...one.options].findLast((each) => each.defaultSelected) || one.options[0])?.value ?? '';
    };
    const changed = (one) => holds(one) !== cameWith(one);
    const begun = (part) => fieldsOf(part).some(changed);

    /* ── and over a new reading of the list ── */
    const fieldAt = (one) => (one.id ? `#${CSS.escape(one.id)}`
      : `[name="${CSS.escape(one.name)}"]${isTick(one) ? `[value="${CSS.escape(one.value)}"]` : ''}`);
    /* The version its form sends with it. A part that is not on the page knows no form="…". */
    const versionOf = (one, part) => (one.form || part.querySelector(`form[id="${CSS.escape(one.getAttribute('form') || '')}"]`))
      ?.elements.namedItem('version');
    const begunOn = takeBegun(`list:${list.dataset.beside}`); // what the row is called -> its fields

    function putBack(row, part) {
      for (const [where, what, was, seen] of begunOn[row.dataset.ref]?.fields || []) {
        const field = part.querySelector(where);
        // Not over what somebody else has saved in it since.
        if (!field || cameWith(field) !== was) continue;
        if (isTick(field)) field.checked = what; else field.value = what;
        const version = versionOf(field, part);
        if (version && seen) version.value = seen;
        for (let fold = field.closest('details'); fold; fold = fold.parentElement.closest('details')) fold.open = true;
      }
      delete begunOn[row.dataset.ref];
    }

    let sent = null; // the form that is on its way: its words are not begun any more
    panel.addEventListener('submit', (event) => { sent = event.defaultPrevented ? null : event.target; });
    window.addEventListener('pagehide', () => {
      const left = { ...begunOn };
      for (const [row, { part }] of kept) {
        const fields = fieldsOf(part).filter((one) => !(sent && one.form === sent) && changed(one))
          .map((one) => [fieldAt(one), holds(one), cameWith(one), versionOf(one, part)?.value]);
        if (fields.length) left[row.dataset.ref] = { at: Date.now(), fields };
      }
      leaveBegun(`list:${list.dataset.beside}`, left);
    });

    function mark(row) {
      for (const other of rows) other.classList.toggle('selected', other === row);
      const url = new URL(window.location.href);
      if (row) url.searchParams.set('open', row.dataset.ref); else url.searchParams.delete('open');
      window.history.replaceState(window.history.state, '', url);
    }

    async function read(row, how) {
      const url = new URL(linkOf(row).href);
      url.searchParams.set('beside', how);
      const response = await fetch(url, { credentials: 'same-origin', headers: { Accept: 'text/html' } });
      if (!response.ok || response.redirected) return null;
      const part = new DOMParser().parseFromString(await response.text(), 'text/html').querySelector('[data-beside-part]');
      // Read without scripts, the words for a page without scripts are real ones.
      part?.querySelectorAll('noscript').forEach((node) => node.remove());
      return part;
    }

    /* `pressed`: by the reader; or else the list shows it by itself. */
    async function open(row, pressed) {
      turn += 1;
      const mine = turn;
      mark(row);
      panel.hidden = false;
      const had = kept.get(row);
      let part = had?.part;
      if (!had || (pressed && !had.pressed)) {
        panel.setAttribute('aria-busy', 'true');
        let fresh = null;
        try { fresh = await read(row, pressed ? '1' : 'first'); } catch (_error) { /* No answer. */ }
        if (mine !== turn) return;
        panel.removeAttribute('aria-busy');
        if (!fresh && !part) {
          // Signed out, or no longer theirs: its own page says which.
          if (pressed) window.location.assign(linkOf(row).href); else close(false);
          return;
        }
        if (fresh && !(part && begun(part))) {
          part = document.importNode(fresh, true);
          putBack(row, part);
        }
        kept.set(row, { part, pressed });
      }
      inside.replaceChildren(part);
      panel.scrollTop = 0;
      if (window.PlanWeek) window.PlanWeek.draw(part);
      panel.dispatchEvent(new CustomEvent('beside:open', { detail: { row, part, pressed } }));
    }

    function close(byHand) {
      const row = rows.find((one) => one.classList.contains('selected'));
      turn += 1;
      panel.hidden = true;
      panel.removeAttribute('aria-busy');
      inside.replaceChildren();
      mark(null);
      if (!byHand) return;
      remember(true);
      if (row) linkOf(row).focus();
    }

    function begin() {
      if (!room.matches || !panel.hidden) return;
      const asked = new URL(window.location.href).searchParams.get('open');
      const row = rows.find((one) => one.dataset.ref === asked) || (wasClosed() ? null : rows[0]);
      if (!row) return;
      open(row, false);
      if (row !== rows[0]) row.scrollIntoView({ block: 'nearest' });
    }

    for (const row of rows) {
      row.addEventListener('click', (event) => {
        if (!room.matches || event.target.closest('a, button, input, label, select') || String(window.getSelection())) return;
        remember(false);
        open(row, true);
      });
    }
    panel.querySelector('.beside-close').addEventListener('click', () => close(true));
    panel.addEventListener('keydown', (event) => {
      if (event.key === 'Escape' && !event.defaultPrevented) close(true);
    });
    room.addEventListener('change', begin);
    begin();
  }

  for (const panel of document.querySelectorAll('[data-beside-of]')) {
    const list = document.querySelector(`[data-beside="${panel.dataset.besideOf}"]`);
    if (list) beside(list, panel);
  }

  // ── the ticks ──
  for (const all of document.querySelectorAll('[data-pick-all]')) {
    const pane = all.closest('.list-pane');
    const picks = [...pane.querySelectorAll('input[name="pick"]')];
    const count = pane.querySelector('[data-selected-count]');
    const sync = () => {
      const ticked = picks.filter((box) => box.checked).length;
      all.checked = ticked > 0 && ticked === picks.length;
      all.indeterminate = ticked > 0 && ticked < picks.length;
      if (count) count.textContent = String(ticked);
    };
    for (const one of [all, count]) one?.closest('[hidden]')?.removeAttribute('hidden');
    all.addEventListener('change', () => { for (const box of picks) box.checked = all.checked; sync(); });
    for (const box of picks) box.addEventListener('change', sync);
    // The browser's own button brings the page back with its ticks.
    window.addEventListener('pageshow', sync);
    sync();
  }
})();
