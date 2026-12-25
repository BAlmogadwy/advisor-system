/* What the two people pages share: sending a change, and making a first password. */
(() => {
  'use strict';
  const IS_AR = document.documentElement.lang === 'ar';
  const T = {
    failed: IS_AR ? 'تعذّر الاتصال، فلم يتغير شيء. حاول مرة أخرى.' : 'No connection, so nothing changed. Try again.',
    copied: IS_AR ? 'نُسخت كلمة المرور' : 'Password copied',
    notCopied: IS_AR ? 'تعذّر النسخ. حدّد الكلمة وانسخها يدويًا.' : 'Could not copy. Select it and copy it yourself.',
  };

  /* POST as JSON. Always answers {ok, status, ...}: a refusal has `error` and `code`. */
  async function send(url, body) {
    try {
      const response = await fetch(url, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', 'X-CSRFToken': getCsrfToken() },
        body: JSON.stringify(body),
      });
      const type = response.headers.get('Content-Type') || '';
      const data = type.includes('json') ? await response.json() : {};
      return { ...data, ok: response.ok && data.ok === true, status: response.status, error: data.error || T.failed };
    } catch {
      return { ok: false, status: 0, code: 'OFFLINE', error: T.failed };
    }
  }

  /* 14 characters that are not mistaken for each other when read aloud or typed. */
  function makePassword() {
    const letters = 'abcdefghjkmnpqrstuvwxyzABCDEFGHJKLMNPQRSTUVWXYZ23456789';
    const limit = 256 - (256 % letters.length);
    let made = '';
    while (made.length < 14) {
      for (const byte of crypto.getRandomValues(new Uint8Array(32))) {
        if (byte < limit && made.length < 14) made += letters[byte % letters.length];
      }
    }
    return /\d/.test(made) && /[a-z]/.test(made) && /[A-Z]/.test(made) ? made : makePassword();
  }

  document.addEventListener('click', async event => {
    const button = event.target.closest('[data-pp-make], [data-pp-copy]');
    if (!button) return;
    const field = button.closest('.pp-secret').querySelector('input');
    if (button.hasAttribute('data-pp-make')) {
      field.value = makePassword();
      field.focus();
      field.select();
      return;
    }
    if (!field.value) return;
    try {
      await navigator.clipboard.writeText(field.value);
      notify.success(T.copied);
    } catch {
      field.focus();
      field.select();
      notify.info(T.notCopied);
    }
  });

  /* An error line under a form: empty hides it. */
  function say(line, text) {
    line.textContent = text || '';
    line.hidden = !text;
  }

  window.PeopleForms = { send, makePassword, say };
})();
