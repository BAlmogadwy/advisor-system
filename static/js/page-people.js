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

  q('ppNew').addEventListener('click', () => {
    q('ppNewForm').reset();
    say(error, '');
    window.UXControls.dialog.open(dialog, { initialFocus: () => username, returnFocus: () => q('ppNew') });
  });

  q('ppNewForm').addEventListener('submit', async event => {
    event.preventDefault();
    const button = q('ppCreate');
    if (button.disabled) return;
    button.disabled = true;
    say(error, '');
    const answer = await send(dialog.dataset.url, { username: username.value, first_password: password.value });
    if (answer.ok) {
      window.location.assign(answer.url);
      return;
    }
    button.disabled = false;
    say(error, answer.error);
  });
})();
