/* The list of accounts: choices that apply themselves, and a new account. What opens beside the
   list is page-person.js. */
(() => {
  'use strict';
  const { send, say } = window.PeopleForms;
  const q = id => document.getElementById(id);
  const IS_AR = document.documentElement.lang === 'ar';

  const filters = q('ppFilters');
  for (const one of filters.elements) {
    if (one.matches('select')) one.addEventListener('change', () => filters.requestSubmit());
  }
  // On a phone the choices stand under their button.
  q('ppMore')?.addEventListener('click', event => {
    const button = event.currentTarget;
    button.setAttribute('aria-expanded', String(button.getAttribute('aria-expanded') !== 'true'));
  });

  const here = new URL(window.location.href);
  if (here.searchParams.has('saved')) {
    notify.success(IS_AR ? 'حُفظت الأدوار، وتسري من النقرة التالية لهذا الشخص.' : 'The roles are saved. They work from this person\'s next click.');
    here.searchParams.delete('saved');
    window.history.replaceState(window.history.state, '', here);
  }

  const dialog = q('ppNewDialog');
  const username = q('ppUsername');
  const password = q('ppFirstPassword');
  const error = q('ppNewError');
  const person = q('ppName');
  const names = window.NameQuestion.forInput(person, q('ppNameQuestion'));

  q('ppNew').addEventListener('click', () => {
    q('ppNewForm').reset();
    say(error, '');
    names.clear();
    window.UXControls.dialog.open(dialog, { initialFocus: () => person, returnFocus: () => q('ppNew') });
  });

  q('ppNewForm').addEventListener('submit', async event => {
    event.preventDefault();
    const button = q('ppCreate');
    if (button.disabled) return;
    button.disabled = true;
    say(error, '');
    const answer = await send(dialog.dataset.url, {
      name: person.value, person: names.answer(), username: username.value, first_password: password.value,
    });
    if (answer.ok) {
      window.location.assign(answer.url);
      return;
    }
    button.disabled = false;
    say(error, answer.error);
    if (answer.question) names.ask(answer.question);
  });
})();
