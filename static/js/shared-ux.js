/**
 * Shared UX utilities — Advisor Portal
 * Loading bar, wireSortableTable, debounce
 */

/* ── Loading bar (watches disabled buttons with loading text) ── */
(function () {
  const bar = document.createElement('div');
  bar.id = 'ux-loading-bar';
  document.body.prepend(bar);
  const LOADING = [
    'loading...', 'running...', 'parsing...', 'inserting...',
    'saving...', 'checking...', 'loading', 'running', 'جارٍ',
  ];
  /* A page may mark a button of its own; only the marks made here are taken away here. */
  const marked = new WeakSet();
  function applyLoading(btn) {
    if (!btn || btn.classList.contains('btn-close') || btn.classList.contains('ux-toast-close')) return;
    const txt = (btn.textContent || '').trim().toLowerCase();
    if (btn.disabled && LOADING.some(t => txt.startsWith(t))) {
      if (!btn.classList.contains('ux-loading')) { btn.classList.add('ux-loading'); marked.add(btn); }
    } else if (marked.delete(btn)) btn.classList.remove('ux-loading');
  }
  const obs = new MutationObserver(() => {
    document.querySelectorAll('main button').forEach(applyLoading);
    bar.classList.toggle('active', !!document.querySelector('main .ux-loading'));
  });
  const main = document.querySelector('main');
  if (main) obs.observe(main, { attributes: true, attributeFilter: ['disabled'], subtree: true, childList: true });
})();

/* ── Sortable table wiring ──
 * The rows in the table are reordered, unless the page passes `onSort`: a table
 * that shows one page of a longer list has to sort the list, not the page.
 * `onSort({ key, dir })` gets the header's `data-sort-key` and 'asc' | 'desc'. */
function clearTableSort(table) {
  table.querySelectorAll('thead th[data-sort]').forEach(h => {
    h.removeAttribute('data-dir');
    h.setAttribute('aria-sort', 'none');
  });
}

function wireSortableTable(tableId, { onSort = null } = {}) {
  const table = document.getElementById(tableId);
  if (!table) return;
  const headers = table.querySelectorAll('thead th[data-sort]');
  headers.forEach((th) => {
    /* The header's place in its ROW, not among the sortable headers: with a
       checkbox column first the two differ by one, and every header sorted by
       the column before its own. */
    const idx = th.cellIndex;
    th.style.cursor = 'pointer';
    th.setAttribute('tabindex', '0');
    th.setAttribute('aria-sort', 'none');
    function doSort() {
      const asc = th.getAttribute('data-dir') !== 'asc';
      const mark = () => {
        clearTableSort(table);
        th.setAttribute('data-dir', asc ? 'asc' : 'desc');
        th.setAttribute('aria-sort', asc ? 'ascending' : 'descending');
      };
      if (onSort) {
        mark();
        onSort({ key: th.dataset.sortKey, dir: asc ? 'asc' : 'desc' });
        return;
      }
      const tbody = table.querySelector('tbody');
      if (!tbody) return;
      const rows = Array.from(tbody.querySelectorAll('tr'));
      /* A spanning cell is never a data row: an empty state, a detail row, or a
         `.table-group-row` subhead. `th[colspan]` matters as much as `td[colspan]`
         — a group row's only child is a `th`, so without this it survived the
         `children.length > idx` guard for column 0 and got sorted as data. */
      const validRows = rows.filter(r => r.children.length > idx && !r.querySelector('td[colspan], th[colspan]'));
      if (!validRows.length) return;
      /* A grouped table keeps its groups: sorting reorders the rows INSIDE each
         `.table-group-row` section rather than flattening the table, so a
         subhead never ends up labelling rows that left its group — and there is
         no state the user cannot get back out of. An ungrouped table is simply
         one section with no head. */
      const sections = [];
      let section = { head: null, rows: [] };
      rows.forEach((r) => {
        if (r.classList.contains('table-group-row')) {
          sections.push(section);
          section = { head: r, rows: [] };
        } else {
          section.rows.push(r);
        }
      });
      sections.push(section);
      const isNum = th.dataset.sort === 'num';
      const compare = (a, b) => {
        const av = a.children[idx]?.textContent?.trim() || '';
        const bv = b.children[idx]?.textContent?.trim() || '';
        if (isNum) {
          /* "—" is no value, not a small one: it stays last both ways. (As NaN
             it made the comparison meaningless and the order arbitrary.) */
          const an = parseFloat(av), bn = parseFloat(bv);
          if (Number.isNaN(an) || Number.isNaN(bn)) return Number(Number.isNaN(an)) - Number(Number.isNaN(bn));
          return asc ? an - bn : bn - an;
        }
        return asc ? av.localeCompare(bv, undefined, { numeric: true }) : bv.localeCompare(av, undefined, { numeric: true });
      };
      mark();
      /* Re-append section by section; handle detail/companion rows */
      const detailRows = rows.filter(r => r.classList.contains('ap-detail-row') || r.querySelector('td[colspan], th[colspan]'));
      /* A Set, not `validRows.includes`: this runs per click on every sorted
         table in the app, and the linear scan made it quadratic in row count. */
      const isData = new Set(validRows);
      sections.forEach((sec) => {
        if (sec.head) tbody.appendChild(sec.head);
        const sortable = sec.rows.filter(r => isData.has(r));
        sortable.sort(compare);
        sortable.forEach(r => {
          tbody.appendChild(r);
          const next = r.nextElementSibling;
          if (next && detailRows.includes(next)) tbody.appendChild(next);
        });
      });
    }
    th.addEventListener('click', doSort);
    th.addEventListener('keydown', e => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); doSort(); } });
  });
}

