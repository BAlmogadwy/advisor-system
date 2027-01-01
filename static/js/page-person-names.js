/* One entry of the list of people: joining another one into it, and taking it apart. The
   server says what would happen (without `seen`); a yes names the answer it was given to. */
(() => {
  'use strict';
  const { send, say } = window.PeopleForms;
  const q = id => document.getElementById(id);
  const IS_AR = document.documentElement.lang === 'ar';
  const DATA = JSON.parse(q('pnData').textContent);
  const T = {
    alike: IS_AR ? 'أسماء قريبة جدًا من هذا الاسم:' : 'Nearly the same name:',
    nobody: IS_AR ? 'لا يوجد سجل آخر بهذا النص.' : 'No other entry matches.',
    more: IS_AR ? 'النتائج أكثر من ذلك. اكتب المزيد.' : 'There are more. Type a little more.',
    join: IS_AR ? 'الشخص نفسه…' : 'Same person…',
    joinFor: name => (IS_AR ? `الشخص نفسه: ${name}` : `Same person: ${name}`),
    same: {
      title: IS_AR ? 'دمج السجلين؟' : 'Join the two entries?',
      yes: IS_AR ? 'نعم، الشخص نفسه' : 'Yes, the same person',
    },
    apart: {
      title: IS_AR ? 'فصل هذا السجل؟' : 'Take this entry apart?',
      yes: IS_AR ? 'نعم، شخصان' : 'Yes, two people',
    },
  };

  /* ── What would happen, and the yes ── */
  const dialog = q('pnDialog');
  const yes = q('pnYes');
  const account = q('pnAccount');
  let asked; // what the dialog shows: { url, body, seen, account }

  function draw(answer) {
    asked.seen = answer.seen;
    asked.account = answer.account;
    q('pnLines').innerHTML = String(safeHtml`${answer.lines.map(text => safeHtml`<li>${text}</li>`)}`);
    q('pnWarnings').innerHTML = String(safeHtml`${answer.warnings.map(text => safeHtml`<li>${uiIcon('warning', 16)}<span>${text}</span></li>`)}`);
    q('pnWarnings').hidden = !answer.warnings.length;
    account.replaceChildren(...answer.accounts.map(one => new Option([one.username, ...one.is].join(' · '), one.id)));
    account.value = String(answer.account);
    q('pnAccountField').hidden = !answer.accounts.length;
    q('pnPasswordField').hidden = !answer.needs_password;
  }

  async function ask(button, url, body, words) {
    button.disabled = true;
    const answer = await send(url, body);
    button.disabled = false;
    if (!answer.ok) {
      notify.error(answer.error);
      return;
    }
    asked = { url, body };
    q('pnForm').reset();
    q('pnTitle').textContent = words.title;
    yes.textContent = words.yes;
    yes.disabled = false;
    say(q('pnError'), '');
    draw(answer);
    window.UXControls.dialog.open(dialog, { initialFocus: () => q('pnBack'), returnFocus: () => button });
  }

  account.addEventListener('change', async () => {
    const mine = asked;
    const body = { ...mine.body, account: Number(account.value) };
    yes.disabled = true;
    const answer = await send(mine.url, body);
    if (mine !== asked) return; // closed, and another question is open
    yes.disabled = false;
    say(q('pnError'), answer.ok ? '' : answer.error);
    if (answer.ok) {
      asked.body = body;
      draw(answer);
    } else {
      account.value = String(asked.account);
    }
  });

  q('pnForm').addEventListener('submit', async event => {
    event.preventDefault();
    if (yes.disabled) return;
    yes.disabled = true;
    say(q('pnError'), '');
    const mine = asked;
    const answer = await send(mine.url, { ...mine.body, seen: mine.seen, password: q('pnPassword').value });
    if (answer.ok) {
      window.location.assign(answer.url);
      return;
    }
    const again = answer.code === 'CHANGED_MEANWHILE' ? await send(mine.url, mine.body) : {};
    if (mine !== asked) return;
    yes.disabled = false;
    if (again.ok) draw(again);
    say(q('pnError'), answer.error);
  });

  /* ── The same person ── */
  const search = q('pnSearch');
  let latest = 0;
  let waiting = 0;

  function show(people, note) {
    q('pnFoundNote').textContent = note;
    q('pnFound').innerHTML = String(safeHtml`${people.map(one => safeHtml`<li>
      <p><b><bdi>${one.name}</bdi></b> <small>${one.is.join(' · ')}</small></p>
      <button type="button" class="btn btn-sm btn-outline-secondary" data-person="${one.id}" aria-label="${T.joinFor(one.name)}">${T.join}</button>
    </li>`)}`);
  }

  const showAlike = () => show(DATA.alike, DATA.alike.length ? T.alike : '');

  async function find() {
    const mine = ++latest;
    const text = search.value.trim();
    if (!text) {
      showAlike();
      return;
    }
    const answer = await send(DATA.urls.search, { text });
    if (mine !== latest) return; // typed on meanwhile
    if (!answer.ok) show([], answer.error);
    else show(answer.people, answer.more ? T.more : answer.people.length ? '' : T.nobody);
  }

  search.addEventListener('input', () => {
    clearTimeout(waiting);
    waiting = setTimeout(find, 250);
  });
  q('pnFound').addEventListener('click', event => {
    const button = event.target.closest('[data-person]');
    if (button) ask(button, DATA.urls.same, { other: Number(button.dataset.person) }, T.same);
  });
  showAlike();

  /* ── Two people in one entry ── */
  const form = q('pnApart');
  if (form) {
    const names = [...form.querySelectorAll('[data-key]')];
    const begin = () => names.forEach(one => { one.value = DATA.begins[q('pnPart').value][one.dataset.key]; });
    q('pnPart').addEventListener('change', begin);
    form.addEventListener('submit', event => {
      event.preventDefault();
      const chosen = Object.fromEntries(names.map(one => [one.dataset.key, one.value]));
      if (!q('pnApartGo').disabled) ask(q('pnApartGo'), DATA.urls.apart, { part: q('pnPart').value, names: chosen }, T.apart);
    });
    begin();
  }

  /* A reload does not tell the result again. */
  if (window.location.search) window.history.replaceState(null, '', window.location.pathname);
})();
