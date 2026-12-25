/* The list of people: filters that apply themselves, and a new account. */
(() => {
  'use strict';
  const { send, say } = window.PeopleForms;
  const q = id => document.getElementById(id);

  q('ppFilters').addEventListener('change', event => {
    if (event.target.tagName === 'SELECT') q('ppFilters').requestSubmit();
  });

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
