/* The part of the helper that runs in the site's own two pages. It says that the helper is there,
   carries what the page asks to background.js, and brings the answer back. The page cannot reach the
   helper in any other way. */
(() => {
  'use strict';

  const HELPER = 'student-pages-helper';
  const tell = message => window.postMessage({ from: HELPER, ...message }, location.origin);

  window.addEventListener('message', async event => {
    if (event.source !== window || event.origin !== location.origin) return;
    const { to, id, ask, kind, student, year, term, side } = event.data || {};
    if (to !== HELPER) return;
    let answer;
    try {
      answer = await chrome.runtime.sendMessage({ ask, kind, student, year, term, side });
    } catch {
      /* The helper was updated or taken away while this page was open. */
      answer = { ok: false, why: 'helper_gone' };
    }
    tell({ id, answer: answer || { ok: false, why: 'helper' } });
  });

  /* The page's own script is there before this one: it listens already. */
  tell({ hello: chrome.runtime.getManifest().version });
})();
