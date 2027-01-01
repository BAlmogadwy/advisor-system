/* page-my-requests.js: "My requests" (my_requests.html). The page works without it.

   1. At a desk the newest request stands beside the list at once. It is taken from that request's own
      page, which the server is asked for with `?beside=first`: nobody has opened it, so what is new on
      it stays new. Any other is opened by its link, as its own page with the same list beside it.
   2. The request that is open is in sight in the list.
   3. On a phone, a press beside the "New request" sheet closes it. */
'use strict';

(() => {
  // On a phone "New request" rises from the foot of the screen, and the rest of the page is dimmed.
  // That ground belongs to the menu's own box: a press on it closes the menu, like one elsewhere.
  const box = document.querySelector('.asks-new');
  box?.addEventListener('click', ({ target }) => { if (target === box) window.UXControls?.close(); });

  const list = document.getElementById('asksRows');
  const place = document.getElementById('asked');
  if (!list || !place) return;

  if ('opened' in list.closest('.asks').dataset) {
    list.querySelector('[aria-current="page"]')?.scrollIntoView({ block: 'nearest' });
    return;
  }

  const room = window.matchMedia('(min-width: 1025px)');
  const first = list.querySelector('[data-shown-here]');
  let shown = false;

  async function show() {
    if (shown || !first || !room.matches) return;
    shown = true;
    const url = new URL(first.href);
    url.searchParams.set('beside', 'first');
    let part = null;
    try {
      const response = await fetch(url, { credentials: 'same-origin', headers: { Accept: 'text/html' } });
      if (response.ok && !response.redirected) {
        part = new DOMParser().parseFromString(await response.text(), 'text/html').querySelector('[data-asked]');
      }
    } catch (_error) { /* No answer: the list stands alone, and its links still lead there. */ }
    if (!part) return;
    // Read without scripts, the words for a page without scripts are real ones.
    part.querySelectorAll('noscript').forEach((node) => node.remove());
    place.replaceChildren(...document.importNode(part, true).childNodes);
    place.hidden = false;
    first.classList.add('selected');
    first.setAttribute('aria-current', 'true');
    window.PlanWeek?.draw(place);
    window.UXControls?.wire(place);
    document.dispatchEvent(new CustomEvent('asked:shown', { detail: { place, row: first } }));
  }
  room.addEventListener('change', show);
  show();
})();
