/* page-feedback.js: timetable feedback, on the staff's and on the students' pages. Every page works
   without it.

   1. What the page says first (what was wrong, or what was done) takes the focus, so that a screen
      reader says it and the keyboard goes on from it.
   2. The staff's list: a tick for all the cases of the page, and how many are ticked.
   3. The place to write (partials/ttfs_write.html, and a student's own case), on a case's own page and
      in the panel beside the list: the forms that write are tabs, where there are several, those that
      hand the case to somebody else are buttons beside who handles it, and the foot closes it or sends
      what is open. It opens with the form that was refused, or that has words in it. What is done in
      the panel comes back to the list, narrowed as it is.
   4. How much may still be written, once that is near.
   5. A new one: only what the chosen issue asks for besides. */
'use strict';

(() => {
  const make = (tag, className, text) => {
    const node = document.createElement(tag);
    if (className) node.className = className;
    if (text !== undefined) node.textContent = text;
    return node;
  };
  const makeButton = (className, text, press) => {
    const button = make('button', className, text);
    button.type = 'button';
    button.addEventListener('click', press);
    return button;
  };

  // ── 1 ──
  const first = document.querySelector('[role="alert"][tabindex="-1"], [role="status"][tabindex="-1"]');
  if (first) requestAnimationFrame(() => first.focus({ preventScroll: true }));

  // ── 2 ──
  const all = document.getElementById('ttfsSelectAll');
  const picks = [...document.querySelectorAll('input[name="pick"]')];
  if (all && picks.length) {
    const count = document.getElementById('ttfsBulkCount');
    const number = count?.querySelector('[data-selected-count]');
    const sync = () => {
      const ticked = picks.filter((box) => box.checked).length;
      all.checked = ticked === picks.length;
      all.indeterminate = ticked > 0 && ticked < picks.length;
      if (number) number.textContent = String(ticked);
    };
    all.closest('[hidden]').hidden = false;
    if (count) count.hidden = false;
    all.addEventListener('change', () => { for (const box of picks) box.checked = all.checked; sync(); });
    for (const box of picks) box.addEventListener('change', sync);
    // Closing needs the comment: without it the browser asks for it here, and the ticks stay.
    const note = document.getElementById('ttfsBulkNote');
    for (const send of document.querySelectorAll('#ttfsBulk button[name="bulk"]')) {
      send.addEventListener('click', () => { note.required = send.value === 'close'; });
    }
    sync();
  }

  // ── 3 ──
  function writing(part) {
    const box = part.querySelector('.fbk-write');
    const foot = part.querySelector('.fbk-foot');
    const forms = box ? [...box.querySelectorAll('form.fbk-form')] : [];
    if (!foot || !forms.length || box.dataset.ready) return;
    box.dataset.ready = 'true';
    const says = forms.filter((form) => 'say' in form.dataset);
    const hand = box.querySelector('.fbk-moves');
    const sends = new Map();
    for (const form of forms) {
      const send = form.querySelector('.fbk-send > button');
      send.setAttribute('form', form.id);
      sends.set(form, send);
      form.querySelector('.fbk-send').remove();
    }

    let last = null;
    const tabs = new Map();
    const openers = new Map();
    // The question that the foot's own buttons answer: while one of them is written for, it is answered.
    const asks = foot.querySelector('.asked-question');
    const show = (form, focus) => {
      const saying = says.includes(form);
      if (asks) asks.hidden = Boolean(form) && !saying;
      for (const one of forms) one.hidden = one !== form;
      for (const [one, send] of sends) send.hidden = one !== form;
      for (const [one, tab] of tabs) tab.classList.toggle('active', one === form);
      list.hidden = Boolean(form) && !saying;
      for (const opener of openers.values()) opener.hidden = Boolean(form) && !saying;
      if (hand) hand.hidden = Boolean(form) && !saying;
      back.hidden = !form || saying;
      if (saying) last = form;
      if (focus) form.querySelector('textarea, select, input:not([type="hidden"])').focus();
    };

    const list = make('div', 'ux-tabs');
    list.setAttribute('role', 'tablist');
    list.setAttribute('aria-label', box.dataset.label);
    for (const form of says.filter((one) => one.dataset.name)) {
      const tab = makeButton('ux-tab', form.dataset.name, () => show(form, false));
      tab.id = `${form.id}Tab`;
      tab.setAttribute('role', 'tab');
      tab.setAttribute('aria-controls', form.id);
      form.setAttribute('role', 'tabpanel');
      // The tab is its name now.
      form.querySelector('.fbk-form-title').hidden = true;
      tabs.set(form, tab);
      list.append(tab);
    }
    if (tabs.size) says[0].before(list);

    const back = makeButton('btn btn-outline-secondary', box.dataset.back, () => {
      const from = openers.get(forms.find((form) => !form.hidden));
      show(last, false);
      from?.focus();
    });
    for (const form of forms.filter((one) => !says.includes(one))) {
      const inFoot = form.dataset.at === 'foot' || !hand;
      const opener = makeButton(`btn ${inFoot ? '' : 'btn-sm '}btn-outline-secondary`, form.dataset.name, () => show(form, true));
      opener.setAttribute('aria-controls', form.id);
      openers.set(form, opener);
      (inFoot ? foot : hand).append(opener);
    }
    foot.append(back, ...sends.values());
    foot.hidden = false;

    const refused = forms.find((form) => 'refused' in form.dataset || form.querySelector('[aria-invalid="true"]'));
    show(refused || forms.find((form) => form.querySelector('textarea')?.value.trim()) || says[0] || null, false);
    window.UXControls?.wire(box);
  }

  // ── 4 ──
  function limits(part) {
    for (const hint of part.querySelectorAll('.fbk-limit')) {
      const field = hint.parentElement.querySelector('textarea');
      const count = make('b');
      count.dir = 'ltr';
      const sync = () => {
        hint.toggleAttribute('data-near', field.value.length > hint.dataset.max * 0.8);
        count.textContent = String(field.value.length);
      };
      if (hint.querySelector('b')) continue;
      hint.append(' ', count);
      field.addEventListener('input', sync);
      sync();
    }
  }

  // ── 5 ──
  function issue(part) {
    const form = part.querySelector('form[data-ttf-describe]');
    if (!form) return;
    const sync = () => {
      const chosen = form.querySelector('input[name="reason"]:checked')?.value;
      for (const more of form.querySelectorAll('[data-ttf-for]')) more.hidden = !more.dataset.ttfFor.split(' ').includes(chosen);
    };
    form.addEventListener('change', ({ target }) => { if (target.name === 'reason') sync(); });
    sync();
  }

  writing(document);
  limits(document);
  issue(document);
  // A student's newest request, which stands beside the list (page-my-requests.js).
  document.addEventListener('asked:shown', ({ detail }) => { writing(detail.place); limits(detail.place); });
  document.getElementById('ttfsSide')?.addEventListener('beside:open', ({ target, detail }) => {
    writing(detail.part);
    limits(detail.part);
    for (const form of detail.part.querySelectorAll('form')) {
      if (form.elements.list) form.elements.list.value = window.location.search;
      else form.append(Object.assign(make('input'), { type: 'hidden', name: 'list', value: window.location.search }));
    }
    target.scrollTop = 0;
  });
})();
