/* The pages of the student services work without this file. It adds:
   - the picture of the letter that follows the form while it is filled in, and the settings,
   - "choose all" and how many are chosen in the department's list,
   - a form that is sent once however often its button is pressed. */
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

  function pickAll(form) {
    const all = form.querySelector('[data-ext-all]');
    const ones = [...form.querySelectorAll('input[name="pick"]')];
    const count = form.querySelector('[data-ext-count]');
    const go = form.querySelector('[data-ext-go]');
    const none = count.textContent;
    function tell() {
      const chosen = ones.filter((one) => one.checked).length;
      all.checked = chosen > 0 && chosen === ones.length;
      all.indeterminate = chosen > 0 && chosen < ones.length;
      count.textContent = chosen ? `${chosen} / ${ones.length}` : none;
      go.disabled = chosen === 0;
    }
    all.closest('[hidden]')?.removeAttribute('hidden');
    all.addEventListener('change', () => { ones.forEach((one) => { one.checked = all.checked; }); tell(); });
    form.addEventListener('change', tell);
    // The browser's own button brings the page back with its ticks.
    window.addEventListener('pageshow', tell);
    tell();
  }

  /* The words of a sign go away with a press elsewhere or with Escape. */
  function closeSigns(but) {
    document.querySelectorAll('.ext-i[open]').forEach((one) => { if (one !== but) one.open = false; });
  }

  document.querySelectorAll('[data-ext-preview]').forEach(followForms);
  document.querySelectorAll('.ext form[method="post"]').forEach(sendOnce);
  document.querySelectorAll('[data-ext-picks]').forEach(pickAll);
  document.addEventListener('click', (event) => closeSigns(event.target.closest('.ext-i')));
  document.addEventListener('keydown', (event) => { if (event.key === 'Escape') closeSigns(null); });
  // What was done, or what went wrong, is read out and is in sight.
  const told = document.querySelector('.ext-problem[tabindex], .ext-notice[tabindex]');
  if (told) told.focus();
})();