/* ── Debounce helper ── */
function debounce(fn, ms = 250) {
  let t;
  return function (...args) { clearTimeout(t); t = setTimeout(() => fn.apply(this, args), ms); };
}

/**
 * Wire a table for mobile card layout.
 *
 * On ≤768px the CSS class `.mobile-cards` transforms table rows into stacked
 * card layouts.  This helper adds the necessary `data-label` attributes to
 * every `<td>` and applies CSS utility classes (`mc-primary`, `mc-actions`,
 * `mc-hide`) based on the provided options.
 *
 * A MutationObserver is used so dynamically-rendered rows are also tagged.
 *
 * @param {string}   tableId              - DOM id of the <table>.
 * @param {Object}   opts
 * @param {string[]} opts.labels          - Label text for each column index.
 * @param {number[]} [opts.primaryCols]   - Column indices that span full width.
 * @param {number[]} [opts.hideCols]      - Column indices hidden on mobile.
 * @param {number}   [opts.actionCol]     - Column index for the actions cell.
 */
function wireMobileCards(tableId, opts) {
  const table = document.getElementById(tableId);
  if (!table) return;

  const labels      = opts.labels      || [];
  const primaryCols = new Set(opts.primaryCols || []);
  const hideCols    = new Set(opts.hideCols    || []);
  const actionCol   = opts.actionCol   ?? -1;

  function tagRow(tr) {
    const cells = tr.querySelectorAll('td');
    cells.forEach((td, i) => {
      /* A spanning cell is a message ("Loading…", "No match"), not column i. As
         column 0, usually the hidden checkbox, it was hidden on every phone. */
      if (td.colSpan > 1) return;
      if (labels[i]) td.setAttribute('data-label', labels[i]);
      td.classList.toggle('mc-primary', primaryCols.has(i));
      td.classList.toggle('mc-hide',    hideCols.has(i));
      td.classList.toggle('mc-actions', i === actionCol);
    });
  }

  /* Tag existing rows */
  table.querySelectorAll('tbody tr').forEach(tagRow);

  /* Add the CSS hook class */
  table.classList.add('mobile-cards');

  /* Observe for dynamically added rows */
  const tbody = table.querySelector('tbody');
  if (tbody) {
    new MutationObserver(muts => {
      muts.forEach(m => m.addedNodes.forEach(n => {
        if (n.nodeType === 1 && n.tagName === 'TR') tagRow(n);
      }));
    }).observe(tbody, { childList: true });
  }
}

