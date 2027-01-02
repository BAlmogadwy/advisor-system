/* The part of the helper that runs in the portal's own pages, in the browser of the person who is
   signed in there. It does nothing on its own: it answers background.js.

   It asks the portal for three pages and no others: the study plan and the timetable of one
   student, and the college's list of sections of one term, for men or for women.
   A student's page is asked in one of two ways:
   - quick: the empty form is fetched, and sent with the student's number, without leaving the page;
   - ordinary: the tab opens the form, the number is filled in and the button pressed, as a person
     does it and as `scrape_students` does. It is for a form that the quick way cannot send.
   The list of sections is asked the quick way only: a person can save that page too, and give the
   file to the site.

   What goes back is the page without its menus, links, scripts and fields (`clean`), so nothing in
   it can sign anybody in, and it does not name the person who is signed in. */
(() => {
  'use strict';

  const HOME = 'https://eas.taibahu.edu.sa/TaibahReg/';
  const FORMS = {
    plan: 'studentStudyPlanEnquiryEng.do',
    timetable: 'studentSchedualEnquiry.do',
    sections: 'facultySectionsAvilableSeats.do',
  };
  /* Where a form may be sent: the portal's pages that only show a student, and the one that only
     shows sections. The menu beside them has pages that change marks and registrations; none of
     those has such a name. */
  const ENQUIRY = /^\/TaibahReg\/(student\w*Enquiry\w*|facultySectionsAvilableSeats)\.do$/;
  /* How long each try may take, and the pause before it. An answer that hangs is mostly lost: the
     next try comes at once. So the first is short, and the last has time for a busy portal. */
  const TRIES = [
    { after: 0, within: 12000 },
    { after: 1000, within: 20000 },
    { after: 3000, within: 30000 },
  ];
  const LOOK_AGAIN_AFTER = 10000;

  /* One per page the tab has shown, so that background.js can tell a new page from the old one. */
  const me = crypto.randomUUID();

  class Trouble extends Error {
    constructor(why) {
      super(why);
      this.why = why;
    }
  }

  const addressOf = kind => `${HOME}${FORMS[kind]}?ex=preEx`;
  const pause = time => new Promise(done => setTimeout(done, time));
  /* As the site compares Arabic: no tatweel, one kind of final yaa, single spaces. */
  const plain = text =>
    String(text || '')
      .replace(/\u0640/g, '')
      .replace(/\u0649/g, '\u064a')
      .replace(/\s+/g, ' ')
      .trim();

  /* ── what a page is ── */

  const box = doc => doc.querySelector('input[name="StudentNumber"]');
  /* The field by which the form of each kind is known. */
  const field = (doc, kind) =>
    kind === 'sections' ? doc.querySelector('select[name="studyCode"]') : box(doc);

  /* What a person reads on it: a message that stands only in a script is not shown. */
  function words(doc) {
    const body = doc.body?.cloneNode(true);
    body?.querySelectorAll('script, style, noscript').forEach(node => node.remove());
    return plain(body?.textContent);
  }

  /* Whether the page answers what was asked: with the number of the student, or with the choices that
     the list of sections was asked with, each in a cell of its own. `said` is what it says. */
  const SHOWS = {
    plan: (doc, student, said) =>
      said.includes(student) &&
      [...doc.querySelectorAll('table.forumline[dir="ltr"]')].some(table =>
        /Regist(e)?ration No/.test(table.textContent),
      ),
    timetable: (doc, student, said) =>
      said.includes(student) &&
      [...doc.querySelectorAll('table.forumline')].some(table => {
        const heads = plain([...table.querySelectorAll('th')].map(th => th.textContent).join(' '));
        return ['المادة', 'شعبة', 'قاعة'].every(word => heads.includes(word));
      }),
    sections: (doc, chosen) => {
      const cells = new Set([...doc.querySelectorAll('th, td')].map(one => plain(one.textContent)));
      return ['الشعبة', 'المتاح', 'المسجل', ...chosen].every(words => cells.has(words));
    },
  };

  /* "form", "result", "no_student", "portal_error", "signed_out" or "other". The portal answers
     200 to all of them.

     With `asked` the page answers that (SHOWS), and is a result also where the form stands beside it
     for the next one. Without it, the empty form was asked for. A timetable with "the student number
     is wrong" is the portal's way to say that the student has none: the site decides that, beside
     the study plan of the same student. */
  function whatIs(doc, kind, asked) {
    const said = words(doc);
    if (asked) {
      if (SHOWS[kind](doc, asked, said)) return 'result';
      if (said.includes('رقم الطالب به خطأ')) return kind === 'timetable' ? 'result' : 'no_student';
    }
    if (field(doc, kind)) return 'form';
    if (said.length < 200 && said.includes('هناك خطأ في العملية')) return 'portal_error';
    /* Without a session every address of the portal shows its public first page. */
    const signsIn = doc.querySelector('a[href*="staffLogin.do?ex=authLogin"]');
    if (signsIn || plain(doc.title) === 'نظام الخدمات الالكترونية') return 'signed_out';
    return 'other';
  }

  /* ── what is given to the site ── */

  const LEFT_OUT =
    'script, style, link, meta, noscript, iframe, object, embed, aside, .toolbar, .sidebar, ' +
    'input, button, select, textarea';
  const KEPT = new Set(['dir', 'class', 'colspan', 'rowspan']);

  function clean(doc) {
    const copy = doc.cloneNode(true);
    copy.querySelectorAll(LEFT_OUT).forEach(node => node.remove());
    const comments = copy.createTreeWalker(copy, NodeFilter.SHOW_COMMENT);
    const found = [];
    while (comments.nextNode()) found.push(comments.currentNode);
    found.forEach(node => node.remove());
    copy.querySelectorAll('*').forEach(node => {
      for (const { name } of [...node.attributes]) if (!KEPT.has(name)) node.removeAttribute(name);
    });
    return copy.documentElement.outerHTML;
  }

  /* ── the quick way ── */

  /* The bytes as the browser would read them: the charset of the answer, then the page's own. */
  function textOf(bytes, type) {
    const said =
      /charset=["']?([\w-]+)/i.exec(type || '') ||
      /charset=["']?([\w-]+)/i.exec(new TextDecoder('latin1').decode(bytes.slice(0, 2048)));
    try {
      return new TextDecoder(said ? said[1] : 'windows-1256').decode(bytes);
    } catch {
      return new TextDecoder('windows-1256').decode(bytes);
    }
  }

  async function fetched(address, options, within, kind, asked) {
    /* Not AbortSignal.timeout(): in a tab that has been in the background for five minutes, that
       one waits for the next full minute. This one waits for the next second. */
    const late = new AbortController();
    const clock = setTimeout(() => late.abort(), within);
    let response;
    let bytes;
    try {
      response = await fetch(address, {
        ...options,
        credentials: 'same-origin',
        cache: 'no-store',
        signal: late.signal,
      });
      bytes = await response.arrayBuffer();
    } catch {
      throw new Trouble(late.signal.aborted ? 'slow' : 'no_connection');
    } finally {
      clearTimeout(clock);
    }
    if (!response.ok) throw new Trouble('no_answer');
    const text = textOf(bytes, response.headers.get('content-type'));
    const doc = new DOMParser().parseFromString(text, 'text/html');
    return { doc, address: response.url, what: whatIs(doc, kind, asked) };
  }

  /* Again while the portal is slow, gives no answer or shows its error page: the next is often
     good. Any other page will not change. */
  async function patiently(wanted, address, options, kind, asked) {
    let trouble;
    for (const { after, within } of TRIES) {
      if (after) await pause(after);
      try {
        const page = await fetched(address, options, within, kind, asked);
        if (page.what === wanted) return page;
        trouble = new Trouble(page.what === 'form' ? 'form_again' : page.what);
        if (page.what !== 'portal_error') break;
      } catch (error) {
        if (!(error instanceof Trouble)) throw error;
        trouble = error;
      }
    }
    /* Newer than what `state` last saw. */
    if (trouble.why === 'signed_out') known = undefined;
    throw trouble;
  }

  /* Where a form is sent to, looked at. */
  function addressee(form, base) {
    const to = new URL(form.getAttribute('action') || base, base);
    const path = to.pathname.replace(/;.*$/, '');
    if (to.origin !== new URL(HOME).origin || !ENQUIRY.test(path)) throw new Trouble('other_form');
    return { to, path };
  }

  /* The form to send a number with. */
  function enquiry(doc, base) {
    const form = box(doc)?.form;
    const send = form?.elements.namedItem('send');
    if (!form || !send?.tagName) throw new Trouble('no_form');
    return { form, send, ...addressee(form, base) };
  }

  /* How the form is built, for the report: names only, no value and no key. */
  function shape({ form, send, to, path }) {
    return {
      method: (form.getAttribute('method') || 'get').toLowerCase(),
      to: path.split('/').pop(),
      asks: [...to.searchParams.keys()],
      fields: [...form.elements].map(field => `${field.name || '-'}:${field.type}`).slice(0, 20),
      script: form.hasAttribute('onsubmit') || send.hasAttribute('onclick'),
    };
  }

  function filled(form, student) {
    const data = new URLSearchParams();
    for (const { name, type, value, disabled, checked } of form.elements) {
      if (!name || disabled) continue;
      if (name === 'StudentNumber') data.append(name, student);
      else if (/^(submit|button|image|reset)$/.test(type)) {
        if (name === 'send' && type === 'submit') data.append(name, value);
      } else if (!/^(checkbox|radio)$/.test(type) || checked) data.append(name, value);
    }
    return data;
  }

  async function quick({ kind, student }) {
    const began = performance.now();
    const page = await patiently('form', addressOf(kind), {}, kind);
    const found = enquiry(page.doc, page.address);
    const form = shape(found);
    try {
      const data = filled(found.form, student);
      const post = form.method === 'post';
      /* A form that is sent in the address replaces what stood behind the "?". */
      if (!post) found.to.search = data.toString();
      const options = post ? { method: 'POST', body: data } : {};
      const result = await patiently('result', found.to.href, options, kind, student);
      return { html: clean(result.doc), form, ms: Math.round(performance.now() - began) };
    } catch (error) {
      error.form = form;
      throw error;
    }
  }

  /* ── the college's list of sections ── */

  /* What is chosen in that form, in its own words. The list says the same in its head. */
  const TERMS = { 1: 'الأول', 2: 'الثاني', 3: 'الصيفي' };
  const SIDES = { M: 'انتظام - طلاب', F: 'انتظام - طالبات' };
  const COLLEGE = 'علوم وهندسة الحاسب الآلي';
  /* The portal fills its lists of colleges and departments, and gives them these names, only after
     the choice above each. So the number of our college stands here. No department means all. */
  const WHOLE_COLLEGE = { facultyCode: '33', branchCode: '0' };

  async function sections({ year, term, side }) {
    const began = performance.now();
    const page = await patiently('form', addressOf('sections'), {}, 'sections');
    const { form } = field(page.doc, 'sections');
    const { to } = addressee(form, page.address);
    const data = new URLSearchParams(WHOLE_COLLEGE);
    for (const { name, type, value } of form.elements) if (type === 'hidden') data.append(name, value);
    const chosen = [COLLEGE];
    for (const [name, begins] of Object.entries({
      yearCode: year,
      campusCode: TERMS[term],
      studyCode: SIDES[side],
    })) {
      const all = [...(form.elements.namedItem(name)?.options || [])];
      const one = all.find(({ text }) => plain(text).startsWith(begins));
      if (!one) throw new Trouble('no_list');
      data.append(name, one.value);
      /* The kind of a term stands behind it in brackets, and not in the list. */
      chosen.push(plain(one.text.split('(')[0]));
    }
    try {
      const options = { method: 'POST', body: data };
      const list = await patiently('result', to.href, options, 'sections', chosen);
      return { html: clean(list.doc), ms: Math.round(performance.now() - began) };
    } catch (error) {
      /* For a term that has no sections the portal shows its error page. */
      if (error.why === 'portal_error') error.why = 'no_list';
      throw error;
    }
  }

  /* ── the ordinary way, one step at a time: each leaves the page ── */

  function where({ kind, student }) {
    return { me, what: whatIs(document, kind, student) };
  }

  function go({ kind }) {
    setTimeout(() => location.assign(addressOf(kind)), 0);
    return { me };
  }

  function send({ student }) {
    const found = enquiry(document, location.href);
    /* The answer belongs in this tab: in another one nobody would look for it. */
    found.form.removeAttribute('target');
    box(document).value = student;
    setTimeout(() => found.send.click(), 0);
    return { me, form: shape(found) };
  }

  function take(asked) {
    const here = where(asked);
    return here.what === 'result' ? { ...here, html: clean(document) } : here;
  }

  /* ── whether the person is signed in ── */

  /* Asked by using it: does the portal show the empty form of this kind? Its sign-in page looks the
     same with a session and without. The answer is kept for some seconds, since the site asks
     often. */
  const here = () => whatIs(document, 'plan');
  let known;
  async function look(kind) {
    try {
      const { what } = await fetched(addressOf(kind), {}, TRIES[0].within, kind);
      if (what === 'form') return { state: 'ready' };
      /* The error page in the tab itself: this session gets no further, not even to sign in. */
      if (here() === 'portal_error') return { state: 'portal_error', stuck: true };
      return { state: what };
    } catch (error) {
      if (!(error instanceof Trouble)) throw error;
      return { state: 'slow' };
    }
  }
  async function state({ kind = 'plan' }) {
    if (known?.kind !== kind || performance.now() - known.at > LOOK_AGAIN_AFTER) {
      known = { kind, at: performance.now(), answer: look(kind) };
    }
    return { me, here: here(), ...(await known.answer) };
  }

  const DOES = { state, quick, sections, where, go, send, take };

  chrome.runtime.onMessage.addListener((message, sender, answer) => {
    if (!Object.hasOwn(DOES, message?.ask)) return false;
    Promise.resolve()
      .then(() => DOES[message.ask](message))
      .then(
        said => answer({ ok: true, ...said }),
        error =>
          answer({
            ok: false,
            why: error.why || 'helper',
            form: error.form,
            detail: error.why ? '' : String(error).slice(0, 200),
          }),
      );
    return true;
  });
})();
