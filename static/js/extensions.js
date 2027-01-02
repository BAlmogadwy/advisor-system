/* The pages of the student services work without this file. It adds:
   - the picture of the letter that follows the form while it is filled in, and the settings,
   - a form that is sent once however often its button is pressed,
   - a form that floats open (`details.ext-ask`) takes the keyboard, and Escape puts it away,
   - after a form was sent, what was done or what is wrong stands in sight,
   - in the panel beside the list, the list as it is narrowed, so that an answer leads back to it. */
(() => {
  'use strict';

  const leadsToANewTab = (event) => Boolean(event.submitter && event.submitter.formTarget === '_blank');

  /* The picture of the letter: drawn a moment after the last key, and only the newest counts. It
     stands in the one form that it follows, or beside several that are all printed on it. */
  function followForms(place) {
    const figure = place.querySelector('.ext-letter');
    const picture = figure && figure.querySelector('img');
    const problem = figure && figure.querySelector('[data-ext-failed]');
    if (!picture) return;
    const forms = place.matches('form') ? [place] : [...place.querySelectorAll('[data-ext-typed]')];
    const larger = figure.querySelector('a');
    let timer = 0;
    let asked = null;
    let shown = '';
    let askedFor = '';
    let programme = '';
    // Where nothing is typed yet, the page may bring the picture itself.
    let drawn = place.hasAttribute('data-ext-drawn');

    function typed() {
      const all = new FormData();
      forms.forEach((form) => new FormData(form).forEach((value, name) => all.append(name, value)));
      if (programme) all.append('programme', programme);
      return all;
    }

    async function draw() {
      const body = typed();
      const words = new URLSearchParams(body).toString();
      // A field that is left tells once more of the change that is drawn already.
      if (words === askedFor) return;
      askedFor = words;
      if (asked) asked.abort();
      const mine = new AbortController();
      asked = mine;
      drawn = true;
      figure.setAttribute('data-drawing', '');
      try {
        const answer = await fetch(place.dataset.extPreview, { method: 'POST', body, signal: mine.signal });
        if (!answer.ok || answer.headers.get('Content-Type') !== 'image/png') throw new Error(String(answer.status));
        const next = URL.createObjectURL(await answer.blob());
        if (asked !== mine) { URL.revokeObjectURL(next); return; }
        const last = shown;
        shown = next;
        picture.src = next;
        if (larger) larger.href = next;
        if (last) URL.revokeObjectURL(last);
        problem.hidden = true;
      } catch (error) {
        if (error.name === 'AbortError') return;
        askedFor = '';
        problem.hidden = false;
      }
      if (asked === mine) figure.removeAttribute('data-drawing');
    }

    const inSight = () => place.offsetParent !== null;
    // The conditions of a programme are seen on the letter of its own student.
    const later = (wait) => (event) => {
      const one = event.target.closest('[data-ext-programme]');
      if (one) programme = one.dataset.extProgramme;
      clearTimeout(timer);
      timer = setTimeout(draw, wait);
    };
    forms.forEach((form) => {
      form.addEventListener('input', later(600));
      form.addEventListener('change', later(150));
    });
    // A form inside something that is folded is drawn when it is opened.
    document.addEventListener('toggle', () => { if (!drawn && inSight()) draw(); }, true);
    // The page is left: nobody waits for the picture any more, and nothing went wrong with it.
    place.addEventListener('submit', (event) => {
      if (event.defaultPrevented || leadsToANewTab(event)) return;
      clearTimeout(timer);
      askedFor = '';
      if (asked) asked.abort();
    });
    window.addEventListener('pageshow', (event) => { if (event.persisted && inSight()) draw(); });
    if (!drawn && inSight()) draw();
  }

  /* A second press while the first is on its way sends nothing. Coming back to the page with the
     browser's own button makes the form ready again. */
  function sendOnce(form) {
    let sent = false;
    form.addEventListener('submit', (event) => {
      if (leadsToANewTab(event)) return;
      if (sent) { event.preventDefault(); return; }
      sent = true;
      if (event.submitter) event.submitter.setAttribute('aria-disabled', 'true');
    });
    window.addEventListener('pageshow', (event) => {
      if (!event.persisted) return;
      sent = false;
      form.querySelectorAll('[aria-disabled]').forEach((one) => one.removeAttribute('aria-disabled'));
    });
  }

  /* A form that floats over the page: opened by a press, the next thing is its first field. */
  function asks(box) {
    const opener = box.querySelector('summary');
    opener.addEventListener('click', () => {
      if (box.open) return;
      box.addEventListener('toggle', () => {
        const field = box.querySelector('input:not([type="hidden"]), select, textarea') || box.querySelector('button');
        // At the foot it is in sight already.
        if (box.open && field) field.focus({ preventScroll: Boolean(box.closest('.ext-do')) });
      }, { once: true });
    });
    box.addEventListener('keydown', (event) => {
      if (event.key !== 'Escape' || !box.open) return;
      event.preventDefault();
      box.open = false;
      opener.focus();
    });
  }

  /* What came of the form that was sent is in sight and is read out: the first field that is
     marked, ready to be changed, or else the words about the whole. */
  function arrive() {
    const marked = [...document.querySelectorAll('main [aria-invalid="true"]')].find((one) => one.offsetParent);
    const words = document.querySelector('.page-note[tabindex="-1"]');
    if (marked) {
      const field = marked.matches('fieldset') ? marked.querySelector('input:checked') || marked.querySelector('input') : marked;
      field.focus({ preventScroll: true });
      // At the foot it is in sight already.
      if (!marked.closest('.ext-do')) marked.scrollIntoView({ block: 'center' });
    } else if (words) {
      // The browser goes by itself to what the address names.
      words.focus({ preventScroll: window.location.hash === `#${words.id}` });
    }
  }

  function wire(part) {
    part.querySelectorAll('form[method="post"]').forEach(sendOnce);
    part.querySelectorAll('details.ext-ask').forEach(asks);
  }

  document.querySelectorAll('[data-ext-preview]').forEach(followForms);
  wire(document.querySelector('main') || document);
  // A request beside the list: its part is kept while the reader looks at others.
  const wired = new WeakSet();
  document.getElementById('trainingSide')?.addEventListener('beside:open', ({ detail: { part } }) => {
    if (!wired.has(part)) wire(part);
    wired.add(part);
    for (const form of part.querySelectorAll('form')) {
      if (!form.elements.list) form.append(Object.assign(document.createElement('input'), { type: 'hidden', name: 'list' }));
      form.elements.list.value = window.location.search;
    }
  });
  arrive();
})();
