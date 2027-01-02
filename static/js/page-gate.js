/* The pages before the app (core/gate.html): the theme, showing the password, the six digits of a
   code, and the seconds until another code can be asked for. Each page works without this file. */
(function () {
  'use strict';
  const root = document.documentElement;
  const byId = (id) => document.getElementById(id);

  /* To sign in: what the one before began and never sent (shared-utils.js) is not for the next. */
  if (byId('id_username') || byId('id_student_id') || byId('id_code')) {
    try {
      for (const name of Object.keys(sessionStorage)) if (name.startsWith('begun:')) sessionStorage.removeItem(name);
    } catch (e) { /* private mode */ }
  }

  const theme = byId('gateTheme');
  if (theme) {
    const say = () => {
      const dark = root.getAttribute('data-theme') === 'dark';
      theme.setAttribute('aria-pressed', String(dark));
      document.querySelector('meta[name="theme-color"]').content = dark ? '#12152a' : '#f7f8fa';
    };
    theme.hidden = false;
    say();
    theme.addEventListener('click', () => {
      const next = root.getAttribute('data-theme') === 'dark' ? 'light' : 'dark';
      root.setAttribute('data-theme', next);
      try { localStorage.setItem(root.getAttribute('data-theme-storage-key') || 'theme', next); } catch (e) { /* private mode */ }
      say();
    });
  }

  /* A form is sent once. A page that comes back from the browser's memory can be used again. */
  document.querySelectorAll('.gate-form').forEach((form) => {
    const go = form.querySelector('.gate-go');
    form.addEventListener('submit', () => { go.disabled = true; go.classList.add('ux-loading'); });
    window.addEventListener('pageshow', () => { go.disabled = false; go.classList.remove('ux-loading'); });
  });

  const show = byId('gateShow');
  const password = byId('id_password');
  if (show && password) {
    show.hidden = false;
    show.addEventListener('click', () => {
      const open = password.type === 'password';
      password.type = open ? 'text' : 'password';
      show.setAttribute('aria-pressed', String(open));
      password.focus();
    });
  }

  /* One field for the browser, the phone's keyboard and a reader; six boxes for the eye. */
  const code = byId('id_code');
  const holder = byId('gateCode');
  if (code && holder) {
    const digits = (text) => String(text || '')
      .replace(/[\u0660-\u0669]/g, (d) => String(d.charCodeAt(0) - 0x0660))
      .replace(/[\u06f0-\u06f9]/g, (d) => String(d.charCodeAt(0) - 0x06f0))
      .replace(/\D/g, '').slice(0, 6);
    const boxes = Array.from({ length: 6 }, () => document.createElement('span'));
    const row = document.createElement('div');
    row.className = 'gate-digits';
    row.setAttribute('aria-hidden', 'true');
    row.append(...boxes);
    holder.append(row);
    holder.classList.add('is-boxed');
    const draw = () => {
      boxes.forEach((box, i) => {
        box.textContent = code.value[i] || '';
        box.classList.toggle('is-next', i === Math.min(code.value.length, 5));
      });
    };
    const put = (text) => {
      code.value = digits(text);
      code.setSelectionRange(code.value.length, code.value.length);
      draw();
    };
    code.addEventListener('input', () => { code.removeAttribute('aria-invalid'); put(code.value); });
    /* A code copied with a space in it is longer than the field takes. */
    code.addEventListener('paste', (event) => {
      const text = digits(event.clipboardData && event.clipboardData.getData('text'));
      if (!text) return;
      event.preventDefault();
      put(text);
    });
    code.addEventListener('focus', () => code.setSelectionRange(code.value.length, code.value.length));
    window.addEventListener('pageshow', draw);
    draw();
  }

  /* The server holds the real wait: an early request is refused there whatever this clock says. */
  const again = byId('otpResendBtn');
  if (again) {
    const seconds = Math.max(0, parseInt(again.dataset.remaining || '0', 10));
    const endsAt = parseInt(again.dataset.deadlineMs || '0', 10) || Date.now() + seconds * 1000;
    const status = byId('otpResendStatus');
    let clock = 0;
    const draw = () => {
      const left = Math.max(0, Math.ceil((endsAt - Date.now()) / 1000));
      again.disabled = left > 0;
      if (left > 0) {
        const words = document.createElement('span');
        const time = document.createElement('bdi');
        time.dir = 'ltr';
        time.textContent = `${Math.floor(left / 60)}:${String(left % 60).padStart(2, '0')}`;
        words.append(`${again.dataset.wait} `, time);
        again.replaceChildren(words);
        return;
      }
      window.clearInterval(clock);
      again.textContent = again.dataset.ready;
      if (seconds > 0) status.textContent = again.dataset.readySaid;
    };
    draw();
    if (seconds > 0) clock = window.setInterval(draw, 1000);
    window.addEventListener('pageshow', draw);
    document.addEventListener('visibilitychange', () => { if (!document.hidden) draw(); });
    again.form.addEventListener('submit', () => { again.disabled = true; });
  }
})();
