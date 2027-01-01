/* One account: a tick for each role it has, the places a role works in, its last day, and what all
   of it allows; and the account itself (first password, off and on, delete). The server says what
   the roles allow and what a save would change (`preview`); this script asks and shows.
   It serves every `[data-person]`: the account on its own page (person.html), and the part of that
   page which list-page.js puts beside the list (partials/person_beside.html). The two windows
   belong to the page (partials/person_dialogs.html) and are for one account at a time.
   Whose advisor somebody is comes from the university's portal: it is said, and no tick or button
   takes it away. */
(() => {
  'use strict';
  const { send, say } = window.PeopleForms;
  const q = id => document.getElementById(id);
  const IS_AR = document.documentElement.lang === 'ar';

  const T = {
    where: IS_AR ? 'مكان العمل' : 'where',
    side: IS_AR ? 'الفئة' : 'men or women',
    choose: IS_AR ? 'اختر…' : 'Choose…',
    college: IS_AR ? 'الكلية كاملة' : 'Whole college',
    departments: IS_AR ? 'الأقسام' : 'Departments',
    programmes: IS_AR ? 'البرامج' : 'Programmes',
    sides: { B: IS_AR ? 'الطلاب والطالبات' : 'Men and women', M: IS_AR ? 'الطلاب' : 'Men', F: IS_AR ? 'الطالبات' : 'Women' },
    add: IS_AR ? 'مكان آخر' : 'Another place',
    remove: IS_AR ? 'إزالة هذا المكان' : 'Remove this place',
    until: IS_AR ? 'آخر يوم' : 'Last day',
    ended: IS_AR ? 'انتهى هذا الدور. غيّر آخر يوم ليعود.' : 'This role has ended. Change its last day to give it again.',
    advisor: IS_AR ? 'المرشد' : 'Advisor',
    allHaveOne: IS_AR ? 'لكل مرشد حساب.' : 'Every advisor has an account.',
    stays: IS_AR ? 'لماذا يبقى هذا الدور' : 'Why this role stays',
    staysWhy: IS_AR ? 'تحدد بوابة الجامعة طلاب كل مرشد، فيبقى هذا الدور مهما أضفت من أدوار أخرى.' : 'The university portal says which students an advisor has, so this role stays whatever else you give.',
    everything: IS_AR ? 'الكلية كاملة. تُطلب كلمة مرورك عند الحفظ.' : 'The whole college. Saving asks for your own password.',
    incomplete: IS_AR ? 'اختر مكان عمل هذا الدور.' : 'Choose where this role works.',
    unsaved: IS_AR ? 'بعد حفظ التغييرات' : 'Once the changes are saved',
    changes: IS_AR ? 'لم يُحفظ بعد' : 'Not saved yet',
    edit: IS_AR ? 'يعدّل' : 'Changes',
    view: IS_AR ? 'يطّلع' : 'Views',
    comma: IS_AR ? '، ' : ', ',
    given: IS_AR ? 'دور جديد' : 'New role',
    changed: IS_AR ? 'تغيّر' : 'Changed',
    endedNow: IS_AR ? 'ينتهي الآن' : 'Ends now',
    from: IS_AR ? 'كان:' : 'Was:',
    to: IS_AR ? 'يصبح:' : 'Becomes:',
    noEnd: IS_AR ? 'دون تاريخ انتهاء' : 'no last day',
    accountOf: IS_AR ? 'حساب المرشد' : 'Account of the advisor',
    account: {
      password: {
        title: IS_AR ? 'كلمة مرور أولى جديدة' : 'New first password',
        text: IS_AR ? 'يخرج هذا الشخص من كل أجهزته.' : 'This person is signed out everywhere.',
        go: IS_AR ? 'تعيين' : 'Set it',
      },
      off: {
        title: IS_AR ? 'إيقاف الحساب؟' : 'Turn the account off?',
        text: IS_AR ? 'يخرج فورًا ولا يستطيع الدخول حتى تعيد تشغيله. تبقى أدواره وسجله.' : 'They are signed out at once and cannot sign in until you turn it on again. The roles and their history stay.',
        go: IS_AR ? 'إيقاف' : 'Turn off',
      },
      on: {
        title: IS_AR ? 'تشغيل الحساب؟' : 'Turn the account on?',
        text: IS_AR ? 'يستطيع الدخول من جديد بأدواره كما هي.' : 'They can sign in again, with their roles as they are.',
        go: IS_AR ? 'تشغيل' : 'Turn on',
      },
      delete: {
        title: IS_AR ? 'حذف الحساب نهائيًا؟' : 'Delete the account for good?',
        text: IS_AR ? 'يُحذف الحساب وسجل أدواره، ولا يمكن التراجع.' : 'The account and the history of its roles are deleted. This cannot be undone.',
        go: IS_AR ? 'حذف' : 'Delete',
      },
    },
    passwordSet: IS_AR ? 'عُيّنت كلمة المرور الجديدة' : 'The new password is set',
  };

  const accountDialog = q('ppAccountDialog');
  if (!accountDialog) return; // a list of nobody, or of people who have no account
  const reviewDialog = q('ppReviewDialog');
  const panel = q('ppSide'); // there, an account opens beside the list

  const opened = new Map(); // by username: whether it has changes, and which
  let leaving = false;
  window.addEventListener('beforeunload', event => {
    if (!leaving && [...opened.values()].some(one => one.dirty())) event.preventDefault();
  });

  /* Changes that were begun on one account are put back when the page is read again because another
     was saved: in this tab alone, for a minute, and unless the account was changed meanwhile. */
  const BEGUN = 'people-begun';
  let begun = {};
  try {
    const { at, accounts } = JSON.parse(window.sessionStorage.getItem(BEGUN)) || {};
    window.sessionStorage.removeItem(BEGUN);
    if (Date.now() - at < 60000) begun = accounts;
  } catch (_error) { /* Nothing is kept in this browser. */ }
  window.addEventListener('pagehide', () => {
    for (const [username, one] of opened) if (one.dirty()) begun[username] = one.changes();
    if (!Object.keys(begun).length) return;
    try {
      window.sessionStorage.setItem(BEGUN, JSON.stringify({ at: Date.now(), accounts: begun }));
    } catch (_error) { /* As above. */ }
  });

  // ── The account itself ──
  let asked = null; // { data, doing }

  function ask(data, button) {
    const doing = button.dataset.ppDo;
    const words = T.account[doing];
    asked = { data, doing };
    q('ppAccountForm').reset();
    say(q('ppAccountError'), '');
    q('ppAccountDialogTitle').textContent = words.title;
    q('ppAccountDialogText').textContent = words.text;
    q('ppAccountWho').textContent = data.name;
    q('ppTypedName').textContent = data.username;
    const go = q('ppAccountGo');
    go.textContent = words.go;
    go.disabled = false;
    go.classList.toggle('btn-danger', doing === 'delete');
    go.classList.toggle('btn-primary', doing !== 'delete');
    for (const part of accountDialog.querySelectorAll('[data-pp-part]')) {
      part.hidden = part.dataset.ppPart === 'own' ? !data.superuser : part.dataset.ppPart !== doing;
    }
    window.UXControls.dialog.open(accountDialog, { returnFocus: () => button });
  }

  q('ppAccountForm').addEventListener('submit', async event => {
    event.preventDefault();
    const go = q('ppAccountGo');
    if (go.disabled) return;
    go.disabled = true;
    say(q('ppAccountError'), '');
    const { data: { urls }, doing } = asked;
    const body = { password: q('ppOwnPassword').value };
    if (doing === 'password') body.first_password = q('ppNextPassword').value;
    if (doing === 'delete') body.username = q('ppTyped').value;
    if (doing === 'on' || doing === 'off') body.active = doing === 'on';
    const url = doing === 'password' ? urls.set_password : doing === 'delete' ? urls.delete : urls.set_active;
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

  // ── The review, and the save ──
  let reviewed = null; // { data, wanted }

  function drawReview(answer) {
    const line = one => {
      const [tone, kind] = { given: ['ok', T.given], ended: ['critical', T.endedNow], changed: ['info', T.changed] }[one.kind];
      // A role that works everywhere has only its last day to tell.
      return safeHtml`<li><b>${one.role}</b> <span class="pill-status" data-tone="${tone}">${kind}</span>
        ${one.kind === 'changed' ? safeHtml`<p>${T.from} ${one.before || T.noEnd}</p><p>${T.to} ${one.after || T.noEnd}</p>` : ''}
        ${one.kind === 'given' && one.after ? safeHtml`<p>${one.after}</p>` : ''}
        ${one.kind === 'ended' && one.before ? safeHtml`<p>${one.before}</p>` : ''}</li>`;
    };
    const whose = answer.advisor ? safeHtml`<li><b><bdi>${answer.advisor}</bdi></b> <span class="pill-status" data-tone="ok">${T.accountOf}</span></li>` : '';
    q('ppChanges').innerHTML = String(safeHtml`${answer.changes.map(line)}${whose}`);
    q('ppWarnings').innerHTML = String(safeHtml`${answer.warnings.map(text => safeHtml`<li>${uiIcon('warning', 16)}<span>${text}</span></li>`)}`);
    q('ppWarnings').hidden = !answer.warnings.length;
    q('ppReviewPasswordField').hidden = !answer.needs_password;
    q('ppReviewPassword').value = '';
    say(q('ppReviewError'), '');
  }

  function review(data, wanted, answer, button) {
    reviewed = { data, wanted };
    q('ppReviewWho').textContent = data.name;
    drawReview(answer);
    window.UXControls.dialog.open(reviewDialog, {
      initialFocus: () => (answer.needs_password ? q('ppReviewPassword') : q('ppSave')),
      returnFocus: () => button,
    });
  }

  /* The same account again, on its page or open beside the list. Who has just ended their own
     superuser role may open neither: the server says where they go. */
  function again(url) {
    leaving = true;
    const still = url.includes('user-management');
    const next = new URL(still && panel ? window.location.href : url, window.location.href);
    if (still) next.searchParams.set('saved', '1');
    window.location.assign(next.href);
  }

  q('ppReviewForm').addEventListener('submit', async event => {
    event.preventDefault();
    const button = q('ppSave');
    if (button.disabled) return;
    button.disabled = true;
    say(q('ppReviewError'), '');
    const { data, wanted } = reviewed;
    const answer = await send(data.urls.save, { ...wanted, version: data.version, password: q('ppReviewPassword').value });
    if (answer.ok) {
      again(answer.url);
      return;
    }
    button.disabled = false;
    if (answer.code === 'PASSWORD_NEEDED') q('ppReviewPasswordField').hidden = false;
    say(q('ppReviewError'), answer.error);
  });

  // ── One account ──
  function edit(root) {
    const at = id => root.querySelector(`#${id}`);
    const DATA = JSON.parse(at('ppData').textContent);
    for (const button of root.querySelectorAll('[data-pp-do]')) button.addEventListener('click', () => ask(DATA, button));

    // Who opens what one account can do sees it of the next one too.
    const allows = at('ppAllows');
    if (allows) {
      allows.open = window.UXControls.disclosure.isOpen('person-can', false);
      allows.addEventListener('toggle', () => window.UXControls.disclosure.remember('person-can', allows.open));
    }

    const host = at('ppRoles');
    if (!host) return; // a student's account has none

    const ROLES = new Map(DATA.roles.map(role => [role.role, role]));
    const holds = role => DATA.held.some(held => held.role === role);
    // What somebody has stands first.
    const LISTED = [...DATA.roles].sort((a, b) => Number(holds(b.role)) - Number(holds(a.role)));
    const place = area => (area.kind === 'college' ? 'college' : area.kind ? `${area.kind}:${area.code}` : '');
    const areaOf = (value, side) => {
      const colon = value.indexOf(':');
      if (colon < 0) return { kind: value, code: '', side };
      return { kind: value.slice(0, colon), code: value.slice(colon + 1), side };
    };

    /* An advisor's account keeps the role Advisor, without a last day. One from before that rule
       may hold it only for a time, or not at all: then its tick works like any other, and the
       next save gives the role back. */
    const SETTLED = Boolean(DATA.advisor) && DATA.held.some(held => held.role === 'advisor' && !held.ends_on);

    /* What is shown: one entry for every role, held or not (`limited`: its last day was asked
       for); and the advisor chosen for an account that is nobody's yet. */
    let state;
    let chosen;
    function load() {
      state = new Map(DATA.roles.map(({ role }) => [role, { on: false, areas: [], ends_on: '', note: '', limited: false }]));
      DATA.held.forEach(held => state.set(held.role, {
        on: true, areas: held.areas.map(area => ({ ...area })), ends_on: held.ends_on, note: held.note, limited: Boolean(held.ends_on),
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
    opened.set(DATA.username, { dirty, changes: () => ({ version: DATA.version, roles: [...state], chosen }) });
    const left = begun[DATA.username];
    delete begun[DATA.username];
    const putBack = left?.version === DATA.version;
    if (putBack) {
      for (const [role, now] of left.roles) if (state.has(role)) state.set(role, now);
      chosen = left.chosen;
    }

    const option = (value, name) => safeHtml`<option value="${value}">${name}</option>`;
    const placeOptions = area => safeHtml`${place(area) ? '' : option('', T.choose)}${option('college', T.college)}
        <optgroup label="${T.departments}">${DATA.departments.map(one => option(`department:${one.code}`, one.name))}</optgroup>
        <optgroup label="${T.programmes}">${DATA.programmes.map(one => option(`programme:${one.code}`, one.name))}</optgroup>`;
    const labelled = (role, name) => `${ROLES.get(role).name}: ${name}`;
    const sign = (part, icon, name, label) => safeHtml`<button type="button" class="btn-circle" data-part="${part}" aria-label="${label}" title="${name}">${uiIcon(icon, 16)}</button>`;

    const areaRow = (role, area, index) => safeHtml`<div class="pp-place" data-index="${index}">
        <select class="form-select form-select-sm" data-part="place" aria-label="${labelled(role, T.where)}">${placeOptions(area)}</select>
        <div><select class="form-select form-select-sm" data-part="side" aria-label="${labelled(role, T.side)}">${['B', 'M', 'F'].map(side => option(side, T.sides[side]))}</select>${sign('remove', 'close', T.remove, labelled(role, T.remove))}</div>
      </div>`;

    const today = () => new Intl.DateTimeFormat('en-CA', { timeZone: 'Asia/Riyadh' }).format(new Date());

    /* For an account of nobody: whose it is. */
    function advisorField() {
      if (!DATA.advisors.length) return safeHtml`<p class="quiet">${T.allHaveOne}</p>`;
      return safeHtml`<select id="ppAdvisor" class="form-select form-select-sm" data-part="advisor" aria-label="${T.advisor}">${option('', T.choose)}${DATA.advisors.map(one => option(one.id, one.department ? `${one.name} (${one.department})` : one.name))}</select>`;
    }

    /* Who advises, advises without a last day. */
    const lasting = role => ROLES.get(role).asks === 'advisor' && Boolean(DATA.advisor || chosen) && !state.get(role).ends_on;
    const limited = role => !lasting(role) && (state.get(role).limited || Boolean(state.get(role).ends_on));

    const roleSigns = role => safeHtml`${ROLES.get(role).asks === 'areas' ? sign('add', 'plus', T.add, labelled(role, T.add)) : ''}${lasting(role) || limited(role) ? '' : sign('limit', 'calendar', T.until, labelled(role, T.until))}`;

    function roleFields(role) {
      const now = state.get(role);
      const { asks } = ROLES.get(role);
      return safeHtml`${asks === 'areas' ? now.areas.map((area, index) => areaRow(role, area, index)) : ''}
        ${asks === 'advisor' && !DATA.advisor ? advisorField() : ''}
        ${asks ? '' : safeHtml`<p class="quiet">${T.everything}</p>`}
        ${limited(role) ? safeHtml`<label class="pp-last-day"><span>${T.until}</span> <input class="form-control form-control-sm" type="date" dir="ltr" data-part="until" value="${now.ends_on}"></label>` : ''}
        ${now.ends_on && now.ends_on < today() ? safeHtml`<p class="pp-ended">${T.ended}</p>` : ''}
        <p class="ux-field-error" data-part="error" role="alert" hidden></p>`;
    }

    const card = role => host.querySelector(`[data-role="${CSS.escape(role)}"]`);

    /* What each place holds; one that is taken is closed in the others. */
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

    /* Draws what belongs to one role again; the focus goes to `focus`, a selector inside it. */
    function drawRole(role, focus) {
      const { on } = state.get(role);
      const body = card(role).querySelector('.pp-role-body');
      card(role).querySelector('.pp-signs').innerHTML = String(safeHtml`${on ? roleSigns(role) : ''}`);
      card(role).querySelector('.ux-info')?.toggleAttribute('hidden', !on);
      body.innerHTML = String(safeHtml`${on ? roleFields(role) : ''}`);
      // Of who advises there is nothing to ask.
      body.hidden = !on || !body.querySelector(':scope > :not([hidden])');
      fillAreas(role, body);
      const whose = body.querySelector('[data-part="advisor"]');
      if (whose) whose.value = chosen;
      if (focus) body.querySelector(focus)?.focus();
    }

    /* As it is saved, nothing is begun: list-page.js may then put a fresh part in its place. */
    function settle() {
      if (dirty()) return;
      host.querySelectorAll('input').forEach(one => { one.defaultChecked = one.checked; one.defaultValue = one.value; });
      host.querySelectorAll('option').forEach(one => { one.defaultSelected = one.selected; });
    }

    function draw() {
      const why = safeHtml`<button type="button" class="ux-info" aria-label="${T.stays}" aria-describedby="ppStaysWhy">${uiIcon('info', 16)}</button><span id="ppStaysWhy" hidden>${T.staysWhy}</span>`;
      host.innerHTML = String(safeHtml`${LISTED.map(({ role, name, about, asks }) => safeHtml`<li class="pp-role" data-role="${role}">
        <div class="pp-role-head"><label class="tick pp-tick"><input type="checkbox" data-part="on" aria-describedby="pp-${role}-about"><span>${name}</span></label><span id="pp-${role}-about" hidden>${about}</span>${asks === 'advisor' && DATA.advisor ? why : ''}<div class="pp-signs"></div></div>
        <div class="pp-role-body" hidden></div>
      </li>`)}`);
      LISTED.forEach(({ role, asks }) => {
        const mark = card(role).querySelector('[data-part="on"]');
        mark.checked = state.get(role).on;
        mark.disabled = asks === 'advisor' && SETTLED;
        drawRole(role);
      });
      settle();
    }

    // ── What the roles allow ──
    function drawCan(things) {
      const open = things.filter(thing => thing.edit || thing.view);
      const closed = things.filter(thing => !thing.edit && !thing.view);
      at('ppCan').innerHTML = String(safeHtml`${open.map(thing => safeHtml`<div><dt>${thing.name}</dt><dd>${thing.edit ? safeHtml`<span>${T.edit}: ${thing.edit}</span>` : ''}${thing.view ? safeHtml`<span>${T.view}: ${thing.view}</span>` : ''}</dd></div>`)}`);
      at('ppClosed').hidden = !closed.length;
      at('ppClosedNames').textContent = closed.map(thing => thing.name).join(T.comma);
    }

    /* A refusal stands at the role it is about, if that has a place for it. */
    function showErrors(answer) {
      const line = role => card(role)?.querySelector('[data-part="error"]');
      for (const { role } of DATA.roles) if (line(role)) say(line(role), '');
      if (answer.ok) return;
      const mine = answer.role && line(answer.role);
      if (mine) {
        say(mine, answer.error);
        mine.parentElement.hidden = false;
      } else {
        notify.error(answer.error);
      }
    }

    let turn = 0;
    let waiting = 0;
    async function preview() {
      const mine = ++turn;
      const answer = await send(DATA.urls.preview, payload());
      if (mine !== turn) return null; // a later change asked again
      showErrors(answer);
      if (answer.ok) {
        drawCan(answer.can);
        at('ppCanLead').textContent = dirty() ? T.unsaved : '';
      }
      return answer;
    }

    function changed() {
      const is = dirty();
      at('ppUndo').disabled = !is;
      at('ppReview').disabled = !is;
      at('ppBarText').textContent = is ? T.changes : '';
      if (q('ppSaved')) q('ppSaved').hidden = true;
      settle();
      clearTimeout(waiting);
      waiting = setTimeout(preview, 250);
    }

    host.addEventListener('change', event => {
      const section = event.target.closest('[data-role]');
      const { part } = event.target.dataset;
      if (!section || !part) return;
      const { role } = section.dataset;
      const now = state.get(role);
      const row = event.target.closest('[data-index]');
      if (part === 'on') {
        now.on = event.target.checked;
        if (ROLES.get(role).asks === 'advisor') chosen = '';
        if (now.on && ROLES.get(role).asks === 'areas' && !now.areas.length) now.areas.push({ kind: '', code: '', side: 'B' });
        drawRole(role);
      } else if (part === 'until') {
        now.ends_on = event.target.value;
      } else if (part === 'advisor') {
        chosen = event.target.value;
        if (chosen) Object.assign(now, { ends_on: '', limited: false }); // its field goes as well
        drawRole(role, '[data-part="advisor"]');
      } else if (row) {
        const index = Number(row.dataset.index);
        const area = now.areas[index];
        now.areas[index] = part === 'place' ? areaOf(event.target.value, area.side) : { ...area, side: event.target.value };
        drawRole(role, `[data-index="${index}"] [data-part="${part}"]`);
      }
      changed();
    });

    host.addEventListener('click', event => {
      const button = event.target.closest('button[data-part]');
      if (!button) return;
      const { role } = button.closest('[data-role]').dataset;
      const now = state.get(role);
      const { part } = button.dataset;
      if (part === 'limit') {
        now.limited = true;
        drawRole(role, '[data-part="until"]');
        settle(); // nothing is changed yet
        return;
      }
      if (part === 'add') {
        now.areas.push({ kind: '', code: '', side: 'B' });
        drawRole(role, `[data-index="${now.areas.length - 1}"] [data-part="place"]`);
      } else {
        const index = Number(button.closest('[data-index]').dataset.index);
        now.areas.splice(index, 1);
        drawRole(role, `[data-index="${Math.min(index, now.areas.length - 1)}"] [data-part="place"]`);
      }
      changed();
    });

    at('ppUndo').addEventListener('click', () => {
      load();
      draw();
      changed();
      host.querySelector('[data-part="on"]:enabled').focus();
    });

    at('ppReview').addEventListener('click', async () => {
      const lacking = LISTED.map(one => one.role).find(missing);
      if (lacking) {
        say(card(lacking).querySelector('[data-part="error"]'), T.incomplete);
        card(lacking).querySelector('[data-part="place"]').focus();
        return;
      }
      clearTimeout(waiting);
      const button = at('ppReview');
      button.disabled = true;
      const answer = await preview();
      button.disabled = false;
      if (!answer || !answer.ok) return;
      // Changed and changed back.
      if (!answer.changes.length && !answer.advisor) changed();
      else review(DATA, payload(), answer, button);
    });

    draw();
    if (putBack) changed();
  }

  for (const root of document.querySelectorAll('[data-person]')) edit(root);
  if (panel) {
    const known = new WeakSet(); // a part comes back as it was left
    panel.addEventListener('beside:open', event => {
      const { part } = event.detail;
      if (!known.has(part)) edit(part);
      known.add(part);
    });
  }

  if (q('ppSaved') && new URLSearchParams(window.location.search).has('saved')) {
    q('ppSaved').hidden = false;
    window.history.replaceState(null, '', window.location.pathname);
  }
})();
