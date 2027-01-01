/* page-profile.js: a reader changes their own username and password (profile.html). */
'use strict';

(() => {
  const IS_AR = document.documentElement.lang === 'ar';
  const T = IS_AR ? {
    failed: 'تعذّر إتمام الطلب. أعد تحميل الصفحة وحاول مرة أخرى.',
    passwordFirst: 'عيّن كلمة مرور خاصة بك أولًا.',
    close: 'إغلاق',
    nameEmpty: 'لا يمكن ترك اسم المستخدم فارغًا.',
    nameSame: 'لم يتغير اسم المستخدم.',
    nameSaved: 'تم تحديث اسم المستخدم.',
    currentEmpty: 'أدخل كلمة المرور الحالية.',
    newEmpty: 'أدخل كلمة المرور الجديدة.',
    tooShort: 'يجب ألا تقل كلمة المرور عن 8 أحرف.',
    notTheSame: 'كلمتا المرور غير متطابقتين.',
    passwordSaved: 'تم تحديث كلمة المرور.',
    strength: ['', 'ضعيفة', 'مقبولة', 'جيدة', 'قوية'],
  } : {
    failed: 'The request did not go through. Reload the page and try again.',
    passwordFirst: 'Set your own password first.',
    close: 'Close',
    nameEmpty: 'Username cannot be empty.',
    nameSame: 'The username has not changed.',
    nameSaved: 'Username updated.',
    currentEmpty: 'Enter your current password.',
    newEmpty: 'Enter a new password.',
    tooShort: 'Password must be at least 8 characters.',
    notTheSame: 'The two passwords do not match.',
    passwordSaved: 'Password updated.',
    strength: ['', 'Weak', 'Fair', 'Good', 'Strong'],
  };
  const q = (id) => document.getElementById(id);

  async function post(url, body) {
    let response, data;
    try {
      response = await fetch(url, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', 'X-CSRFToken': getCsrfToken() },
        body: JSON.stringify(body),
      });
      data = await response.json();
    } catch (_error) {
      // No connection, or an answer that is a page: the browser's own words are English.
      throw new Error(T.failed);
    }
    // What holds an account with a shared first password speaks English only (core/middleware.py).
    if (data.code === 'password_change_required') throw new Error(T.passwordFirst);
    if (!response.ok) throw new Error(data.error || T.failed);
    return data;
  }

  /* What was refused stays in its part until the next save, or until the reader closes it. */
  function clear() {
    document.querySelectorAll('.pf-message').forEach((box) => box.remove());
    document.querySelectorAll('.pf-in [aria-invalid]').forEach((field) => field.removeAttribute('aria-invalid'));
  }

  function tell(form, words, tone = 'critical') {
    clear();
    const box = document.createElement('div');
    box.className = 'pf-message';
    box.dataset.tone = tone;
    box.setAttribute('role', 'alert');
    box.innerHTML = String(safeHtml`${uiIcon(tone === 'info' ? 'info' : 'alert', 16)}<span>${words}</span><button type="button" class="btn-circle" aria-label="${T.close}">${uiIcon('close', 16)}</button>`);
    box.querySelector('button').addEventListener('click', clear);
    form.querySelector('.pf-go').before(box);
  }

  /* A field that has to be filled in again. */
  function refuse(form, field, words) {
    tell(form, words);
    field.setAttribute('aria-invalid', 'true');
    field.focus();
  }

  async function save(form, url, body, done) {
    const button = form.querySelector('[type="submit"]');
    button.disabled = true;
    try {
      done(await post(url, body));
    } catch (error) {
      tell(form, error.message);
    } finally {
      button.disabled = false;
    }
  }

  // ── The username ──
  const nameForm = q('pfUsernameCard');
  const username = q('pfNewUsername');

  function showName(name) {
    const letters = name.slice(0, 2).toUpperCase();
    username.defaultValue = name;
    username.value = name;
    q('pfDisplayName').textContent = name;
    q('pfAvatar').textContent = letters;
    // And in the menu, as it writes a long one: a line may end after one of its signs.
    const named = document.querySelector('.s-usr .u-nm');
    const avatar = document.querySelector('.s-usr .avatar');
    if (avatar) avatar.textContent = letters;
    if (!named) return;
    named.replaceChildren(...Array.from(name).flatMap((letter) => (
      '_.-@'.includes(letter) ? [letter, document.createElement('wbr')] : [letter])));
    named.normalize();
  }

  nameForm.addEventListener('submit', (event) => {
    event.preventDefault();
    clear();
    const name = username.value.trim();
    if (!name) { refuse(nameForm, username, T.nameEmpty); return; }
    // `defaultValue`: the one they have, also after a change that this page has seen.
    if (name === username.defaultValue) { tell(nameForm, T.nameSame, 'info'); return; }
    save(nameForm, '/ops/profile/change-username/', { new_username: name }, (data) => {
      showName(data.username);
      notify.success(T.nameSaved);
    });
  });

  // ── The password ──
  const passwordForm = q('pfPasswordCard');
  const current = q('pfCurrentPwd');
  const fresh = q('pfNewPwd');
  const again = q('pfConfirmPwd');

  function strengthOf(word) {
    if (!word) return 0;
    const met = [word.length >= 8, word.length >= 12, /[a-z]/.test(word) && /[A-Z]/.test(word), /\d/.test(word), /[^a-zA-Z0-9]/.test(word)];
    return Math.min(4, Math.max(1, met.filter(Boolean).length));
  }

  function showStrength() {
    const level = strengthOf(fresh.value);
    q('pfPwStrength').dataset.level = String(level);
    q('pfPwLabel').textContent = T.strength[level];
  }
  fresh.addEventListener('input', showStrength);

  passwordForm.addEventListener('submit', (event) => {
    event.preventDefault();
    clear();
    if (!current.value) { refuse(passwordForm, current, T.currentEmpty); return; }
    if (!fresh.value) { refuse(passwordForm, fresh, T.newEmpty); return; }
    if (fresh.value.length < 8) { refuse(passwordForm, fresh, T.tooShort); return; }
    if (fresh.value !== again.value) { refuse(passwordForm, again, T.notTheSame); return; }
    const body = { current_password: current.value, new_password: fresh.value };
    save(passwordForm, '/ops/profile/change-password/', body, () => {
      passwordForm.reset();
      showStrength();
      q('pfPasswordRequired')?.remove();
      notify.success(T.passwordSaved);
    });
  });

  for (const button of passwordForm.querySelectorAll('[data-pf-show]')) {
    button.addEventListener('click', () => {
      const field = button.parentElement.querySelector('input');
      const hidden = field.type === 'password';
      field.type = hidden ? 'text' : 'password';
      button.setAttribute('aria-pressed', String(hidden));
      field.focus();
    });
  }
})();
