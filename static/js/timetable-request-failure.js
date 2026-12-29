/* What the timetable pages say when a request failed.

   Shared by the Timetable Workspace and its split view. Each keeps its own
   request helper (`twFetch`, `api`) and asks here what an answer that is no
   use means, in the page's language:

   - The session ended: a 401, or a page where these addresses answer with
     JSON (the sign-in page a request was sent on to, or a 403 page). Nothing
     works until the user signs in again, so one notice says so and stays,
     with a link that comes back to this page. It is said for a background
     read too, and once.
   - Anything else is a failure, said by the page that made the request: the
     server's own words when it sent some, else `sentence(status)` (status 0:
     no answer came). A page with another error status (a 404, a 500, a
     proxy's 502) is such a failure, not the end of a session. */
(function () {
  'use strict';
  // The page's language, as the pages read it, at call time.
  const isArabic = () => (typeof LANGUAGE_CODE === 'string' ? LANGUAGE_CODE : document.documentElement.lang) === 'ar';
  const WORDS = {
    en: {
      ended: 'Your session has ended. Sign in again.',
      signIn: 'Sign in',
      noAnswer: 'The server could not be reached. Check your connection, then try again.',
      denied: 'You do not have permission to do this.',
      failed: status => `The server answered with error ${status}. Try again.`,
      server: text => text,
    },
    ar: {
      ended: 'انتهت جلستك. سجّل الدخول من جديد.',
      signIn: 'تسجيل الدخول',
      noAnswer: 'تعذّر الوصول إلى الخادم. تحقّق من الاتصال ثم حاول مرة أخرى.',
      denied: 'ليست لديك صلاحية لهذا الإجراء.',
      failed: status => `ردّ الخادم بالخطأ ${status}. حاول مرة أخرى.`,
      // The server's own words may be in English: they follow a sentence in Arabic.
      server: text => (/[\u0600-\u06FF]/.test(text) ? text : `تعذّر إتمام الطلب: ${String.fromCharCode(0x2066)}${text}${String.fromCharCode(0x2069)}`),
    },
  };
  const words = () => WORDS[isArabic() ? 'ar' : 'en'];

  function sentence(status) {
    if (!status) return words().noAnswer;
    return status === 403 ? words().denied : words().failed(status);
  }

  let notice = null;
  function buildNotice() {
    const box = document.createElement('div');
    box.id = 'twSessionEnded';
    box.className = 'ux-toast error';
    // In a window whose fields scroll it keeps its height, and they give way.
    box.style.flex = 'none';
    box.setAttribute('role', 'alert');
    const text = document.createElement('div');
    text.className = 'ux-toast-body';
    const title = document.createElement('div');
    title.className = 'ux-toast-title';
    title.textContent = words().ended;
    const link = document.createElement('a');
    link.className = 'btn btn-sm btn-primary';
    link.style.marginTop = '8px';
    link.href = `/login/?next=${encodeURIComponent(window.location.pathname + window.location.search)}`;
    link.textContent = words().signIn;
    text.append(title, link);
    box.append(text);
    return box;
  }
  /* The notice stands with the toasts. Under a modal dialog nothing else on the
     page can be reached, so it goes into the dialog until that closes. */
  function sayEnded() {
    const dialog = [...document.querySelectorAll('dialog[open]')].pop();
    const place = dialog || document.getElementById('toast-container') || document.body;
    if (!notice) {
      notice = buildNotice();
      // Whoever asked may toast the words it was given: not beside the notice.
      new MutationObserver(changes => changes.forEach(({ addedNodes }) => addedNodes.forEach(node => {
        if (node !== notice && node.querySelector?.('.ux-toast-title')?.textContent === words().ended) node.remove();
      }))).observe(document.getElementById('toast-container') || document.body, { childList: true });
    }
    if (notice.parentElement === place) return;
    place.prepend(notice);
    dialog?.addEventListener('close', () => { if (notice.parentElement === dialog) sayEnded(); }, { once: true });
  }

  /* What the failure of a request was: {ended, text}. `response` is fetch's
     answer, or null when a success could not be read or none came (`error` is
     what was thrown then: a page that is not JSON is a SyntaxError); `body` is
     the answer's JSON, null when it was none. An ended session is said here. */
  function read(response, body, error = null) {
    const ended = response
      ? response.status === 401 || (!body && Boolean(response.redirected || response.status === 403))
      : error?.name === 'SyntaxError';
    if (ended) sayEnded();
    return { ended, text: ended ? words().ended : sentence(response ? response.status : 0) };
  }

  /* A failure nobody else on the page speaks for. The reads of one page load
     fail together, so a read's sentence is not repeated while its toast is up;
     what the user did (a write) is always answered. */
  const TOAST_MS = 5000;
  let last = { text: '', at: 0 };
  function say(text, isWrite) {
    const shown = words().server(typeof text === 'string' && text ? text : sentence(500));
    const now = Date.now();
    if (!isWrite && shown === last.text && now - last.at < TOAST_MS) return;
    last = { text: shown, at: now };
    notify.error(shown);
  }

  window.TimetableRequestFailure = { sentence, read, say };
}());
