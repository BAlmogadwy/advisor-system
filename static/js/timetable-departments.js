/* A timetable of several departments (owner, 2026-12-30): each opens sections for its own
   students, and its free seats are there for the others.

   Shared by the Timetable Workspace and its split view: the department on a class, the
   button beside "+ Course / section", its window with what each department has, and what
   the result of a full rebuild says about a week planned group by group.

   The server sends `department` with a class, and `departments` with the section budget,
   only for a timetable whose sections have one; without them nothing here shows. */
(function () {
  'use strict';
  const words = arabic => (english, translated) => (arabic ? translated : english);

  /* The short name of the department that opened a class's section, '' without one. */
  function short(placement) {
    return String(placement?.department?.short || '');
  }

  /* The class says it in words: "CS section" as a title, the short name on the card. */
  function opened(placement, arabic) {
    const name = short(placement);
    return name ? words(arabic)(`Opened by ${name}`, `فتحها قسم \u2068${name}\u2069`) : '';
  }

  /* The button beside "+ Course / section" is there when the timetable shown has
     departments. Gives the page its list back: empty for any other timetable. */
  function show(button, departments) {
    const list = departments || [];
    if (button) button.hidden = !list.length;
    return list;
  }

  function node(tag, className, said) {
    const made = document.createElement(tag);
    if (className) made.className = className;
    if (said !== undefined) made.textContent = said;
    return made;
  }

  /* A Latin name or a range inside Arabic words keeps its own direction. */
  const apart = value => `\u2068${value}\u2069`;
  const number = value => Number(value || 0).toLocaleString('en-US');
  /* A number with its English word, for one and for more. */
  const counted = (value, one, more) => `${number(value)} ${Number(value) === 1 ? one : more}`;

  /* What to look at, a short list under each heading. `course` says a course, with its name
     where two courses of the timetable share the code; `named` a department. */
  function checkLists(checks, course, named, arabic) {
    const t = words(arabic);
    const students = check => t(`${course(check)}: ${counted(check.students, 'student', 'students')}`, `${course(check)}: الطلاب ${number(check.students)}`);
    const kinds = [
      ['more_students_than_seats', t('More students than seats', 'عدد الطلاب أكثر من المقاعد'), students],
      ['limit_above_the_labs', t('The limit is above the chairs of the largest lab', 'الحد أعلى من مقاعد أكبر معمل'),
        check => t(`${course(check)} ${check.sections.join(', ')}: the largest lab has ${number(check.chairs)} chairs`,
          `${course(check)} ${apart(check.sections.join('، '))}: مقاعد أكبر معمل ${number(check.chairs)}`)],
      ['small_raise_saves_a_section', t('A small change of the limit saves a section', 'تغيير بسيط في الحد يوفّر شعبة'),
        check => t(`${course(check)} in ${named(check.department)}: ${number(check.raised)} instead of ${number(check.max_students)}`,
          `${course(check)} في ${named(check.department)}: ${number(check.raised)} بدلاً من ${number(check.max_students)}`)],
      ['section_for_few_students', t('The last section is open for a few students only', 'الشعبة الأخيرة مفتوحة لعدد قليل من الطلاب'), students],
    ];
    return kinds.map(([code, title, said]) => {
      const rows = checks.filter(check => check.code === code);
      if (!rows.length) return null;
      const items = node('ul');
      items.style.cssText = 'margin:4px 0 0;padding-inline-start:18px';
      items.append(...rows.map(check => node('li', '', said(check))));
      return section(title, items);
    }).filter(Boolean);
  }

  function section(title, ...parts) {
    const box = node('section');
    box.append(node('h3', 'ux-field-label', title), ...parts);
    return box;
  }

  /* `rows`: the cells of each row, the first one its header. A cell is what it says, or a
     list: the first line, then the smaller ones under it. */
  function table(caption, heads, rows) {
    const line = 'padding:5px 8px;text-align:start;vertical-align:top;border-bottom:1px solid var(--line)';
    const wrap = node('div');
    wrap.style.cssText = 'overflow-x:auto';
    wrap.tabIndex = 0;
    wrap.setAttribute('role', 'region');
    wrap.setAttribute('aria-label', caption);
    const made = node('table');
    made.style.cssText = 'width:100%;border-collapse:collapse;font-size:var(--text-sm);font-variant-numeric:tabular-nums';
    const add = (group, cells, scope) => {
      const row = node('tr');
      cells.forEach((said, i) => {
        const cell = node(scope || !i ? 'th' : 'td');
        cell.style.cssText = `${line};font-weight:${scope || !i ? 600 : 400};color:var(${scope ? '--t2' : '--t1'})${scope ? ';font-size:var(--text-xs)' : ''}${scope && !i ? ';width:30%' : ''}`;
        if (cell.tagName === 'TH') cell.scope = scope || 'row';
        // Words in a cell are read a line at a time: on a phone the table scrolls sideways.
        if (i && Array.isArray(said)) cell.style.minWidth = '9.5em';
        [].concat(said).filter(Boolean).forEach((text, at) => {
          const part = node('div', '', text);
          if (at) part.style.cssText = 'color:var(--t2);font-size:var(--text-xs);font-weight:400';
          cell.append(part);
        });
        row.append(cell);
      });
      group.append(row);
    };
    const top = node('thead');
    const body = node('tbody');
    add(top, heads, 'col');
    rows.forEach(cells => add(body, cells));
    made.append(node('caption', 'visually-hidden', caption), top, body);
    wrap.append(made);
    return wrap;
  }

  /* What one department has of one course: its sections and their limit, its students, and
     whether some of them need a seat elsewhere or it has seats for others. */
  function courseCell(row, arabic) {
    if (!row) return '—';
    const t = words(arabic);
    const limits = row.max_students || [];
    const limit = limits.length > 1 ? `${limits[0]}–${limits[limits.length - 1]}` : `${limits[0] ?? ''}`;
    const students = row.regular + row.irregular;
    return [
      row.sections ? apart(`${number(row.sections)} × ${limit}`) : t('No section', 'لا شعبة'),
      t(`${counted(students, 'student', 'students')}, ${number(row.irregular)} irregular`, `الطلاب: ${number(students)}، منهم غير منتظمين: ${number(row.irregular)}`),
      row.away ? t(`${counted(row.away, 'needs', 'need')} a seat elsewhere`, `يحتاجون مقعداً في قسم آخر: ${number(row.away)}`) : '',
      row.free ? t(counted(row.free, 'free seat', 'free seats'), `مقاعد خالية: ${number(row.free)}`) : '',
    ];
  }

  function fill(body, report, arabic) {
    const t = words(arabic);
    const list = report.departments;
    const shortOf = new Map(list.map(row => [row.code, row.short]));
    const codes = new Map();
    report.courses.forEach(row => codes.set(row.course_code, (codes.get(row.course_code) || 0) + 1));
    const course = row => (codes.get(row.course_code) > 1
      ? `${apart(row.course_code)} (${apart(row.course_name)})` : apart(row.course_code));
    const checks = checkLists(report.checks, course, code => apart(shortOf.get(code) || code), arabic);
    const eachDepartment = t('Each department', 'كل قسم');
    const eachCourse = t('Each course', 'كل مقرر');
    body.replaceChildren(section(eachDepartment, table(eachDepartment, [
      t('Department', 'القسم'), t('Students', 'الطلاب'), t('Sections', 'الشعب'), t('Seats', 'المقاعد'),
      t('Need a seat elsewhere', 'يحتاجون مقعداً في قسم آخر'), t('Free seats', 'المقاعد الخالية'),
    ], list.map(row => [
      [apart(row.short), arabic ? row.name_ar : row.name],
      number(row.students), number(row.sections), number(row.seats), number(row.away), number(row.free),
    ]))));
    if (checks.length) {
      const side = node('div');
      side.style.cssText = 'display:grid;grid-template-columns:repeat(auto-fit,minmax(min(300px,100%),1fr));gap:16px';
      side.append(...checks);
      body.append(side);
    }
    const reads = node('p', 'ux-field-hint', t('Sections × most students in each, then the department’s own students.',
      'عدد الشعب × الحد الأقصى للطلاب في كل شعبة، ثم طلاب القسم نفسه.'));
    reads.style.margin = '0';
    body.append(section(eachCourse, reads, table(eachCourse, [t('Course', 'المقرر'), ...list.map(row => apart(row.short))],
      report.courses.map(row => {
        const of = new Map(row.departments.map(its => [its.department, its]));
        return [[apart(row.course_code), row.course_name], ...list.map(one => courseCell(of.get(one.code), arabic))];
      }))));
  }

  /* The window. `request(url)` resolves to the server's answer, or null. */
  async function open({ scenarioId, request, arabic = false }) {
    const t = words(arabic);
    const dialog = node('dialog', 'ux-dialog ux-dialog-wide ux-dialog-scroll');
    dialog.dir = arabic ? 'rtl' : 'ltr';
    const title = node('h2', 'ux-dialog-title', t('Departments', 'الأقسام'));
    dialog.setAttribute('aria-label', title.textContent);
    const heading = node('div');
    heading.append(title, node('p', 'ux-dialog-sub',
      t('Each department opens sections for its own students. Free seats are for everybody.',
        'يفتح كل قسم شعباً لطلابه، والمقاعد الخالية متاحة للجميع.')));
    const head = node('div', 'ux-dialog-head');
    head.append(heading);
    const body = node('div', 'ux-dialog-body');
    const status = node('p', '', t('Loading…', 'جارٍ التحميل…'));
    status.setAttribute('role', 'status');
    body.append(status);
    const close = node('button', 'btn btn-sm btn-neutral', t('Close', 'إغلاق'));
    close.type = 'button';
    close.onclick = () => dialog.close();
    const foot = node('div', 'ux-dialog-foot');
    foot.append(close);
    dialog.append(head, body, foot);
    document.body.append(dialog);
    dialog.addEventListener('close', () => dialog.remove(), { once: true });
    dialog.showModal();
    const answer = await request(`/ops/tw/scenarios/${scenarioId}/departments/`);
    if (answer?.departments) fill(body, answer.departments, arabic);
    else status.textContent = t('This could not be read. Close and try again.', 'تعذرت القراءة. أغلق النافذة وحاول مجدداً.');
  }

  /* What a full rebuild says of the week planned group by group: whether it is the one kept,
     and who comes on all five days because nothing else is possible. A list of sentences,
     empty for any other run and for one whose result was not applied. */
  function weekSaid(result, arabic) {
    const week = result?.safety_blocked ? null : result?.group_week;
    if (!week) return [];
    const t = words(arabic);
    const names = (week.no_free_day || []).map(apart).join(t(', ', '، '));
    return [
      week.kept
        ? t(`This week was planned group by group. Groups of students: ${number(week.groups)}.`,
          `خُطط هذا الأسبوع مجموعة بعد مجموعة. مجموعات الطلاب: ${number(week.groups)}.`)
        : week.weeks > 0 && t('A week planned group by group was tried too, but another one was better.',
          'جُرّب أيضاً أسبوع مخطط مجموعة بعد مجموعة، لكن أسبوعاً آخر كان أفضل.'),
      names && t(`With their hours and sections these teachers can have no free day: ${names}.`,
        `لا يمكن أن يكون لهؤلاء المدرسين يوم فارغ مع أوقاتهم وشعبهم الحالية: ${names}.`),
    ].filter(Boolean);
  }

  globalThis.TimetableDepartments = { short, opened, show, open, weekSaid };
})();
