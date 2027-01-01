/* One person's roles: a switch for each role, the places it works in, an end date, and
   beside them what all of it allows. The server says what that is and what a save would
   change (`preview`); this page only asks and shows. Whose advisor somebody is comes from
   the university's portal: the page shows it, and no switch or button takes it away. */
(() => {
  'use strict';
  const { send, say } = window.PeopleForms;
  const q = id => document.getElementById(id);
  const IS_AR = document.documentElement.lang === 'ar';
  const DATA = JSON.parse(q('ppData').textContent);

  const T = {
    where: IS_AR ? 'النطاق' : 'Where',
    side: IS_AR ? 'الفئة' : 'Side',
    choose: IS_AR ? 'اختر…' : 'Choose…',
    college: IS_AR ? 'الكلية كاملة' : 'Whole college',
    departments: IS_AR ? 'الأقسام' : 'Departments',
    programmes: IS_AR ? 'البرامج' : 'Programmes',
    sides: { B: IS_AR ? 'الطلاب والطالبات' : 'Men and women', M: IS_AR ? 'الطلاب' : 'Men', F: IS_AR ? 'الطالبات' : 'Women' },
    add: IS_AR ? 'إضافة نطاق' : 'Add another place',
    remove: IS_AR ? 'إزالة هذا النطاق' : 'Remove this place',
    until: IS_AR ? 'آخر يوم (اختياري)' : 'Last day (optional)',
    ended: IS_AR ? 'انتهى هذا الدور. غيّر التاريخ ليعود، أو أوقفه.' : 'This role has ended. Change the date to give it again, or switch it off.',
    advisor: IS_AR ? 'المرشد' : 'Advisor',
    allHaveOne: IS_AR ? 'لكل مرشد حساب.' : 'Every advisor has an account.',
    stays: IS_AR ? 'لماذا يبقى هذا الدور' : 'Why this role stays',
    staysWhy: IS_AR ? 'تحدد بوابة الجامعة طلاب كل مرشد، فيبقى هذا الدور مهما أضفت من أدوار أخرى.' : 'The university portal says which students an advisor has, so this role stays whatever else you give.',
    everything: IS_AR ? 'يشمل الكلية كاملة. تُطلب كلمة مرورك عند الحفظ.' : 'Covers the whole college. Your own password is asked when you save.',
    incomplete: IS_AR ? 'اختر نطاق عمل هذا الدور.' : 'Choose where this role works.',
    saved: IS_AR ? 'حسب الأدوار المحفوظة.' : 'With the saved roles.',
    unsaved: IS_AR ? 'حسب التغييرات التي لم تُحفظ بعد.' : 'With the changes you have not saved yet.',
    changes: IS_AR ? 'لديك تغييرات غير محفوظة.' : 'You have unsaved changes.',
    edit: IS_AR ? 'يعدّل' : 'Changes',
    view: IS_AR ? 'يطّلع' : 'Views',
    none: IS_AR ? 'لا شيء' : 'No access',
    given: IS_AR ? 'دور جديد' : 'New role',
    changed: IS_AR ? 'تغيّر' : 'Changed',
    endedNow: IS_AR ? 'ينتهي الآن' : 'Ends now',
    from: IS_AR ? 'كان:' : 'Was:',
    to: IS_AR ? 'يصبح:' : 'Becomes:',
    noEnd: IS_AR ? 'دون تاريخ انتهاء' : 'no last day',
    accountOf: IS_AR ? 'حساب المرشد' : 'Account of the advisor',
    account: {
      password: {
        title: IS_AR ? 'كلمة مرور جديدة' : 'New password',
        text: IS_AR ? 'يخرج هذا الشخص من كل أجهزته.' : 'This person is signed out everywhere.',
        go: IS_AR ? 'تعيين' : 'Set it',
      },
      off: {
        title: IS_AR ? 'إيقاف الحساب؟' : 'Switch the account off?',
        text: IS_AR ? 'يخرج فورًا ولا يستطيع الدخول حتى تعيد تشغيله.' : 'They are signed out at once and cannot sign in until you switch it on again.',
        go: IS_AR ? 'إيقاف' : 'Switch off',
      },
      on: {
        title: IS_AR ? 'تشغيل الحساب؟' : 'Switch the account on?',
        text: IS_AR ? 'يستطيع الدخول من جديد بأدواره كما هي.' : 'They can sign in again, with their roles as they are.',
        go: IS_AR ? 'تشغيل' : 'Switch on',
      },
      delete: {
        title: IS_AR ? 'حذف الحساب نهائيًا؟' : 'Delete the account for good?',
        text: IS_AR ? 'يُحذف الحساب وسجل أدواره، ولا يمكن التراجع.' : 'The account and the history of its roles are deleted. This cannot be undone.',
        go: IS_AR ? 'حذف' : 'Delete',
      },
    },
    passwordSet: IS_AR ? 'عُيّنت كلمة المرور الجديدة' : 'The new password is set',
  };

  /* ── Account: password, on, off, delete ── */
  const accountDialog = q('ppAccountDialog');
  let doing = '';

  document.querySelectorAll('[data-pp-do]').forEach(button => {
    button.addEventListener('click', () => {
      doing = button.dataset.ppDo;
      const words = T.account[doing];
      q('ppAccountForm').reset();
      say(q('ppAccountError'), '');
      q('ppAccountDialogTitle').textContent = words.title;
      q('ppAccountDialogText').textContent = words.text;
      const go = q('ppAccountGo');
      go.textContent = words.go;
      go.disabled = false;
      go.classList.toggle('btn-danger', doing === 'delete');
      go.classList.toggle('btn-primary', doing !== 'delete');
      accountDialog.querySelectorAll('[data-pp-part]').forEach(part => {
        part.hidden = part.dataset.ppPart === 'own' ? !DATA.superuser : part.dataset.ppPart !== doing;
      });
      window.UXControls.dialog.open(accountDialog, { returnFocus: () => button });
    });
  });

  q('ppAccountForm').addEventListener('submit', async event => {
    event.preventDefault();
    const go = q('ppAccountGo');
    if (go.disabled) return;
    go.disabled = true;
    say(q('ppAccountError'), '');
    const body = { password: q('ppOwnPassword').value };
    if (doing === 'password') body.first_password = q('ppFirstPassword').value;
    if (doing === 'delete') body.username = q('ppTyped').value;
    if (doing === 'on' || doing === 'off') body.active = doing === 'on';
    const url = doing === 'password' ? DATA.urls.set_password : doing === 'delete' ? DATA.urls.delete : DATA.urls.set_active;
    const answer = await send(url, body);
    go.disabled = false;
    if (!answer.ok) {
      say(q('ppAccountError'), answer.error);
      return;
    }
    if (doing === 'password') {
      window.UXControls.dialog.close(accountDialog, 'done');
      notify.success(T.passwordSet);
      return;
    }
    leaving = true;
    if (doing === 'delete') window.location.assign(answer.url);
    else window.location.reload();
  });

  /* ── Roles ── */
  let leaving = false;
  const host = q('ppRoles');
  if (!host) return; // a student's account has none

  const ROLES = new Map(DATA.roles.map(role => [role.role, role]));
  const place = area => (area.kind === 'college' ? 'college' : area.kind ? `${area.kind}:${area.code}` : '');
  const areaOf = (value, side) => {
    const at = value.indexOf(':');
    if (at < 0) return { kind: value, code: '', side };
    return { kind: value.slice(0, at), code: value.slice(at + 1), side };
  };

  /* An advisor's account keeps the role Advisor, without a last day. One from before that rule
     may hold it only for a time, or not at all: then its switch works like any other, and the
     next save gives the role back. */
  const SETTLED = Boolean(DATA.advisor) && DATA.held.some(held => held.role === 'advisor' && !held.ends_on);

  /* What the page shows: one entry for every role, held or not; and the advisor chosen for an
     account that is nobody's yet. */
  let state;
  let chosen;
  function load() {
    state = new Map(DATA.roles.map(({ role }) => [role, { on: false, areas: [], ends_on: '', note: '' }]));
    DATA.held.forEach(held => state.set(held.role, {
      on: true, areas: held.areas.map(area => ({ ...area })), ends_on: held.ends_on, note: held.note,
    }));
    chosen = '';
  }

  const missing = role => {
    const now = state.get(role);
    return now.on && ROLES.get(role).asks === 'areas' && !now.areas.some(area => area.kind);
  };
  /* The roles as the server reads them; one without a place yet is left out. */
  const specs = () => [...state].filter(([role, now]) => now.on && !missing(role)).map(([role, now]) => ({
    role, ends_on: now.ends_on, note: now.note, areas: now.areas.filter(area => area.kind),
  }));
  const payload = () => ({ roles: specs(), advisor_id: chosen });
  const plain = roles => JSON.stringify(roles.map(one => ({
    ...one, areas: one.areas.map(area => `${place(area)}/${area.side}`).sort(),
  })).sort((a, b) => (a.role < b.role ? -1 : 1)));
  load();
  const savedRoles = plain(specs());
  const dirty = () => plain(specs()) !== savedRoles || [...state.keys()].some(missing) || Boolean(chosen);

  const REMOVE = safeHtml`<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" aria-hidden="true"><line x1="18" y1="6" x2="6" y2="18"/><line x1="6" y1="6" x2="18" y2="18"/></svg>`;
  const INFO = safeHtml`<svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M12 21a9 9 0 1 0 0-18 9 9 0 0 0 0 18zM12 11v5M12 8h.01"/></svg>`;

  const option = (value, name) => safeHtml`<option value="${value}">${name}</option>`;
  const placeOptions = area => safeHtml`${place(area) ? '' : option('', T.choose)}${option('college', T.college)}
      <optgroup label="${T.departments}">${DATA.departments.map(one => option(`department:${one.code}`, one.name))}</optgroup>
      <optgroup label="${T.programmes}">${DATA.programmes.map(one => option(`programme:${one.code}`, one.name))}</optgroup>`;

  function areaRow(role, area, index) {
    const id = `pp-${role}-${index}`;
    return safeHtml`<div class="pp-area" data-index="${index}">
      <div class="ux-field pp-area-place">
        <label class="ux-field-label" for="${id}-place">${T.where}</label>
        <select id="${id}-place" class="form-select" data-part="place">${placeOptions(area)}</select>
      </div>
      <div class="ux-field">
        <label class="ux-field-label" for="${id}-side">${T.side}</label>
        <select id="${id}-side" class="form-select" data-part="side">${['B', 'M', 'F'].map(side => option(side, T.sides[side]))}</select>
      </div>
      <button type="button" class="btn btn-neutral btn-icon" data-part="remove" aria-label="${T.remove}" title="${T.remove}">${REMOVE}</button>
    </div>`;
  }

  const today = () => new Intl.DateTimeFormat('en-CA', { timeZone: 'Asia/Riyadh' }).format(new Date());

  /* Whose account it is: said, or for one of nobody's asked. */
  function advisorField() {
    if (DATA.advisor) {
      return safeHtml`<div class="pp-advises">
        <span class="pp-chip"><strong>${DATA.advisor.name}</strong>${DATA.advisor.places.map(words => safeHtml`<span>${words}</span>`)}</span>
        <button type="button" class="ux-info" aria-label="${T.stays}" aria-describedby="ppStaysWhy">${INFO}</button>
        <span id="ppStaysWhy" hidden>${T.staysWhy}</span>
      </div>`;
    }
    if (!DATA.advisors.length) return safeHtml`<p class="ux-field-hint">${T.allHaveOne}</p>`;
    return safeHtml`<div class="ux-field pp-link">
        <label class="ux-field-label" for="ppAdvisor">${T.advisor}</label>
        <select id="ppAdvisor" class="form-select" data-part="advisor">${option('', T.choose)}${DATA.advisors.map(one => option(one.id, one.department ? `${one.name} (${one.department})` : one.name))}</select>
      </div>`;
  }

  function roleBody(role) {
    const now = state.get(role);
    const { asks } = ROLES.get(role);
    // An advisor's account gets that role without a last day.
    const lasting = asks === 'advisor' && Boolean(DATA.advisor || chosen) && !now.ends_on;
    const ended = now.ends_on && now.ends_on < today();
    return safeHtml`${asks === 'areas' ? safeHtml`<div class="pp-areas">${now.areas.map((area, index) => areaRow(role, area, index))}</div>
      <button type="button" class="btn btn-sm btn-neutral" data-part="add">${T.add}</button>` : ''}
      ${asks === 'advisor' ? advisorField() : ''}
      ${asks ? '' : safeHtml`<p class="ux-field-hint">${T.everything}</p>`}
      ${lasting ? '' : safeHtml`<div class="ux-field pp-until">
        <label class="ux-field-label" for="pp-${role}-until">${T.until}</label>
        <input id="pp-${role}-until" class="form-control" type="date" dir="ltr" data-part="until" value="${now.ends_on}">
      </div>
      ${ended ? safeHtml`<p class="ux-field-hint pp-ended">${T.ended}</p>` : ''}`}
      <p class="ux-field-error" data-part="error" role="alert" hidden></p>`;
  }

  const card = role => host.querySelector(`[data-role="${CSS.escape(role)}"]`);

  /* What each row holds; a place taken by one row is closed in the others. */
  function fillAreas(role, body) {
    const { areas } = state.get(role);
    const taken = new Set(areas.map(place).filter(Boolean));
    body.querySelectorAll('[data-index]').forEach(row => {
      const area = areas[Number(row.dataset.index)];
      const select = row.querySelector('[data-part="place"]');
      select.value = place(area);
      [...select.options].forEach(one => { one.disabled = !one.selected && taken.has(one.value); });
      row.querySelector('[data-part="side"]').value = area.side;
      row.querySelector('[data-part="remove"]').hidden = areas.length < 2;
    });
  }

  /* Draws one role's fields again; focus goes to `focus`, a selector inside them. */
  function drawBody(role, focus) {
    const body = card(role).querySelector('.pp-role-body');
    body.hidden = !state.get(role).on;
    body.innerHTML = String(state.get(role).on ? roleBody(role) : safeHtml``);
    fillAreas(role, body);
    const whose = body.querySelector('[data-part="advisor"]');
    if (whose) whose.value = chosen;
    const target = focus && body.querySelector(focus);
    if (target) target.focus();
  }

  function draw() {
    host.innerHTML = String(safeHtml`${DATA.roles.map(({ role, name, about }) => safeHtml`<section class="pp-role" data-role="${role}" aria-labelledby="pp-${role}-name">
      <label class="pp-role-head">
        <input type="checkbox" role="switch" class="pp-switch" data-part="on" aria-describedby="pp-${role}-about">
        <span><strong id="pp-${role}-name">${name}</strong><span class="pp-role-about" id="pp-${role}-about">${about}</span></span>
      </label>
      <div class="pp-role-body" hidden></div>
    </section>`)}`);
    DATA.roles.forEach(({ role, asks }) => {
      const mark = card(role).querySelector('.pp-switch');
      mark.checked = state.get(role).on;
      mark.disabled = asks === 'advisor' && SETTLED;
      drawBody(role);
    });
  }

  /* ── What the roles allow ── */
  function drawCan(things) {
    q('ppCan').innerHTML = String(safeHtml`${things.map(thing => safeHtml`<div class="pp-can-row${thing.edit || thing.view ? '' : ' is-none'}">
      <dt>${thing.name}</dt>
      <dd>${thing.edit ? safeHtml`<span class="pp-level is-edit"><b>${T.edit}</b> ${thing.edit}</span>` : ''}
        ${thing.view ? safeHtml`<span class="pp-level is-view"><b>${T.view}</b> ${thing.view}</span>` : ''}
        ${thing.edit || thing.view ? '' : safeHtml`<span class="pp-level">${T.none}</span>`}</dd>
    </div>`)}`);
  }

  function showErrors(answer) {
    DATA.roles.forEach(({ role }) => {
      const line = card(role).querySelector('[data-part="error"]');
      if (line) say(line, answer && !answer.ok && answer.role === role ? answer.error : '');
    });
    if (answer && !answer.ok && !answer.role) notify.error(answer.error);
  }

  let asked = 0;
  let waiting = 0;
  async function preview() {
    const mine = ++asked;
    const answer = await send(DATA.urls.preview, payload());
    if (mine !== asked) return null; // a later change asked again
    showErrors(answer);
    if (answer.ok) {
      drawCan(answer.can);
      q('ppCanLead').textContent = dirty() ? T.unsaved : T.saved;
    }
    return answer;
  }

  function changed() {
    const is = dirty();
    q('ppBar').hidden = !is;
    q('ppBarText').textContent = is ? T.changes : '';
    q('ppSaved').hidden = true;
    clearTimeout(waiting);
    waiting = setTimeout(preview, 250);
  }

  host.addEventListener('change', event => {
    const section = event.target.closest('[data-role]');
    const part = event.target.dataset.part;
    if (!section || !part) return;
    const { role } = section.dataset;
    const now = state.get(role);
    const row = event.target.closest('[data-index]');
    if (part === 'on') {
      now.on = event.target.checked;
      if (ROLES.get(role).asks === 'advisor') chosen = '';
      if (now.on && ROLES.get(role).asks === 'areas' && !now.areas.length) now.areas.push({ kind: '', code: '', side: 'B' });
      drawBody(role);
    } else if (part === 'until') {
      now.ends_on = event.target.value;
    } else if (part === 'advisor') {
      chosen = event.target.value;
      if (chosen) now.ends_on = ''; // its field goes as well
      drawBody(role, '[data-part="advisor"]');
    } else if (row) {
      const index = Number(row.dataset.index);
      const area = now.areas[index];
      now.areas[index] = part === 'place' ? areaOf(event.target.value, area.side) : { ...area, side: event.target.value };
      drawBody(role, `[data-index="${index}"] [data-part="${part}"]`);
    }
    changed();
  });

  host.addEventListener('click', event => {
    const button = event.target.closest('button[data-part]');
    if (!button) return;
    const { role } = button.closest('[data-role]').dataset;
    const now = state.get(role);
    const part = button.dataset.part;
    if (part === 'add') {
      now.areas.push({ kind: '', code: '', side: 'B' });
      drawBody(role, `[data-index="${now.areas.length - 1}"] [data-part="place"]`);
    } else if (part === 'remove') {
      const index = Number(button.closest('[data-index]').dataset.index);
      now.areas.splice(index, 1);
      drawBody(role, `[data-index="${Math.min(index, now.areas.length - 1)}"] [data-part="place"]`);
    } else {
      return;
    }
    changed();
  });

  q('ppUndo').addEventListener('click', () => {
    load();
    draw();
    changed();
    host.querySelector('[data-part="on"]:enabled').focus();
  });

  /* ── Review, then save ── */
  const reviewDialog = q('ppReviewDialog');

  function drawReview(answer) {
    const line = one => {
      // A role that works everywhere has only its last day to tell.
      const words = { given: T.given, ended: T.endedNow, changed: T.changed }[one.kind];
      return safeHtml`<li class="pp-change is-${one.kind}"><span class="pp-change-kind">${words}</span> <strong>${one.role}</strong>
        ${one.kind === 'changed' ? safeHtml`<span class="pp-change-was"><b>${T.from}</b> ${one.before || T.noEnd}</span>` : ''}
        ${one.kind === 'changed' ? safeHtml`<span><b>${T.to}</b> ${one.after || T.noEnd}</span>` : one.after ? safeHtml`<span>${one.after}</span>` : ''}
        ${one.kind === 'ended' && one.before ? safeHtml`<span>${one.before}</span>` : ''}</li>`;
    };
    const whose = answer.advisor
      ? safeHtml`<li class="pp-change is-given"><span class="pp-change-kind">${T.accountOf}</span> <strong><bdi>${answer.advisor}</bdi></strong></li>`
      : '';
    q('ppChanges').innerHTML = String(safeHtml`${answer.changes.map(line)}${whose}`);
    q('ppWarnings').innerHTML = String(safeHtml`${answer.warnings.map(text => safeHtml`<li>${text}</li>`)}`);
    q('ppWarnings').hidden = !answer.warnings.length;
    q('ppReviewPasswordField').hidden = !answer.needs_password;
    q('ppReviewPassword').value = '';
    say(q('ppReviewError'), '');
  }

  q('ppReview').addEventListener('click', async () => {
    const lacking = DATA.roles.map(one => one.role).find(missing);
    if (lacking) {
      say(card(lacking).querySelector('[data-part="error"]'), T.incomplete);
      card(lacking).querySelector('[data-part="place"]').focus();
      return;
    }
    clearTimeout(waiting);
    const button = q('ppReview');
    button.disabled = true;
    const answer = await preview();
    button.disabled = false;
    if (!answer || !answer.ok) return;
    if (!answer.changes.length && !answer.advisor) {
      // Changed and changed back.
      changed();
      return;
    }
    drawReview(answer);
    window.UXControls.dialog.open(reviewDialog, {
      initialFocus: () => (answer.needs_password ? q('ppReviewPassword') : q('ppSave')),
      returnFocus: () => button,
    });
  });

  q('ppReviewForm').addEventListener('submit', async event => {
    event.preventDefault();
    const button = q('ppSave');
    if (button.disabled) return;
    button.disabled = true;
    say(q('ppReviewError'), '');
    const answer = await send(DATA.urls.save, { ...payload(), version: DATA.version, password: q('ppReviewPassword').value });
    if (answer.ok) {
      leaving = true;
      window.location.assign(answer.url.includes('user-management') ? `${answer.url}?saved=1` : answer.url);
      return;
    }
    button.disabled = false;
    if (answer.code === 'PASSWORD_NEEDED') q('ppReviewPasswordField').hidden = false;
    say(q('ppReviewError'), answer.error);
  });

  window.addEventListener('beforeunload', event => {
    if (!leaving && dirty()) event.preventDefault();
  });

  draw();
  if (new URLSearchParams(window.location.search).has('saved')) {
    q('ppSaved').hidden = false;
    window.history.replaceState(null, '', window.location.pathname);
  }
})();
