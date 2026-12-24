/* page-staff-timetable-request.js — one timetable request, for the person who answers it.
 *
 * The page is a form that works without this file. With it:
 *  - each mark is saved as it is made, one at a time, each naming the version the last one left;
 *  - the line under the list counts, and Finish waits until every change has its answer;
 *  - pressing a mark again takes it off, which two radio buttons alone cannot do (a double
 *    click is one press, so it does not);
 *  - the list can be copied, to work from in the university portal.
 * A mark that could not be saved is not lost: it is in the form, and goes with the next press.
 */
(function () {
  'use strict';

  const form = document.getElementById('ttrForm');
  if (!form) return;
  const $ = (id) => document.getElementById(id);
  const words = JSON.parse($('ttrWords').textContent);
  const jobs = [...form.querySelectorAll('.ttr-job')];
  const pressed = (job) => job.querySelector('input[type="radio"]:checked');
  const reasonOf = (job) => job.querySelector('select');
  const say = (sentence, parts) => sentence.replace(/\{(\w+)\}/g, (all, name) => (name in parts ? parts[name] : all));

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

  const save = $('ttrSave');
  if (!save) return;

  // ── what is marked ─────────────────────────────────────────────────────

  const finish = $('ttrFinish');
  const missing = () => jobs.find((job) => !pressed(job) || (pressed(job).value === 'NOT_POSSIBLE' && !reasonOf(job).value));

  function count() {
    const n = jobs.filter(pressed).length;
    const line = say(n === jobs.length ? words.all : words.some, { n, all: jobs.length });
    if ($('ttrCount').textContent !== line) $('ttrCount').textContent = line;
    if (finish) finish.setAttribute('aria-disabled', String(Boolean(missing())));
  }

  // A browser posts nothing for a pair with neither pressed, which would leave the old mark.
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
        return;
      }
      // Somebody else changed it: nothing on this page can be saved until it is read again. The
      // Save button comes back for that: posted, it draws the request anew with the words typed.
      changed = data.code === 'CASE_CHANGED';
      if (changed) { save.textContent = words.show_now; save.hidden = false; }
      // Signed out since, or no longer theirs to open: pressing Finish would not save it either.
      refused = changed || reply.redirected || reply.status === 403 || reply.status === 404;
      tell(data.error || (refused ? words.not_here : words.not_saved), 'no');
    } catch (offline) {
      tell(words.not_saved, 'no');
    }
  }

  function keep() {
    if (refused) return;
    if (running) { again = true; return; }
    running = send().finally(() => {
      running = null;
      if (again) { again = false; keep(); }
    });
  }

  // ── marking ────────────────────────────────────────────────────────────

  save.hidden = true;
  const last = new Map(jobs.map((job) => [job, pressed(job)]));
  const named = (job) => job.querySelectorAll('.ttr-ans label').forEach((label) => {
    const on = pressed(job) && label.htmlFor === pressed(job).id;
    if (on) label.title = words.clear_mark; else label.removeAttribute('title');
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
    const job = button.closest('.ttr-job');
    if (last.get(job) === button) {
      if (press.button === button && event.timeStamp - press.at < DOUBLE_CLICK_MS) return;
      button.checked = false;
    }
    press = { button, at: event.timeStamp };
    marked(job);
    if (button.checked && button.value === 'NOT_POSSIBLE' && !reasonOf(job).value && event.detail) reasonOf(job).focus();
  });
  // The space bar chooses a mark by itself, but on a chosen one a browser does nothing. Held
  // down it is one press.
  form.addEventListener('keydown', (event) => {
    const button = event.target;
    if (event.key !== ' ' || button.type !== 'radio' || !(button.checked || event.repeat)) return;
    event.preventDefault();
    if (event.repeat) return;
    button.checked = false;
    marked(button.closest('.ttr-job'));
  });
  form.addEventListener('change', (event) => {
    if (event.target.tagName !== 'SELECT') return;
    count();
    keep();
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
    // The press waits for the mark still being saved, or it would name a version already gone.
    event.preventDefault();
    again = false;
    running.finally(() => { form.requestSubmit(button); });
  });
  // Back from the next page: the form is as it was left, and can be pressed again.
  window.addEventListener('pageshow', (event) => { if (event.persisted) window.location.reload(); });

  count();
})();
