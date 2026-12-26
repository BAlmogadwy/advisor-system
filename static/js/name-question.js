/* "Is this the same person?": the one way every screen asks about a name.

   A question comes from core.services.people_names:
   { key, name, why, people: [{ id, name, teaches, advises, signs_in, sides, programmes, same_allowed }] }
   Its answer is the number of one of those people, or 'another'. Somebody with same_allowed false
   is named only: they already have what is being made. */
(() => {
  'use strict';
  const IS_AR = document.documentElement.lang === 'ar';
  const AND = IS_AR ? ' و' : ' and ';
  const T = {
    why: {
      side: IS_AR ? 'الاسم موجود لشخص في الشطر الآخر.' : 'Somebody on the other side already has this name.',
      department: IS_AR ? 'الاسم موجود لشخص في قسم آخر.' : 'Somebody in another department already has this name.',
      several: IS_AR ? 'أكثر من شخص يحمل هذا الاسم.' : 'More than one person has this name.',
      taken: IS_AR ? 'الاسم موجود لشخص مسجّل.' : 'Somebody already has this name.',
      account: IS_AR ? 'الاسم موجود لشخص له حساب دخول.' : 'Somebody with an account already has this name.',
    },
    same: IS_AR ? 'الشخص نفسه' : 'The same person',
    another: IS_AR ? 'شخص آخر بالاسم نفسه' : 'Another person with the same name',
    later: IS_AR ? 'لاحقًا' : 'Decide later',
    choose: IS_AR ? 'اختر' : 'Choose',
    teaches: IS_AR ? 'يدرّس' : 'teaches',
    advises: IS_AR ? 'يرشد' : 'advises',
    signsIn: IS_AR ? 'له حساب دخول' : 'has an account',
    men: IS_AR ? 'الطلاب' : 'men',
    women: IS_AR ? 'الطالبات' : 'women',
    answerFor: name => (IS_AR ? `الجواب عن ${name}` : `Answer for ${name}`),
  };

  function element(tag, text, className) {
    const made = document.createElement(tag);
    if (text) made.textContent = text;
    if (className) made.className = className;
    return made;
  }

  /* "advises men · AI, AI2" */
  function words(person) {
    const doing = [person.teaches && T.teaches, person.advises && T.advises].filter(Boolean).join(AND);
    const sides = person.sides.map(side => (side === 'M' ? T.men : T.women)).join(AND);
    return [[doing, sides].filter(Boolean).join(' '), person.programmes.join(', '), person.signs_in && T.signsIn]
      .filter(Boolean).join(' · ');
  }

  function described(person) {
    const about = words(person);
    return about ? `${person.name} (${about})` : person.name;
  }

  function row(question, first) {
    const made = element('div', '', 'nq-row');
    const about = element('div');
    const name = element('strong');
    name.append(element('bdi', question.name));
    about.append(name, element('small', T.why[question.why] || T.why.taken));
    const choice = element('select', '', 'form-select form-select-sm nq-answer');
    choice.dataset.key = question.key;
    choice.setAttribute('aria-label', T.answerFor(question.name));
    choice.append(new Option(first, ''));
    question.people.forEach(person => {
      if (person.same_allowed === false) about.append(element('small', described(person)));
      else choice.append(new Option(`${T.same}: ${described(person)}`, String(person.id)));
    });
    choice.append(new Option(T.another, 'another'));
    made.append(about, choice);
    return made;
  }

  /* Put the questions into `box`; none hides it. Nothing is chosen until somebody chooses. */
  function show(box, questions, { later = false } = {}) {
    box.replaceChildren(...questions.map(question => row(question, later ? T.later : T.choose)));
    box.hidden = questions.length === 0;
  }

  /* The chosen answers in `box`, by the name's key. */
  function answers(box) {
    const chosen = Array.from(box.querySelectorAll('.nq-answer')).filter(field => field.value);
    return Object.fromEntries(chosen.map(field => [field.dataset.key, field.value]));
  }

  /* For a form with one name: ask, forget the question when the name changes, and read the answer. */
  function forInput(input, box) {
    input.addEventListener('input', () => show(box, []));
    return {
      ask(question) {
        show(box, [question]);
        box.querySelector('.nq-answer').focus();
      },
      answer: () => Object.values(answers(box))[0] || '',
      clear: () => show(box, []),
    };
  }

  window.NameQuestion = { show, answers, forInput };
})();