/* ── Searchable picker ──
 * A combobox over the system's typeahead list (`.im-ac` > field + `.im-ac-panel`,
 * styles in global.css). The field shows the current choice; a click opens the
 * whole list, typing narrows it, and leaving without a choice puts the text back.
 *
 * @param {HTMLInputElement} input  - role="combobox", aria-controls = the panel.
 * @param {HTMLElement}      panel  - `.im-ac-panel`, role="listbox", hidden.
 * @param {Object}   opts
 * @param {Function} opts.find      - (query) => items; '' asks for all of them.
 * @param {Function} opts.render    - (item) => safeHtml for one option.
 * @param {Function} opts.pick      - (item) => void, on a choice.
 * @param {Function} opts.current   - () => the text of the current choice.
 * @param {Function} opts.isCurrent - (item) => bool: where the whole list opens.
 * @param {string}   opts.empty     - said when nothing matches.
 */
function wireSearchPicker(input, panel, { find, render, pick, current, isCurrent, empty }) {
  let items = [];
  let active = -1;

  function close() {
    panel.hidden = true;
    active = -1;
    input.setAttribute('aria-expanded', 'false');
    input.removeAttribute('aria-activedescendant');
  }

  function open(query) {
    items = find(query);
    active = -1;
    input.removeAttribute('aria-activedescendant');
    panel.innerHTML = String(items.length
      ? safeHtml`${items.map((item, i) => safeHtml`<div class="im-ac-opt" role="option" id="${panel.id}-${i}" data-index="${i}" aria-selected="false">${render(item)}</div>`)}`
      : safeHtml`<div class="im-ac-empty">${empty}</div>`);
    panel.scrollTop = 0;
    panel.hidden = false;
    input.setAttribute('aria-expanded', 'true');
  }

  function activate(index) {
    const options = panel.querySelectorAll('[role="option"]');
    if (!options.length) return;
    active = (index + options.length) % options.length;
    options.forEach((o, i) => {
      o.classList.toggle('is-active', i === active);
      o.setAttribute('aria-selected', String(i === active));
    });
    input.setAttribute('aria-activedescendant', options[active].id);
    options[active].scrollIntoView({ block: 'nearest' });
  }

  function choose(item) {
    close();
    pick(item);
    input.value = current();
    input.select();
  }

  /* The whole list, opened where the current choice stands. */
  function openAll() {
    open('');
    const at = items.findIndex(isCurrent);
    if (at !== -1) activate(at);
  }

  input.addEventListener('focus', () => input.select());
  input.addEventListener('click', () => { if (panel.hidden) openAll(); });
  input.addEventListener('input', () => open(input.value));
  input.addEventListener('blur', () => { close(); input.value = current(); });
  input.addEventListener('keydown', (e) => {
    if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
      e.preventDefault();
      const step = e.key === 'ArrowDown' ? 1 : -1;
      if (panel.hidden) openAll();
      else activate(active === -1 && step === -1 ? -1 : active + step);
    } else if (e.key === 'Enter' && !panel.hidden) {
      e.preventDefault();
      /* With nothing marked, Enter takes the first match of what was typed. */
      const item = items[active === -1 ? 0 : active];
      if (item) choose(item);
    } else if (e.key === 'Escape' && !panel.hidden) {
      e.preventDefault();
      close();
      input.value = current();
      input.select();
    }
  });
  /* The field keeps the focus while the list is used, or its blur would close
     the list before the click lands. */
  panel.addEventListener('mousedown', e => e.preventDefault());
  panel.addEventListener('click', (e) => {
    const option = e.target.closest('[role="option"]');
    if (!option) return;
    choose(items[Number(option.dataset.index)]);
    input.blur();  // a tap is done with the field, and with the phone's keyboard
  });
}
