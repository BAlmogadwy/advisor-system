/* page-advisor-inbox.js: what an advisor does with a case, on its own page and in the panel beside
   the list alike.

   Every action is a POST to one endpoint, and the server decides whether it is allowed. Nothing here
   repeats its rules: that would give an advisor a button the server refuses, or hide one it would
   have taken. The page is then read again, since the state, the history and what may be done next
   move together. What was done is said after that, and words that stood in the other field and were
   not saved are put back (those of other cases by list-page.js). */
'use strict';

(() => {
  const AR = document.documentElement.lang === 'ar';
  /* The server's refusals come in the page's language. These are for when it says nothing. */
  const T = {
    notSent: AR ? 'تعذّر إرسال الإجراء، ولم يُجرَ أي تغيير.' : 'The action could not be sent. Nothing was changed.',
    refused: AR ? 'رُفض الإجراء.' : 'The action was refused.',
    savedOnly: AR ? 'حُفظ الرد، ولم تتغيّر الحالة:' : 'The reply is saved, the status did not change:',
  };
  const words = window.advisorWords(AR);

  // ── over the reload ──
  const KEPT = 'begun:case'; // cleared like the rest of it where somebody signs in (page-gate.js)
  let kept = {};
  try {
    kept = JSON.parse(window.sessionStorage.getItem(KEPT)) || {};
    window.sessionStorage.removeItem(KEPT);
  } catch (_error) { /* Nothing is kept in this browser. */ }
  if (kept.said) notify.success(kept.said, kept.ref);

  const fieldsOf = (root) => [...root.querySelectorAll('textarea')];

  function keep(root, said, sent) {
    const rest = fieldsOf(root).filter((field) => field !== sent && field.value !== field.defaultValue);
    try {
      window.sessionStorage.setItem(KEPT, JSON.stringify({
        ref: root.dataset.ref, said, words: rest.map((field) => [field.id, field.value]),
      }));
    } catch (_error) { /* As above. */ }
  }

  function putBack(root) {
    if (kept.ref !== root.dataset.ref) return;
    for (const [id, value] of kept.words || []) {
      const field = root.querySelector(`#${CSS.escape(id)}`);
      if (!field) continue;
      field.value = value;
      const fold = field.closest('details');
      if (fold) fold.open = true;
    }
    kept = {};
  }

  // ── one case ──
  function ready(root) {
    if (root.dataset.ready) return;
    root.dataset.ready = 'true';
    // As the student saw it: its bold words and its lists.
    for (const answer of root.querySelectorAll('[data-ai-answer]')) {
      answer.replaceChildren(words.renderBody(answer.textContent));
    }
    const url = root.dataset.actionUrl;
    if (!url) return;
    window.UXControls?.wire(root);
    putBack(root);
    const buttons = [...root.querySelectorAll('[data-ai-action]')];
    const alerts = [...root.querySelectorAll('[role="alert"]')];

    /* The reason it was refused, or '' where it was done. */
    async function send(body) {
      let response;
      try {
        response = await fetch(url, {
          method: 'POST',
          credentials: 'same-origin',
          headers: csrfHeaders({ 'Content-Type': 'application/json' }),
          body: JSON.stringify(body),
        });
      } catch (_error) {
        return T.notSent;
      }
      const answer = await response.json().catch(() => null);
      return response.ok && answer ? '' : (answer?.error || T.refused);
    }

    async function act(button) {
      const { aiAction: action, aiStatus: status, aiSource: source, said } = button.dataset;
      const field = source ? root.querySelector(`#${source}`) : null;
      for (const one of alerts) one.hidden = true;
      for (const one of buttons) one.disabled = true;
      let wrong = '';
      if (status && field && field.value !== field.defaultValue) {
        // A reply that is changed is saved first: the student is told before the case is resolved.
        wrong = await send({ action: 'record_response', text: field.value });
        if (!wrong) {
          field.defaultValue = field.value;
          wrong = await send({ action, status });
          if (wrong) wrong = `${T.savedOnly} ${wrong}`;
        }
      } else if (status) {
        wrong = await send({ action, status });
      } else {
        wrong = await send(field ? { action, text: field.value } : { action });
      }
      if (!wrong) {
        if (field) field.defaultValue = field.value; // it is saved, and not begun any more
        keep(root, said, field);
        window.location.reload();
        return;
      }
      for (const one of buttons) one.disabled = false;
      const near = button.closest('details, .ai-foot')?.querySelector('[role="alert"]') || root.querySelector('.ai-foot [role="alert"]');
      near.textContent = wrong;
      near.hidden = false;
      (field || (button.closest('[role="menu"]') ? root.querySelector('#aiMore') : button)).focus();
    }

    for (const button of buttons) button.addEventListener('click', () => act(button));
  }

  const page = document.getElementById('ai-actions');
  if (page) ready(page);
  document.querySelector('[data-beside-of="advisor-cases"]')?.addEventListener('beside:open', ({ detail }) => ready(detail.part));
})();
