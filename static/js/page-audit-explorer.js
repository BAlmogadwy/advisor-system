/* page-audit-explorer.js: an action or a state chosen over the list narrows it at once
   (audit_explorer.html). The fields of the panel wait for their button. */
'use strict';

(() => {
  const form = document.getElementById('auditFind');
  form.addEventListener('change', (event) => {
    if (event.target.matches('select') && !event.target.closest('.fb-more')) form.requestSubmit();
  });
})();
