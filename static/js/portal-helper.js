/* portal-helper.js: how a page of this site speaks to the Chrome helper (core/chrome_helper/), and
   the words for what it answers. "Read students from the portal" (portal_helper.html) and Sections
   Import (sections_import.html) have it.

   The helper is asked with messages in this window; only its own script in the page answers them.
   The sign-in at the portal is always the person's own, in the portal's own tab. */
window.PortalHelper = (() => {
  'use strict';

  const HELPER = 'student-pages-helper';
  const AR = document.documentElement.lang === 'ar';

  /* How it stands in the portal's tab. What its page shows instead of the form, each page of this
     site says itself. */
  const STATE = AR ? {
    closed: 'لم تُفتح بعد.',
    elsewhere: 'سجّل الدخول في تبويب البوابة، وستلاحظ هذه الصفحة ذلك. إذا بقي التبويب فارغاً فأغلقه واضغط الزر مرة أخرى.',
    signed_out: 'سجّل الدخول في تبويب البوابة، وستلاحظ هذه الصفحة ذلك.',
    slow: 'البوابة بطيئة في الرد. ما زال الفحص جارياً…',
    portal_error: 'تعرض البوابة صفحة الخطأ الخاصة بها. انتظر دقيقة ثم اضغط الزر مرة أخرى.',
    ready: 'أنت مسجّل الدخول فيها.',
  } : {
    closed: 'Not open yet.',
    elsewhere: 'Sign in there, in its own tab. This page notices it. If that tab stays empty, close it and press the button again.',
    signed_out: 'Sign in there, in its own tab. This page notices it.',
    slow: 'The portal is slow to answer. Still looking…',
    portal_error: 'The portal shows its own error page. Wait a minute, then press the button again.',
    ready: 'You are signed in there.',
  };

  /* Why the helper brought nothing. */
  const TROUBLE = AR ? {
    closed: 'تبويب البوابة مغلق، أو يعرض موقعاً آخر. أغلقه إن كان ما زال مفتوحاً، ثم افتح البوابة من جديد.',
    signed_out: 'تطلب البوابة تسجيل الدخول من جديد. سجّل الدخول فيها، ثم ارجع إلى هذه الصفحة.',
    slow: 'لم ترد البوابة في الوقت المناسب. حاول مرة أخرى بعد دقيقة.',
    no_answer: 'ردّت البوابة بخطأ. حاول مرة أخرى بعد دقيقة.',
    no_connection: 'تعذّر الوصول إلى البوابة. هل هذا الجهاز متصل بالإنترنت؟',
    portal_error: 'عرضت البوابة صفحة الخطأ الخاصة بها. حاول مرة أخرى بعد دقيقة.',
    helper_gone: 'تغيّر المساعد أو أُزيل. أعد تحميل هذه الصفحة.',
  } : {
    closed: 'The portal’s tab is closed, or shows another site. Close it if it is still there, then open the portal again.',
    signed_out: 'The portal wants you to sign in again. Sign in there, then come back to this page.',
    slow: 'The portal did not answer in time. Try again in a minute.',
    no_answer: 'The portal answered with an error. Try again in a minute.',
    no_connection: 'The portal could not be reached. Is this computer online?',
    portal_error: 'The portal showed its own error page. Try again in a minute.',
    helper_gone: 'The helper was changed or removed. Reload this page.',
  };
  const UNKNOWN = AR
    ? 'عرضت البوابة صفحة لا يعرفها المساعد.'
    : 'The portal showed a page that the helper does not know.';

  const waiting = new Map();
  let asked = 0;
  /* Its version, once it has said that it is here. Where there is no helper, this never comes. */
  let greeted;
  const hello = new Promise(done => { greeted = done; });

  window.addEventListener('message', event => {
    if (event.source !== window || event.origin !== location.origin) return;
    const { from, hello: version, id, answer } = event.data || {};
    if (from !== HELPER) return;
    if (version) greeted(version);
    waiting.get(id)?.(answer);
    waiting.delete(id);
  });

  const ask = (what, more) =>
    new Promise(done => {
      asked += 1;
      waiting.set(asked, done);
      window.postMessage({ to: HELPER, id: asked, ask: what, ...more }, location.origin);
    });

  const isOld = (version, wanted) =>
    version.localeCompare(wanted, 'en', { numeric: true }) < 0;

  return { hello, ask, isOld, STATE, TROUBLE, UNKNOWN };
})();
