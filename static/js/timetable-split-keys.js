/* Split view from the keyboard.

   A pane's timetables are one Tab stop (UXControls.roving, as on the main
   workspace): the arrow keys go through the days and the times, Enter or Space
   does what a click there does, and a redraw keeps the keyboard on the same
   class. Enter on the class that is already selected picks it up: Enter on
   another time then puts it there through the page's own drop, so the request
   is the one a drag sends, and Escape leaves it where it is.

   The page draws a pane as before and then calls `dress(idx)`: the roles, the
   names and the stops go on after the drawing. `start(page)` takes what the
   page lends (SPLIT_KEYS in page-timetable-workspace-split.js). */
window.TimetableSplitKeys = (() => {
  'use strict';

  const WORDS = {
    en: {
      days: ['Sunday', 'Monday', 'Tuesday', 'Wednesday', 'Thursday'], comma: ', ',
      week: 'Week', lect: 'Lectures', english: 'English', lab: 'Labs',
      room: room => `room ${room}`, locked: 'locked', clash: 'clash', free: 'free', blocked: 'blocked',
      selected: name => `${name} is selected. Enter again: move it.`,
      carried: name => `Moving ${name}: choose a time with the arrow keys. Enter: put it there. Esc: leave it where it is.`,
      aimed: (name, time) => `Moving ${name} to ${time}. Enter: put it there.`,
      left: name => `${name} stays where it is.`,
      isLocked: name => `${name} is locked. Press L to unlock it, then move it.`,
      nobody: 'No class at this time.',
    },
    ar: {
      days: ['الأحد', 'الاثنين', 'الثلاثاء', 'الأربعاء', 'الخميس'], comma: '، ',
      week: 'الأسبوع', lect: 'المحاضرات', english: 'الإنجليزية', lab: 'المعامل',
      room: room => (/UNASSIGNED/i.test(room) ? 'بلا قاعة' : `قاعة ${room}`), locked: 'مقفلة', clash: 'فيها تعارض', free: 'وقت خالٍ', blocked: 'وقت محجوب',
      selected: name => `تم تحديد ${name}. اضغط Enter مرة أخرى لنقلها.`,
      carried: name => `نقل ${name}: اختر الوقت بالأسهم، ثم Enter لوضعها فيه، أو Esc لتبقى في مكانها.`,
      aimed: (name, time) => `نقل ${name} إلى ${time}. اضغط Enter لوضعها فيه.`,
      left: name => `بقيت ${name} في مكانها.`,
      isLocked: name => `${name} مقفلة. اضغط L لفتح القفل، ثم انقلها.`,
      nobody: 'لا توجد شعبة في هذا الوقت.',
    },
  };

  function start(page) {
    const roving = window.UXControls?.roving;
    if (!roving) return null;
    const AR = (typeof LANGUAGE_CODE === 'string' ? LANGUAGE_CODE : document.documentElement.lang) === 'ar';
    const W = WORDS[AR ? 'ar' : 'en'];
    const isolate = text => (AR ? page.isolate(text) : text);
    const hint = document.getElementById('twsGridKeys');
    const said = document.getElementById('twsGridSaid');
    const navs = new Map(); // a pane's element → its stops
    let typed = false; // the last input was a key
    let last = null; // what had the keyboard last, and in which pane
    let carried = null; // the class picked up: { id, name, pane, row } (row: of a week, where it would go)

    const paneOf = cell => cell.closest('.tws-pane');
    const idxOf = cell => Number(paneOf(cell).dataset.idx);
    const idOf = cell => Number(cell.dataset.placementId) || 0; // 0: a free time
    const labelOf = cell => isolate(cell.querySelector('.cid').textContent.trim());
    const kindOf = cell => ['week', 'english', 'lab'].find(kind => cell.closest(`.${kind}-grid`)) || 'lect';
    // Said to a screen reader and shown beside the keys.
    const say = text => {
      if (said) said.textContent = text;
      if (hint && text) hint.hidden = false;
    };

    /* What a screen reader calls a cell: its class with the class's own time and room, or a free time. */
    function nameOf(cell) {
      const has = name => cell.classList.contains(name);
      const id = idOf(cell);
      const row = id ? page.row(idxOf(cell), id) : null;
      const [start, end] = row ? [row.start_time, row.end_time] : [cell.dataset.start, cell.dataset.end];
      const when = `${W.days[page.days.indexOf(cell.dataset.day)]} ${isolate(`${start}–${end}`)}`;
      if (!id) return [when, has('blocked') ? W.blocked : W.free].join(W.comma);
      const policy = window.TimetableMeetingPolicy;
      const room = policy?.isEnglish(row) ? policy.roomLabel(row, AR) : row?.room && W.room(isolate(row.room));
      return [labelOf(cell), when, room, cell.querySelector('.cboard')?.textContent,
        has('locked') && W.locked, (has('clash') || has('week-clash')) && W.clash].filter(Boolean).join(W.comma);
    }

    /* The selected class is told to a screen reader too. */
    const mark = () => document.querySelectorAll('.tws-pane .cell.selected, .tws-pane .cell[aria-current]').forEach(cell =>
      (cell.classList.contains('selected') ? cell.setAttribute('aria-current', 'true') : cell.removeAttribute('aria-current')));

    function dress(idx) {
      const pane = page.pane(idx);
      if (!pane) return;
      const about = pane.querySelector('.pane-status > span:nth-child(2)')?.textContent;
      const role = (selector, name) => pane.querySelectorAll(`.block-grid ${selector}`).forEach(node => node.setAttribute('role', name));
      // A day's or a period's name; in block mode it is a button (syncBlockHeads), inside its heading then.
      const heading = (selector, name) => pane.querySelectorAll(`.block-grid ${selector}`).forEach(head => {
        const button = head.getAttribute('role') === 'button';
        if (button && !head.closest('.tws-head')) {
          const box = document.createElement('div');
          box.className = 'tws-head';
          head.replaceWith(box);
          box.append(head);
        }
        head.closest('.tws-head')?.setAttribute('role', button ? name : 'none');
        if (!button) head.setAttribute('role', name);
      });
      pane.querySelectorAll('.block-grid').forEach(grid => {
        grid.setAttribute('role', 'grid');
        grid.setAttribute('aria-label', [about, W[kindOf(grid)]].filter(Boolean).join(' · '));
        // (Chrome makes a Tab stop of a table that scrolls when nothing in it is one.)
        grid.tabIndex = -1;
      });
      role('.week-rows', 'rowgroup');
      role('.pane-ruler', 'row');
      role('.slot-row', 'row');
      role('.cor', 'columnheader');
      heading('.dh', 'columnheader');
      heading('.slbl', 'rowheader');
      const keys = new Set();
      pane.querySelectorAll('.block-grid .cell').forEach(cell => {
        // Classes that share a cell are stops inside it.
        const slot = cell.closest('.week-slot');
        slot?.setAttribute('role', 'gridcell');
        cell.setAttribute('role', slot ? 'button' : 'gridcell');
        (slot || cell).dataset.uxCol = page.days.indexOf(cell.dataset.day);
        // (A week draws a lab once more among its lab times.)
        const key = idOf(cell) ? `placement:${idOf(cell)}` : `cell:${kindOf(cell)}:${cell.dataset.day}:${cell.dataset.start}`;
        cell.dataset.focusKey = keys.has(key) ? `${key}:again` : key;
        keys.add(key);
        cell.setAttribute('aria-label', nameOf(cell));
      });
      // Pressed by a click only until now: the labs' heading, and a tab that is no button.
      pane.querySelectorAll('[data-action="toggle-lab"], span.gtab[data-group]').forEach(head => {
        const labs = head.closest('.lab-block')?.querySelector('.block-grid');
        head.setAttribute('role', 'button');
        head.tabIndex = 0;
        if (labs) head.setAttribute('aria-expanded', String(labs.checkVisibility ? labs.checkVisibility() : !labs.closest('.collapsed')));
        else head.setAttribute('aria-pressed', String(head.classList.contains('on')));
      });
      mark();
      giveControlBack(pane, idx);
      if (navs.has(pane)) navs.get(pane).refresh();
      else navs.set(pane, stopsOf(pane));
    }

    /* The redraw took a control of the pane that had the keyboard (a tab, a
       button): its like gets it. A class or a time is found by its stop. */
    function giveControlBack(pane, idx) {
      if (last?.pane !== pane || last.node.isConnected || last.node.closest('.block-grid') || document.activeElement !== document.body) return;
      const { action } = last.node.dataset;
      const like = last.node.classList.contains('gtab') ? pane.querySelector('.gtab.on') : action && pane.querySelector(`[data-action="${action}"]`);
      if (like) like.focus({ preventScroll: true });
      else page.focusPane(idx);
    }

    function stopsOf(pane) {
      let nav = null;
      nav = roving(pane, {
        stop: '.cell',
        hint,
        // A free time that is gone holds the class just moved there. A pane
        // drawn first starts at its first class. A class that is gone ('')
        // leaves the keyboard at its place.
        initial: () => {
          const key = nav?.active() || '';
          if (key.startsWith('placement:')) return '';
          const chosen = pane.querySelector(`.cell[data-focus-key="placement:${page.state.selectedPlacementId}"]`);
          return (chosen || (key ? null : pane.querySelector('.cell.filled')))?.dataset.focusKey || '';
        },
        activate,
      });
      return nav;
    }

    function activate(cell) {
      if (lifted()) {
        if (idOf(cell) === carried.id && !timeAt(cell)) putDown();
        else drop(cell);
      } else if (cell.classList.contains('selected')) {
        pickUp(cell);
      } else {
        cell.click();
        if (cell.classList.contains('selected')) say(page.fixed(idOf(cell)) || W[cell.classList.contains('locked') ? 'isLocked' : 'selected'](labelOf(cell)));
      }
    }

    /* ── Moving a class ── */
    // It is carried only while it is still the class selected, on the page.
    const lifted = () => Boolean(carried) && String(carried.id) === String(page.state.selectedPlacementId) && Boolean(page.row(idxOf(carried.pane), carried.id));
    // Nothing is carried or said any more: the page calls it when the selection ends.
    function letGo() {
      carried = null;
      spot.remove();
      say('');
      mark();
    }
    function pickUp(cell) {
      const fixed = page.fixed(idOf(cell));
      if (fixed) { notify.warning(fixed); return; }
      if (cell.classList.contains('locked')) { notify.warning(W.isLocked(labelOf(cell))); return; }
      carried = { id: idOf(cell), name: labelOf(cell), pane: paneOf(cell), row: page.weekRow(idxOf(cell), idOf(cell)) };
      aim(cell);
    }
    /* A long class covers several rows of a week as one cell. A carried class
       can go to each of them, as under the pointer: `carried.row` is the one
       meant, said below the panes and shown inside the long class. */
    const spot = document.createElement('i');
    spot.className = 'carry-row';
    spot.setAttribute('aria-hidden', 'true');
    const rowsOf = cell => [...(cell.closest('.week-rows')?.querySelectorAll('.slot-row') || [])];
    const lineAt = cell => rowsOf(cell)[carried.row] || cell.closest('.slot-row');
    // The time the drop would use there; null: none (it stands there), or not known yet.
    const timeAt = cell => page.dropTime(idxOf(cell), cell, lineAt(cell).querySelector('.slbl').dataset, carried.id);
    function aim(cell) {
      const first = rowsOf(cell).indexOf(cell.closest('.slot-row'));
      const span = cell.closest('.week-slot')?.dataset.covers.split(' ').length || 1;
      const day = page.days.indexOf(cell.dataset.day);
      if (carried.row < first || carried.row >= first + span) carried.row = first;
      const time = timeAt(cell);
      say(time ? W.aimed(carried.name, `${W.days[day]} ${isolate(`${time.start}–${time.end}`)}`) : W.carried(carried.name));
      spot.remove();
      if (span < 2) return;
      spot.style.gridArea = `${carried.row + 1} / ${day + 2}`;
      cell.closest('.week-rows').append(spot);
      spot.scrollIntoView?.({ block: 'nearest', inline: 'nearest' });
    }
    // The arrows go through a week as a plain table then, each day's every row.
    function carryOn(event) {
      const [down, along] = { ArrowDown: [1, 0], ArrowUp: [-1, 0], ArrowRight: [0, 1], ArrowLeft: [0, -1] }[event.key] || [];
      const cell = document.activeElement?.closest('.week-rows .cell');
      if (down === undefined || !cell || !lifted() || event.ctrlKey || event.altKey || event.metaKey || event.shiftKey) return;
      const rows = rowsOf(cell);
      const row = carried.row + down;
      const day = page.days[page.days.indexOf(cell.dataset.day) + (AR ? -along : along)];
      // (A long class stands in the first of its rows.)
      const next = rows[row] && day && rows.slice(0, row + 1).reverse().map(line => line.querySelector(`.cell[data-day="${day}"]`)).find(Boolean);
      if (!next) return; // the week's edge: on as without a class
      event.preventDefault();
      event.stopPropagation();
      carried.row = row;
      if (next === cell) aim(cell);
      else navs.get(paneOf(cell)).active(next.dataset.focusKey, { focus: true });
    }
    function putDown() {
      if (!lifted()) return false;
      const { id, name, pane } = carried;
      letGo();
      navs.get(pane).active(`placement:${id}`, { focus: true });
      say(W.left(name));
      return true;
    }
    async function drop(cell) {
      const { id, pane } = carried;
      const idx = idxOf(pane);
      const line = lineAt(cell);
      letGo();
      // The drop reads the pointer's height in a week (weekRowAt): this row's.
      const row = line.querySelector('.slbl').getBoundingClientRect();
      await page.drop(idx, cell, {
        preventDefault() {},
        clientY: row.top + row.height / 2,
        dataTransfer: { getData: () => JSON.stringify({ type: 'move', placement_id: id, source_pane: idx }) },
      });
      const now = document.activeElement;
      if (now === document.body || pane.contains(now)) navs.get(pane).active(`placement:${id}`, { focus: true });
    }

    /* ── Who has the keyboard ── */
    document.addEventListener('keydown', event => { typed = true; if (carried) carryOn(event); }, true);
    document.addEventListener('pointerdown', () => {
      typed = false;
      last = null;
      if (carried) letGo();
    }, true);
    document.addEventListener('focusin', event => {
      const pane = event.target.closest('.tws-pane');
      const cell = event.target.closest('.tws-pane .block-grid .cell');
      // (A redraw that gives the keyboard back does not change what brought it here.)
      last = pane && { node: event.target, pane, typed: last?.pane === pane && !last.node.isConnected ? last.typed : typed };
      if (carried ? !cell : said?.textContent) letGo();
      if (cell && typed) page.describe(cell);
      if (cell && carried) aim(cell);
    });
    document.addEventListener('keydown', event => {
      const head = event.target.closest?.('.tws-pane [data-action="toggle-lab"], .tws-pane span.gtab[data-group]');
      if (!head || event.repeat || (event.key !== 'Enter' && event.key !== ' ')) return;
      event.preventDefault();
      head.click();
    });
    // What opens, hides or renames cells without a redraw.
    document.addEventListener('click', event => {
      if (event.target.closest?.('[data-action="toggle-lab"], #twsLabToggle, #twsBlockMode')) navs.forEach((_nav, pane) => dress(Number(pane.dataset.idx)));
    });

    /* What the page's keys (L, Delete) mean once a key brought the keyboard to a
       time of a grid: the class at that time and no other. null elsewhere, or
       when a click brought it there: the class selected is meant then.
       `refuse`: nothing there to lock or remove (no class, one of another
       board, or a class is carried). `lock`: the L key, by its place on an
       Arabic keyboard. */
    function target(event) {
      const cell = last?.typed ? document.activeElement?.closest('.tws-pane .block-grid .cell') : null;
      if (!cell) return null;
      let refuse = null;
      if (lifted()) refuse = () => {}; // what is said already says what to do
      else if (!idOf(cell)) refuse = () => say(W.nobody);
      else if (cell.classList.contains('away')) refuse = () => cell.click(); // says where to change it
      return { id: idOf(cell), idx: idxOf(cell), refuse,
        lock: event.key !== 'L' && !event.shiftKey && !event.ctrlKey && !event.altKey && !event.metaKey && window.UXControls.letterOf(event) === 'L' };
    }

    return { dress, mark, target, putDown, letGo };
  }

  return { start };
})();
