/* page-advisor-student-graduation.js: when one student graduates, for the staff.

   Every answer comes from the server, and the page is whole without this. It finds the courses of
   the plan for the form, moves between the three sources by the arrow keys, and draws the map. */
(function () {
  'use strict';
  const q = id => document.getElementById(id);
  const AR = document.documentElement.lang === 'ar';

  /* What a page opens with says what was wrong, or where to type again. */
  const first = document.querySelector('#adminGraduationStudentId[aria-invalid="true"], #adminGradScenarioErrors');
  if (first) requestAnimationFrame(() => first.focus({ preventScroll: true }));

  // ── the courses that must be in the first term ──

  function wireCourses(form) {
    const field = q('adminGradMustHave');
    const list = q('adminGradSelectionStatus');
    const most = Number(form.dataset.maxCourses);
    const plan = [...q('adminGradPlanCodes').options].map(option => ({
      code: option.value,
      codes: option.dataset.codes,
      name: option.dataset.name,
      more: option.dataset.more,
      why: option.dataset.why,
    }));
    const codesOf = text => [...new Set(String(text).split(/[,;\r\n]+/).map(one => one.trim().toUpperCase().replace(/\s+/g, '')).filter(Boolean))];
    let chosen = codesOf(field.value);
    let typed = '';

    function rowOf(code) {
      const course = plan.find(one => one.code === code);
      const row = document.createElement('li');
      row.dataset.courseCode = code;
      row.innerHTML = safeHtml`<div class="row-in"><bdi class="row-code" dir="ltr">${code}</bdi><span class="row-name"><bdi>${course ? course.name : ''}</bdi></span><button type="button" class="btn btn-icon btn-sm btn-ghost ag-drop" data-remove-course="${code}" aria-label="${form.dataset.remove} ${code}">${uiIcon('close', 16)}</button></div>`;
      return row;
    }
    function show() {
      list.replaceChildren(...chosen.map(rowOf));
      q('adminGradChosen').textContent = chosen.length;
    }
    function refuse(words) {
      field.setCustomValidity(words);
      field.reportValidity();
    }
    /* Adds them, unless they would be too many. */
    function add(codes) {
      const all = [...new Set([...chosen, ...codes])];
      if (all.length > most) {
        refuse(form.dataset.most);
        return false;
      }
      chosen = all;
      typed = '';
      show();
      return true;
    }

    /* Those that can be chosen come first; the others say why not. */
    function find(query) {
      const wanted = foldSearch(query.split(/[,;]/).pop());
      const left = plan.filter(one => !chosen.includes(one.code));
      if (!wanted) return left.filter(one => !one.why);
      const found = left.filter(one => foldSearch(`${one.codes} ${one.code} ${one.name}`).includes(wanted));
      return [...found.filter(one => !one.why), ...found.filter(one => one.why)];
    }

    field.removeAttribute('list');
    field.value = '';
    field.setAttribute('role', 'combobox');
    field.setAttribute('aria-controls', 'adminGradFound');
    field.setAttribute('aria-expanded', 'false');
    field.setAttribute('aria-autocomplete', 'list');
    field.addEventListener('input', () => {
      typed = field.value;
      field.setCustomValidity('');
    });
    wireSearchPicker(field, q('adminGradFound'), {
      find,
      render: one => safeHtml`<div class="im-ac-main${one.why ? ' ag-off' : ''}"><strong><bdi dir="ltr">${one.codes}</bdi></strong><bdi>${one.name}</bdi></div><div class="im-ac-sub">${one.why || one.more}</div>`,
      pick(one) {
        const before = field.value.split(/[,;]/).slice(0, -1).join(',');
        if (one.why) refuse(`${one.codes}: ${one.why}`);
        else add([...codesOf(before), one.code]);
      },
      current: () => typed,
      isCurrent: () => false,
      empty: form.dataset.none,
    });
    list.addEventListener('click', event => {
      const button = event.target.closest('button[data-remove-course]');
      if (!button) return;
      chosen = chosen.filter(code => code !== button.dataset.removeCourse);
      field.setCustomValidity('');
      show();
      field.focus();
    });
    form.addEventListener('submit', event => {
      if (!add(codesOf(typed))) event.preventDefault();
    });
    /* The address has one `must_have` for each. */
    form.addEventListener('formdata', event => {
      event.formData.delete('must_have');
      chosen.forEach(code => event.formData.append('must_have', code));
    });
    show();
  }
  if (q('adminGradScenarioForm')) wireCourses(q('adminGradScenarioForm'));

  // ── where the first term comes from ──

  const sources = [...document.querySelectorAll('#agBaselineTabs [role="tab"]')];
  sources.forEach((source, at) => source.addEventListener('keydown', event => {
    const ahead = AR ? 'ArrowLeft' : 'ArrowRight';
    const back = AR ? 'ArrowRight' : 'ArrowLeft';
    const to = {
      [ahead]: (at + 1) % sources.length,
      ArrowDown: (at + 1) % sources.length,
      [back]: (at - 1 + sources.length) % sources.length,
      ArrowUp: (at - 1 + sources.length) % sources.length,
      Home: 0,
      End: sources.length - 1,
    }[event.key];
    if (to === undefined) return;
    event.preventDefault();
    sources[to].focus();
    sources[to].click();
  }));

  // ── the map ──

  function wireMap(map) {
    const host = q('sgGraph');
    const modes = { term: q('sgPgTerm'), depth: q('sgPgChain') };
    const words = {
      termHeading: band => map.bands[band] || '',
      termHeadingTitle: band => map.bands[band] || '',
      pgPassed: AR ? 'مجتاز' : 'Passed',
      pgStudying: AR ? 'مسجّل' : 'Registered',
      pgOpen: AR ? 'في هذا التقدير' : 'In this forecast',
      pgLocked: AR ? 'لم يُعثر له على فصل' : 'No term found for it',
    };
    function draw(mode) {
      window.PrereqGraph.render(map.items, host, { ...map, mode, warnings: false, t: words });
      for (const [name, button] of Object.entries(modes)) button.setAttribute('aria-pressed', String(name === mode));
    }
    for (const [name, button] of Object.entries(modes)) button.addEventListener('click', () => draw(name));
    host.style.setProperty('--ag-bands', Object.keys(map.bands).length);
    // What is in each term stands above: the map begins with what needs what.
    draw('depth');
  }
  if (q('agMap') && q('sgGraph')) wireMap(JSON.parse(q('agMap').textContent));

  /* The menu marks the page this one was opened from. */
  const from = document.querySelector('main[data-graduation-workspace="admin"]') ? '/graduation-planning/' : '/advisor-portfolio/';
  document.querySelectorAll('.sidebar .nav-link').forEach(link => {
    if (link.getAttribute('href') === from) link.classList.add('active');
  });
})();
