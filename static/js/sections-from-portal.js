/* sections-from-portal.js: the college's two lists of sections, for men and for women, fetched from
   the portal through the Chrome helper (sections_import.html). Only whoever may read from the portal
   has this part on the page.

   A list takes the place of a file that a person saved and chose. So page-sections-import.js shows
   what it would change, asks, and writes it, and the site checks it as it checks a file. Nothing is
   written here. */
(() => {
  'use strict';

  const q = id => document.getElementById(id);
  const AR = document.documentElement.lang === 'ar';
  const { hello, ask, isOld, STATE, TROUBLE, UNKNOWN } = window.PortalHelper;
  const { version: WANTED, terms } = q('siPortal').dataset;
  /* The newest first: the next term, then the running one. */
  const TERMS = terms.split(' ');
  const SIDES = ['M', 'F'];
  const LOOK_EVERY = 2000;
  /* Ten minutes to sign in. After that the portal is asked only when the person comes back here. */
  const LOOKS = 300;
  const HELLO_WITHIN = 1500;

  const termName = of => {
    const [year, term] = of.split('/');
    return AR ? `الفصل ${term}، ${year}` : `term ${term}, ${year}`;
  };

  const T = AR ? {
    side: { M: 'طلاب', F: 'طالبات' },
    fetch: 'جلب القائمتين', again: 'جلب من جديد',
    fetching: { M: 'جارٍ جلب قائمة الطلاب…', F: 'جارٍ جلب قائمة الطالبات…' },
    next: { M: 'عرض قائمة الطلاب', F: 'عرض قائمة الطالبات' },
    noHelper: 'لا يوجد في متصفح Chrome هذا مساعد لهذه الصفحة، أو إصداره قديم.',
    closed: 'تبويب البوابة مغلق. اضغط الزر مرة أخرى.',
    signed_out: 'تطلب البوابة تسجيل الدخول من جديد. اضغط الزر مرة أخرى.',
    other: 'لا تعرض البوابة صفحة شعب المقررات. اضغط الزر مرة أخرى.',
    noList: 'لم تعرض البوابة أي قائمة شعب. حاول لاحقًا، أو اختر صفحة محفوظة.',
    older: (newest, of) => `لم تعرض البوابة قوائم ${termName(newest)}، فهذه قوائم ${termName(of)}.`,
    oneSide: { M: 'لم تعرض البوابة قائمة للطلاب.', F: 'لم تعرض البوابة قائمة للطالبات.' },
  } : {
    side: { M: 'Men', F: 'Women' },
    fetch: 'Fetch both lists', again: 'Fetch again',
    fetching: { M: 'Fetching the men’s list…', F: 'Fetching the women’s list…' },
    next: { M: 'Show the men’s list', F: 'Show the women’s list' },
    noHelper: 'This Chrome has no helper for this page, or an old one.',
    closed: 'The portal’s tab is closed. Press the button again.',
    signed_out: 'The portal wants you to sign in again. Press the button again.',
    other: 'The portal does not show its page of sections. Press the button again.',
    noList: 'The portal gave no list of sections. Try again later, or choose a page that you saved.',
    older: (newest, of) => `The portal gave no lists of ${termName(newest)}, so these are of ${termName(of)}.`,
    oneSide: { M: 'The portal gave no list for men.', F: 'The portal gave no list for women.' },
  };
  const STANDS = { ...STATE, closed: T.closed, other: T.other };
  const WHY = { ...TROUBLE, closed: T.closed, signed_out: T.signed_out };

  const file = q('oracleFile');
  const button = q('siFetch');
  const choices = [...q('siLists').querySelectorAll('[data-side]')];

  /* What was fetched, by its side: the file it stands for, and whether it was written. */
  let lists = {};
  /* The side whose list is in the place of the file, and the one that is on its way there. */
  let shown = '';
  let coming = '';
  /* A new press, or a file chosen by hand, ends what an older press still waits for. */
  let turn = 0;

  const say = words => { q('siPortalSaid').textContent = words; };
  const toWrite = () => SIDES.find(side => lists[side] && !lists[side].written);

  /* Green is the next button to press: this one, while there is no file. */
  function draw(busy = false) {
    const first = !busy && !file.files.length;
    const some = Object.keys(lists).length > 0;
    button.disabled = busy;
    button.textContent = some ? T.again : T.fetch;
    button.classList.toggle('btn-primary', first);
    button.classList.toggle('btn-outline-secondary', !first);
    q('siLists').hidden = !some;
    for (const one of choices) {
      const list = lists[one.dataset.side];
      one.disabled = !list;
      one.setAttribute('aria-pressed', String(one.dataset.side === shown));
      one.querySelector('.si-written').hidden = !list?.written;
    }
  }

  /* One list in the place of the file, or nothing in it. */
  function show(side) {
    coming = side;
    window.SectionsImport.take(lists[side]?.file);
    coming = '';
  }

  /* ── the portal ── */

  let wake = () => {};
  /* Until this time is over, or the person comes back from the portal's tab: Chrome slows the clock
     of a page in the background. Without a time it is only the second. */
  const pause = time => new Promise(done => { wake = done; if (time) setTimeout(done, time); });
  document.addEventListener('visibilitychange', () => wake());

  /* Opens the portal, and waits until the person is signed in there. The page says how it stands. */
  async function signedIn(mine) {
    await ask('open', { kind: 'sections' });
    for (let look = 1; mine === turn; look += 1) {
      const { state, why } = await ask('state', { kind: 'sections' });
      if (mine !== turn) break;
      if (state === 'ready') return true;
      say(STANDS[state] || WHY[why] || UNKNOWN);
      await pause(look < LOOKS && LOOK_EVERY);
    }
    return false;
  }

  /* The list of one side, or why there is none; nothing where that was said already. */
  async function bring(of, side, mine) {
    const [year, term] = of.split('/');
    const asked = () => {
      draw(true);
      say(T.fetching[side]);
      return ask('sections', { year, term, side });
    };
    const got = await asked();
    if (mine !== turn || (got.why !== 'closed' && got.why !== 'signed_out')) return got;
    /* Who waits for the sign-in may press again. */
    draw();
    return (await signedIn(mine)) ? asked() : null;
  }

  /* Both lists of one term. Without an answer for one of them nothing is taken. */
  async function fetchTerm(of, mine) {
    const came = {};
    for (const side of SIDES) {
      const got = await bring(of, side, mine);
      if (mine !== turn || !got) return null;
      if (got.ok) {
        /* The mark keeps the numbers of an Arabic name from left to right. */
        const name = `${T.side[side]} \u200e${of.replace('/', '-')}.html`;
        came[side] = { file: new File([got.html], name, { type: 'text/html' }), written: false };
      } else if (got.why !== 'no_list') {
        say(WHY[got.why] || UNKNOWN);
        return null;
      }
    }
    return came;
  }

  async function start() {
    lists = {};
    q('siHelper').hidden = true;
    /* What an older press brought goes, with its preview, and what it still waits for. */
    show('');
    const mine = turn;
    draw(true);
    const late = new Promise(done => { setTimeout(done, HELLO_WITHIN, ''); });
    const version = await Promise.race([hello, late]);
    if (mine !== turn) return;
    if (!version || isOld(version, WANTED)) {
      say(T.noHelper);
      q('siHelper').hidden = false;
      draw();
      return;
    }
    for (const of of TERMS) {
      const came = await fetchTerm(of, mine);
      if (mine !== turn) return;
      if (!came) {
        draw();
        return;
      }
      const [first] = SIDES.filter(side => came[side]);
      if (!first) continue;
      const missing = SIDES.find(side => !came[side]);
      lists = came;
      say([of !== TERMS[0] && T.older(TERMS[0], of), missing && T.oneSide[missing]].filter(Boolean).join(' '));
      show(first);
      return;
    }
    say(T.noList);
    draw();
  }

  /* ── what is pressed ── */

  button.addEventListener('click', start);
  for (const one of choices) one.addEventListener('click', () => show(one.dataset.side));

  /* After page-sections-import.js, which has taken the old preview back. */
  file.addEventListener('change', () => {
    shown = coming;
    /* A file chosen by hand: nothing is waited for any more. */
    if (!shown) {
      turn += 1;
      say('');
    }
    q('siNext').textContent = '';
    draw();
  });

  /* The list in the place of the file was written. The other one is next: page-sections-import.js
     shows the button that has a name. */
  document.addEventListener('sections-written', () => {
    if (!shown) return;
    lists[shown].written = true;
    q('siNext').textContent = T.next[toWrite()] || '';
    draw();
  });
  q('siNext').addEventListener('click', () => show(toWrite()));

  draw();
})();
