/* page-section-moves.js — the page of one section (core/section_move.html).
 *
 * The server draws the page, and every choice on it is a link or a field of one GET form. This
 * script keeps the reader's place: what a link to the same section or a changed field asks for is
 * fetched, and put where the old answer was, its students' weeks drawn (plan-week.js). A link to
 * anywhere else is an ordinary link, and so is every one of them when a fetch fails.
 */
(function () {
  'use strict';

  const root = document.getElementById('mvRoot');
  const status = document.getElementById('mvStatus');
  // The limit stands in the page's bar, and the rest of the answer under it.
  const bar = document.getElementById('mvTop');
  if (!root || !bar || !window.PlanWeek) return;
  // What scrolls is the page's main part, not the window.
  const scroller = root.closest('main') || document.documentElement;
  // The address of every section's page begins like this one's.
  const PAGES = window.location.pathname.replace(/[^/]+\/$/, '');
  const byId = (id) => (id ? document.getElementById(id) : null);

  /* On a phone the ways stand in a strip that moves sideways. One of them is brought into sight. */
  function bring(link) {
    const strip = link && link.closest('.mv-ways');
    if (!strip) return;
    const seen = strip.getBoundingClientRect();
    const way = link.closest('li').getBoundingClientRect();
    if (way.left < seen.left || way.right > seen.right) {
      strip.scrollLeft += (way.left + way.right - seen.left - seen.right) / 2;
    }
  }

  const bringCurrent = () => bring(root.querySelector('.mv-ways a[aria-current]'));

  /* A phone shows the weeks a day at a time (plan-week.css). Of two weeks it is the first day that
     is not the same in both, and of one the first with classes. */
  function openDay(both, day) {
    both.dataset.view = day === 'all' ? 'all' : 'day';
    both.querySelectorAll('.wk-day-b').forEach((button) => {
      button.setAttribute('aria-pressed', String(button.dataset.day === day));
    });
    both.querySelectorAll('.wk-day').forEach((part) => {
      part.toggleAttribute('data-on', part.dataset.day === day);
    });
  }

  function openDays() {
    root.querySelectorAll('.wk-both').forEach((both) => {
      const held = both.querySelector('.wk-day:has(.wk-dc)');
      const first = both.querySelector('.wk-day-b[data-changed]') || held;
      if (first) openDay(both, first.dataset.day);
    });
  }

  function formAddress() {
    const url = new URL(window.location.pathname, window.location.origin);
    for (const [key, value] of new FormData(byId('mvForm'))) {
      if (String(value).trim()) url.searchParams.set(key, String(value).trim());
    }
    return url;
  }

  const focus = (node) => {
    if (node) node.focus({ preventScroll: true });
  };

  /* Whoever is on a link or in a field stays there, with what they typed meanwhile, although
     another one takes its place. On the way back what was typed stays behind. */
  function keepFocus(back) {
    const { id, value } = document.activeElement || {};
    return () => {
      const same = [root, bar].some((part) => part.contains(byId(id))) ? byId(id) : null;
      if (same && !back && same.matches('input')) same.value = value;
      focus(same);
    };
  }

  const address = () => window.location.pathname + window.location.search;
  let shown = address();
  let turn = 0;

  /* Put the page at `url` in place of this one's content. `after` is called once it stands. */
  async function open(url, after, back) {
    turn += 1;
    const mine = turn;
    root.setAttribute('aria-busy', 'true');
    let fresh = [];
    try {
      const response = await fetch(url, { credentials: 'same-origin', headers: { Accept: 'text/html' } });
      // Signed out meanwhile, or no longer there: the server's own page says so.
      if (response.ok && !response.redirected) {
        const page = new DOMParser().parseFromString(await response.text(), 'text/html');
        fresh = [root, bar].map((part) => page.getElementById(part.id)).filter(Boolean);
      }
    } catch (_error) {
      fresh = [];
    }
    if (mine !== turn) return;
    if (fresh.length < 2) {
      window.location.assign(url);
      return;
    }
    // Read without scripts, the buttons for a page without scripts are real ones.
    fresh.forEach((part) => part.querySelectorAll('noscript').forEach((node) => node.remove()));
    const refocus = keepFocus(back);
    const top = scroller.scrollTop;
    if (!back && url.href !== window.location.href) {
      window.history.replaceState({ top }, '');
      window.history.pushState(null, '', url);
    }
    shown = address();
    [root, bar].forEach((part, index) => part.replaceChildren(...fresh[index].childNodes));
    root.removeAttribute('aria-busy');
    window.PlanWeek.draw(root);
    window.UXControls?.wire?.(root);
    openDays();
    bringCurrent();
    // For a moment the page was too short to be scrolled, so the browser went to its top.
    scroller.scrollTop = top;
    refocus();
    if (status) status.textContent = '';
    after();
  }

  /* Whether the chosen student stands under the list instead of beside it. */
  function stacked() {
    const card = byId('mvCard');
    const list = card && card.parentElement.firstElementChild;
    return Boolean(card) && list.getBoundingClientRect().bottom <= card.getBoundingClientRect().top;
  }

  function show(title) {
    focus(title);
    if (title) title.scrollIntoView({ block: 'start' });
  }

  function say(node) {
    if (status && node) status.textContent = node.textContent.replace(/\s+/g, ' ').trim();
  }

  /* What is shown now: the group with its number of students, or the way that was chosen. */
  const sayWhere = () => say(root.querySelector('.mv-tabs a[aria-current], .mv-ways a[aria-current]'));

  /* Where the eye goes after a link: to what it was pressed for. */
  function followed(link) {
    const { id } = link;
    if (link.closest('[data-more]')) {
      // The rest of a list follows what was there: the reader goes on where they were.
      const { more } = link.closest('[data-more]').dataset;
      const before = root.querySelectorAll(more).length;
      return () => {
        const next = root.querySelectorAll(more)[before];
        focus(next);
        bring(next);
      };
    }
    if (link.closest('#mvCard')) return () => show(byId('mvCardTitle'));
    if (id === 'mvNeedClear') return () => focus(byId('mvNeedField'));
    if (!id) return () => show(byId('mvWaysTitle') || byId('mvWhoTitle'));
    if (!id.startsWith('mvStudent-')) return sayWhere;
    return () => {
      const title = byId('mvCardTitle');
      if (stacked()) show(title);
      else say(title);
    };
  }

  /* A student's whole row is pressed like their name. Not so their number with a mouse, because
     it is there to be copied, and not while words in the row are being marked. */
  function linkAt(event) {
    const { target } = event;
    const link = target.closest('a[href]');
    const copied = target.closest('.mv-id') && event.pointerType !== 'touch';
    if (link || copied || String(window.getSelection() || '')) return link;
    const row = target.closest('.mv-list tbody tr');
    return row && row.querySelector('a[href]');
  }

  root.addEventListener('click', (event) => {
    const day = event.target.closest('.wk-day-b');
    if (day) openDay(day.closest('.wk-both'), day.dataset.day);
    const link = linkAt(event);
    if (!link || event.button !== 0) return;
    const url = new URL(link.href);
    if (url.origin !== window.location.origin || !/^\d+\/$/.test(url.pathname.replace(PAGES, ''))) return;
    // A limit that was typed a moment ago counts, although the link was drawn before it.
    const limit = byId('mvLimit').value.trim();
    if (limit) url.searchParams.set('limit', limit);
    else url.searchParams.delete('limit');
    link.href = url.href;
    // Another section, another tab or another window: the browser goes there itself.
    if (url.pathname !== window.location.pathname) return;
    if (event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
    event.preventDefault();
    url.hash = '';
    // Not every browser does so by itself, and a row is not its link.
    focus(link);
    open(url, followed(link));
  });

  [root, bar].forEach((part) => part.addEventListener('change', (event) => {
    if (event.target.matches('[data-applies]')) open(formAddress(), sayWhere);
  }));

  root.addEventListener('submit', (event) => {
    event.preventDefault();
    const url = formAddress();
    // Another student may have another answer: which part to show is decided afresh.
    const asked = document.activeElement !== byId('mvLimit');
    if (asked) url.searchParams.delete('show');
    open(url, () => {
      if (asked) say(byId('mvSay') || byId('mvNeedError'));
      else sayWhere();
    });
  });

  window.addEventListener('popstate', (event) => {
    // Going to a place on the page is told in the same way, and changes nothing.
    if (address() === shown) return;
    const top = event.state ? event.state.top : 0;
    const goBack = () => {
      scroller.scrollTop = top;
      sayWhere();
    };
    open(new URL(window.location.href), goBack, true);
  });

  openDays();
  bringCurrent();
  // Firefox gives the strip its full width only after the page's scripts have run.
  window.addEventListener('load', bringCurrent);
})();
