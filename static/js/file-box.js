/* file-box.js: the box of a file that is chosen, or dropped on it (`.file-box` in global.css).

   It says the name and the size of what its field was given, and has a button that takes the file
   away. A page listens to "change" of the field. Where a page itself fills or empties the field, it
   sends "change" too. */
(() => {
  'use strict';

  const AR = document.documentElement.lang === 'ar';
  const size = bytes =>
    (bytes >= 1024 * 1024
      ? `${(bytes / 1024 / 1024).toFixed(1)} ${AR ? 'ميجابايت' : 'MB'}`
      : `${Math.max(1, Math.round(bytes / 1024))} ${AR ? 'كيلوبايت' : 'KB'}`);

  for (const box of document.querySelectorAll('.file-box')) {
    const field = box.querySelector('input');
    const name = box.querySelector('.file-box-pick > bdi');
    const [hint, large] = box.querySelectorAll('.file-box-pick > small');
    const away = box.querySelector('button');
    /* What stands there in the language of the page while there is no file. */
    const empty = name.textContent;

    field.addEventListener('change', () => {
      const [file] = field.files;
      /* A name that is too long for its line goes on after a "_" rather than in a word. */
      const [first, ...more] = (file ? file.name : empty).split('_');
      name.replaceChildren(first, ...more.flatMap(part => ['_', document.createElement('wbr'), part]));
      large.textContent = file ? size(file.size) : '';
      hint.hidden = Boolean(file);
      large.hidden = away.hidden = !file;
      box.classList.toggle('has-file', Boolean(file));
    });
    away.addEventListener('click', () => {
      field.value = '';
      field.dispatchEvent(new Event('change'));
      field.focus();
    });
    box.addEventListener('dragover', event => {
      event.preventDefault();
      box.classList.add('dragover');
    });
    box.addEventListener('dragleave', () => box.classList.remove('dragover'));
    box.addEventListener('drop', event => {
      event.preventDefault();
      box.classList.remove('dragover');
      if (!event.dataTransfer.files.length) return;
      field.files = event.dataTransfer.files;
      field.dispatchEvent(new Event('change'));
    });
  }

  /* Dropped beside the box, or while the box takes none, a file would be opened by the browser, and
     this page would be gone. */
  for (const kind of ['dragover', 'drop']) {
    window.addEventListener(kind, event => {
      if (event.dataTransfer?.types.includes('Files')) event.preventDefault();
    });
  }
})();
