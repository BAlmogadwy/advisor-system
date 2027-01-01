/* page-staff-timetable-request.js — one timetable request, for the person who answers it.
 *
 * The page is a form that works without this file. With it:
 *  - each answer is saved as it is made, one at a time, each naming the version the last one left,
 *    and what follows from the answers comes back with it: the checks, the words the student will
 *    read and the week (partials/ttr_live.html);
 *  - the line over those words says what is missing, and Finish waits until nothing is;
 *  - pressing an answer again takes it off, which two radio buttons alone cannot do (a double
 *    click is one press, so it does not);
 *  - where two classes meet, a button refuses one of them;
 *  - the list can be copied, to work from in the university portal.
 * An answer that could not be saved is not lost: it is in the form, and goes with the next press.
 * The Save button, not needed while answers save themselves, is there again until they do.
 */
(function () {
  'use strict';

  const form = document.getElementById('ttrForm');
  if (!form) return;
  const $ = (id) => document.getElementById(id);
  const words = JSON.parse($('ttrWords').textContent);
  const jobs = [...form.querySelectorAll('.rq-job')];
  const pressed = (job) => job.querySelector('input[type="radio"]:checked');
  const reasonOf = (job) => job.querySelector('select');
  const say = (sentence, parts) => sentence.replace(/\{(\w+)\}/g, (all, name) => (name in parts ? parts[name] : all));

  // Whoever uses a keyboard or a screen reader starts at what the last press came to.
  const told = $('ttfErrors') || $('ttfNotice');
  if (told) requestAnimationFrame(() => told.focus());

  // ── the list, to paste beside the portal ───────────────────────────────

  const copy = $('ttrCopy');
  if (copy && navigator.clipboard && window.isSecureContext) {
    const label = copy.querySelector('span');
    const resting = label.textContent;
    copy.hidden = false;
    copy.addEventListener('click', async () => {
      try {
        await navigator.clipboard.writeText(copy.dataset.text);
        label.textContent = words.copied;
        window.setTimeout(() => { label.textContent = resting; }, 2000);
      } catch (refused) {
        copy.hidden = true;
      }
    });
  }

  // ── handing it over, in a panel over its button ────────────────────────

  const handing = $('ttrHandOver');
  if (handing) {
    handing.addEventListener('toggle', () => { if (handing.open) $('ttrNote').focus({ preventScroll: true }); });
    handing.addEventListener('keydown', (event) => {
      if (event.key !== 'Escape' || !handing.open) return;
      handing.open = false;
      handing.querySelector('summary').focus();
    });
    document.addEventListener('pointerdown', (event) => {
      // What was written is kept in the field, and the panel open while there is any of it.
      if (handing.open && !handing.contains(event.target) && !$('ttrNote').value) handing.open = false;
    });
  }

  const save = $('ttrSave');
  if (!save) return;

  // ── what is answered ───────────────────────────────────────────────────

  // Coming back, Safari fills the reasons in again whatever the page says of them, and somebody
  // may have changed one since. The page came with the ones that are stored.
  const [arrival] = performance.getEntriesByType('navigation');
  if (arrival && arrival.type === 'back_forward') {
    jobs.forEach((job) => {
      reasonOf(job).value = (job.querySelector('option[selected]') || job.querySelector('option')).value;
    });
  }

  const finish = $('ttrFinish');
  const missing = () => jobs.find((job) => !pressed(job) || (pressed(job).value === 'NOT_POSSIBLE' && !reasonOf(job).value));

  // ── what follows from the answers ──────────────────────────────────────

  const places = [...document.querySelectorAll('#ttrFound, #ttrRead, #ttrWeekOf-answers')];
  const shown = new Map();
  const waiting = (on) => places.forEach((place) => place.setAttribute('aria-busy', String(on)));

  function draw(html) {
    const came = new DOMParser().parseFromString(html, 'text/html');
    came.querySelectorAll('[data-into]').forEach((part) => {
      const place = $(part.dataset.into);
      // What did not change stays as it is: a warning is not read out again.
      if (!place || shown.get(place) === part.innerHTML) return;
      shown.set(place, part.innerHTML);
      place.replaceChildren(...[...part.childNodes].map((node) => document.importNode(node, true)));
      if (window.PlanWeek) window.PlanWeek.draw(place);
    });
  }

  // The words for the student are those of the answers as they stand, or none at all.
  let known = true;
  function count() {
    const n = jobs.filter(pressed).length;
    const job = missing();
    let line = known ? words.all : '';
    if (n < jobs.length) line = say(words.some, { n, all: jobs.length });
    else if (job) line = say(words.reason, { course: job.dataset.code });
    if ($('ttrCount').textContent !== line) $('ttrCount').textContent = line;
    $('ttrRead').hidden = Boolean(job) || !known;
    if (finish) finish.setAttribute('aria-disabled', String(Boolean(job)));
  }

  // A browser posts nothing for a pair with neither pressed, which would leave the old answer.
  form.addEventListener('formdata', (event) => {
    jobs.forEach((job) => {
      const name = `answer-${job.dataset.id}`;
      if (!event.formData.has(name)) event.formData.append(name, '');
    });
  });

  // ── saving, one at a time ──────────────────────────────────────────────

  const tell = (text, kind) => { $('ttrSaved').textContent = text; $('ttrSaved').dataset.kind = kind || ''; };
  let running = null;
  let again = false;
  let refused = false;
  let changed = false;

  async function send() {
    tell(words.saving);
    const body = new FormData(form);
    body.set('action', 'save');
    // The words are for the student or the department: they go when they are sent.
    body.delete('message');
    body.delete('note');
    try {
      // Not form.action: the buttons are named "action", and stand in its place.
      const reply = await fetch(form.getAttribute('action'), { method: 'POST', body, headers: { Accept: 'application/json' }, credentials: 'same-origin' });
      const data = (reply.headers.get('Content-Type') || '').includes('application/json') ? await reply.json() : {};
      if (reply.ok && data.version) {
        $('ttrVersion').value = data.version;
        $('ttrStatus').textContent = data.status;
        $('ttrStatus').dataset.status = data.status_code;
        tell(words.saved, 'ok');
        known = true;
        // With another answer on its way, this is already of the past.
        if (!again) { draw(data.parts || ''); waiting(false); }
        count();
        // Not from under the keyboard: whoever pressed it is still on it.
        if (document.activeElement !== save) save.hidden = true;
        return;
      }
      // Somebody else changed it: nothing on this page can be saved until it is read again. The
      // Save button does that: posted, it draws the request anew with the words typed.
      changed = data.code === 'CASE_CHANGED';
      if (changed) save.textContent = words.show_now;
      // Signed out since, or no longer theirs to open: pressing Finish would not save it either.
      refused = changed || reply.redirected || reply.status === 403 || reply.status === 404;
      save.hidden = refused && !changed;
      tell(data.error || (refused ? words.not_here : words.not_saved), 'no');
    } catch (offline) {
      save.hidden = false;
      tell(words.not_saved, 'no');
    }
    known = false;
    waiting(false);
    count();
  }

  function keep() {
    if (refused) return;
    waiting(true);
    if (running) { again = true; return; }
    running = send().finally(() => {
      running = null;
      if (again) { again = false; keep(); }
    });
  }

  // ── answering ──────────────────────────────────────────────────────────

  save.hidden = true;
  const last = new Map(jobs.map((job) => [job, pressed(job)]));
  const named = (job) => job.querySelectorAll('.rq-ans label').forEach((label) => {
    if (label.control === pressed(job)) label.title = words.clear_mark; else label.removeAttribute('title');
  });
  jobs.forEach(named);

  function marked(job) {
    last.set(job, pressed(job));
    named(job);
    count();
    keep();
  }

  const DOUBLE_CLICK_MS = 500;
  let press = { button: null, at: 0 };
  form.addEventListener('click', (event) => {
    const button = event.target;
    if (button.type !== 'radio') return;
    const job = button.closest('.rq-job');
    if (last.get(job) === button) {
      if (press.button === button && event.timeStamp - press.at < DOUBLE_CLICK_MS) return;
      button.checked = false;
    }
    press = { button, at: event.timeStamp };
    marked(job);
    if (button.checked && button.value === 'NOT_POSSIBLE' && !reasonOf(job).value && event.detail) reasonOf(job).focus();
  });
  // The space bar chooses an answer by itself, but on a chosen one a browser does nothing. Held
  // down it is one press.
  form.addEventListener('keydown', (event) => {
    const button = event.target;
    if (event.key !== ' ' || button.type !== 'radio' || !(button.checked || event.repeat)) return;
    event.preventDefault();
    if (event.repeat) return;
    button.checked = false;
    marked(button.closest('.rq-job'));
  });
  form.addEventListener('change', (event) => {
    if (event.target.tagName !== 'SELECT') return;
    count();
    keep();
  });
  // Two classes at one time: one of them is not possible either, and why is asked next.
  form.addEventListener('click', (event) => {
    const way = event.target.closest('[data-refuse]');
    const job = way && jobs.find((one) => one.dataset.id === way.dataset.refuse);
    if (!job) return;
    job.querySelector('input[value="NOT_POSSIBLE"]').checked = true;
    marked(job);
    reasonOf(job).focus();
  });

  // ── pressing a button ──────────────────────────────────────────────────

  let going = false;
  form.addEventListener('submit', (event) => {
    const button = event.submitter;
    const action = button ? button.value : 'save';
    if (going) { event.preventDefault(); return; }
    if (action === 'save' && !changed) { event.preventDefault(); keep(); return; }
    if (action === 'finish' && missing()) {
      event.preventDefault();
      const job = missing();
      (pressed(job) ? reasonOf(job) : job.querySelector('input[type="radio"]')).focus();
      return;
    }
    if (!running) { going = true; return; }
    // The press waits for the answer still being saved, or it would name a version already gone.
    event.preventDefault();
    again = false;
    running.finally(() => { form.requestSubmit(button); });
  });
  // Back from the next page: the form is as it was left, and can be pressed again.
  window.addEventListener('pageshow', (event) => { if (event.persisted) window.location.reload(); });

  count();
  // Answers that are not stored are saved now, like any other: those made before this file was
  // there, and those a refused press brought back with the page.
  const stored = (job) => {
    const answer = pressed(job) ? pressed(job).value : '';
    return job.dataset.stored === `${answer}:${answer === 'NOT_POSSIBLE' ? reasonOf(job).value : ''}`;
  };
  if (!jobs.every(stored)) keep();
})();
