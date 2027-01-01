/* Timetable Workspace — its two side panes.

   Each pane is open or collapsed to a rail that still shows its count. The
   user's choice is remembered on this device; with no choice yet, the
   required-sections list starts open where the page is at least 1200px wide
   (a day of the board stays at least 110px beside both panes), and the
   inspector starts open. `[` toggles the list and `]` the inspector, unless a
   field has the keyboard. The key typed decides; where a layout types another
   script's letter on those keys (ج and د on Arabic), their position does.
   Opening or collapsing the pane that has the keyboard (its rail, its list)
   keeps the keyboard in it: its collapse button, or its rail. A click on a card opens a collapsed
   inspector for that click only (event `tw:pane-request`), without changing
   the saved choice. Arabic mirrors the panes (the grid is in logical order);
   `[` and `]` keep their meaning: list, inspector. */
(function () {
  'use strict';
  const workspace = document.getElementById('twWorkspace');
  if (!workspace) return;
  const STORE = 'tw.workspace.panes';
  const AR = document.documentElement.lang === 'ar';
  const panes = {
    left: { el: document.getElementById('twLeft'), toggle: document.getElementById('twToggleLeft'),
      show: AR ? 'إظهار الشعب المطلوبة' : 'Show required sections',
      hide: AR ? 'إخفاء الشعب المطلوبة' : 'Hide required sections' },
    right: { el: document.getElementById('twRight'), toggle: document.getElementById('twToggleRight'),
      show: AR ? 'إظهار لوحة الفحص' : 'Show the inspector',
      hide: AR ? 'إخفاء لوحة الفحص' : 'Hide the inspector' },
  };

  let saved = {};
  try { saved = JSON.parse(window.localStorage.getItem(STORE) || '{}') || {}; } catch (_) { saved = {}; }
  const room = document.getElementById('main-content')?.clientWidth || 0;
  const wide = !room || room >= 1200;
  const state = {
    left: saved.left === 'open' || saved.left === 'collapsed' ? saved.left : (wide ? 'open' : 'collapsed'),
    right: saved.right === 'open' || saved.right === 'collapsed' ? saved.right : 'open',
  };

  function apply() {
    Object.entries(panes).forEach(([name, pane]) => {
      const open = state[name] === 'open';
      workspace.dataset[name] = state[name];
      if (pane.toggle) {
        pane.toggle.setAttribute('aria-pressed', String(open));
        pane.toggle.setAttribute('aria-label', open ? pane.hide : pane.show);
      }
    });
  }

  function set(name, value, { persist = true, focus = false } = {}) {
    if (!panes[name] || state[name] === value) return;
    state[name] = value;
    apply();
    if (persist) {
      try { window.localStorage.setItem(STORE, JSON.stringify(state)); } catch (_) { /* per-device convenience only */ }
    }
    if (focus) {
      // Keep the keyboard where the pane now is: its collapse button when it
      // opens, its rail when it closes.
      const pane = panes[name].el;
      const target = value === 'open'
        ? pane?.querySelector('.tw-pane-collapse')
        : pane?.querySelector('.tw-rail');
      target?.focus();
    }
  }
  const toggle = (name, focus) => set(name, state[name] === 'open' ? 'collapsed' : 'open', { focus });

  document.querySelectorAll('[data-pane-toggle]').forEach(button => {
    button.addEventListener('click', () => toggle(button.dataset.paneToggle, true));
  });
  panes.left.toggle?.addEventListener('click', () => toggle('left', false));
  panes.right.toggle?.addEventListener('click', () => toggle('right', false));

  document.addEventListener('keydown', event => {
    // A non-Latin letter on the bracket keys (Arabic, Hebrew's letters,
    // Cyrillic): their position. A Latin letter there (German ü) is typing.
    const otherScript = /^\p{L}$/u.test(event.key) && !/^\p{Script=Latin}$/u.test(event.key) && !event.shiftKey;
    const side = event.key === '[' ? 'left' : event.key === ']' ? 'right'
      : otherScript && event.code === 'BracketLeft' ? 'left'
        : otherScript && event.code === 'BracketRight' ? 'right' : '';
    if (!side || event.repeat || event.isComposing || event.ctrlKey || event.metaKey || event.altKey) return;
    const target = event.target;
    if (target && (target.isContentEditable || /^(INPUT|TEXTAREA|SELECT)$/.test(target.tagName))) return;
    if (document.querySelector('dialog[open], .dlg-backdrop')) return;
    event.preventDefault();
    const holds = panes[side].el && panes[side].el.contains(document.activeElement);
    toggle(side, holds);
  });

  window.addEventListener('tw:pane-request', event => {
    const { pane, open } = event.detail || {};
    if (open && state[pane] === 'collapsed') set(pane, 'open', { persist: false });
  });

  apply();
})();
