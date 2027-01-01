'use strict';
/* A timetable of several departments (TIMETABLE_DEPARTMENT_SECTIONS), as both workspace
   pages show it, in English and Arabic: the department on a class, in Selection and on the
   sections still to place; the question "which department opens it?" when a section is
   added; the Departments window (static/js/timetable-departments.js); and what the result
   of a full rebuild says of a week planned group by group. Any other timetable shows
   nothing of it. The server's side: tests/test_department_sections.py. */
const assert = require('node:assert/strict');
const { test } = require('node:test');
const { JSDOM } = require('jsdom');
const classic = require('./timetable-classic-harness.cjs');
const split = require('./split-page-harness.cjs');
const { read } = require('./student-groups-harness.cjs');
const { BUDGET, NO_ANSWER, SCENARIO } = require('./split-page-server.cjs');

const plain = text => text.replace(/[\u2066-\u2069]/g, '').replace(/\s+/g, ' ').trim();
const LANGUAGES = [['en', 0], ['ar', 1]];
const PAGES = [['classic', classic, 'tw'], ['split', split, 'tws']];
const LIST = [
  { code: 'AIDS', short: 'AI/DS', name: 'Artificial Intelligence and Data Science', name_ar: 'الذكاء الاصطناعي وعلوم البيانات', programmes: ['AI', 'DS'] },
  { code: 'CS', short: 'CS', name: 'Computer Science', name_ar: 'علوم الحاسب', programmes: ['CS'] },
];
const has = (department, sections, extra = {}) => ({ department, sections, labels: [], max_students: [30], seats: 30 * sections, regular: 0, irregular: 0, away: 0, free: 0, ...extra });
const course = (course_code, course_name, ...departments) => ({ course_key: `${course_code}::${course_name}`, course_code, course_name, departments });
const about = ({ departments: _of, ...row }, code, extra) => ({ ...row, code, ...extra });
const [ONE, TWO, LAB] = [
  course('CS112', 'PROGRAMMING I', has('AIDS', 2, { regular: 50, irregular: 13, away: 3 }), has('CS', 1, { max_students: [20, 25], regular: 18, free: 7 })),
  course('CS112', 'PROGRAMMING II', has('CS', 0, { max_students: [], irregular: 2, away: 2 })),
  course('AI371', '<b>Vision</b>', has('AIDS', 1, { regular: 48 })),
];
const REPORT = {
  departments: LIST.map((row, i) => ({ ...row, students: 1200 + i, sections: 65, seats: 2505, away: 30, free: 584 })),
  courses: [ONE, TWO, LAB],
  checks: [
    about(ONE, 'small_raise_saves_a_section', { department: 'CS', max_students: 20, raised: 21, sections: 3, sections_after: 2 }),
    about(LAB, 'more_students_than_seats', { students: 18 }),
    about(LAB, 'limit_above_the_labs', { sections: ['S1', 'S3'], chairs: 25 }),
    about(TWO, 'section_for_few_students', { students: 2 }),
  ],
};

/* The shared script alone, with its window open. */
async function windowOf(t, { answer = { departments: REPORT }, arabic = false } = {}) {
  const dom = new JSDOM('<!doctype html><body></body>', { runScripts: 'outside-only' });
  t.after(() => dom.window.close());
  const w = dom.window;
  w.HTMLDialogElement.prototype.showModal = function () { this.open = true; };
  w.HTMLDialogElement.prototype.close = function () { this.open = false; this.dispatchEvent(new w.Event('close')); };
  w.eval(read('static/js/timetable-departments.js'));
  const asked = [];
  await w.TimetableDepartments.open({ scenarioId: 42, arabic, request: async url => { asked.push(url); return answer; } });
  const rows = i => [...w.document.querySelectorAll('table')[i].rows].map(row => [...row.cells].map(cell => [...cell.children].map(part => plain(part.textContent))));
  return { w, asked, rows, dialog: w.document.querySelector('dialog'), text: () => plain(w.document.body.textContent) };
}

test('the short name and the words of a class, and nothing for a class of no department', t => {
  const { w } = (() => {
    const dom = new JSDOM('<!doctype html><button hidden></button>', { runScripts: 'outside-only' });
    t.after(() => dom.window.close());
    dom.window.eval(read('static/js/timetable-departments.js'));
    return { w: dom.window };
  })();
  const { short, opened, show } = w.TimetableDepartments;
  const row = { department: { code: 'AIDS', short: 'AI/DS' } };
  assert.deepEqual([short(row), opened(row, false), plain(opened(row, true))], ['AI/DS', 'Opened by AI/DS', 'فتحها قسم AI/DS']);
  for (const none of [{}, { department: null }, null, undefined]) assert.deepEqual([short(none), opened(none, true)], ['', '']);
  const button = w.document.querySelector('button');
  assert.deepEqual([show(button, LIST), button.hidden], [LIST, false]);
  for (const nothing of [undefined, null, []]) assert.deepEqual([[...show(button, nothing)], button.hidden], [[], true]);
  assert.equal(show(null, LIST), LIST);
});

test('the window says what each department has, and what to look at', async t => {
  const { asked, rows, dialog, text, w } = await windowOf(t);
  assert.deepEqual(asked, ['/ops/tw/scenarios/42/departments/']);
  assert.equal(dialog.getAttribute('aria-label'), 'Departments');
  assert.deepEqual(rows(0), [
    [['Department'], ['Students'], ['Sections'], ['Seats'], ['Need a seat elsewhere'], ['Free seats']],
    [['AI/DS', LIST[0].name], ['1,200'], ['65'], ['2,505'], ['30'], ['584']],
    [['CS', LIST[1].name], ['1,201'], ['65'], ['2,505'], ['30'], ['584']],
  ]);
  assert.deepEqual(rows(1), [
    [['Course'], ['AI/DS'], ['CS']],
    [['CS112', 'PROGRAMMING I'], ['2 × 30', '63 students, 13 irregular', '3 need a seat elsewhere'], ['1 × 20–25', '18 students, 0 irregular', '7 free seats']],
    // CS alone asks for the second course: no section of its own, and AI/DS has nobody.
    [['CS112', 'PROGRAMMING II'], ['—'], ['No section', '2 students, 2 irregular', '2 need a seat elsewhere']],
    [['AI371', '<b>Vision</b>'], ['1 × 30', '48 students, 0 irregular'], ['—']],
  ]);
  const heads = [...w.document.querySelectorAll('table')].map(one => [...one.rows].map(row => [...row.cells].map(cell => cell.scope || '')));
  assert.deepEqual(heads[1].slice(0, 2), [['col', 'col', 'col'], ['row', '', '']]);
  // A name is written, never read as a page.
  assert.equal(w.document.querySelector('b'), null);
  // The two courses that share a code are told apart by their names.
  const lists = [...w.document.querySelectorAll('ul')].map(list => [plain(list.previousElementSibling.textContent), ...[...list.children].map(row => plain(row.textContent))]);
  assert.deepEqual(lists, [
    ['More students than seats', 'AI371: 18 students'],
    ['The limit is above the chairs of the largest lab', 'AI371 S1, S3: the largest lab has 25 chairs'],
    ['A small change of the limit saves a section', 'CS112 (PROGRAMMING I) in CS: 21 instead of 20'],
    ['The last section is open for a few students only', 'CS112 (PROGRAMMING II): 2 students'],
  ]);
  assert.match(text(), /Free seats are for everybody\./);
  dialog.querySelector('.ux-dialog-foot button').click();
  assert.equal(w.document.querySelector('dialog'), null);
});

test('the window says one student and one seat as one', async t => {
  const lone = course('IS226', 'NETWORKS', has('AIDS', 1, { irregular: 1, free: 1 }), has('CS', 0, { max_students: [], regular: 1, away: 1 }));
  const nobody = course('IS372', 'SECURITY', has('AIDS', 1, { free: 30 }));
  const report = { ...REPORT, courses: [lone, nobody], checks: [about(lone, 'section_for_few_students', { students: 1 })] };
  const { rows, w } = await windowOf(t, { answer: { departments: report } });
  assert.deepEqual(rows(1)[1].slice(1), [['1 × 30', '1 student, 1 irregular', '1 free seat'], ['No section', '1 student, 0 irregular', '1 needs a seat elsewhere']]);
  assert.deepEqual(rows(1)[2][1], ['1 × 30', '0 students, 0 irregular', '30 free seats']);
  assert.equal(plain(w.document.querySelector('ul').textContent), 'IS226: 1 student');
});

test('the window has no list when there is nothing to look at', async t => {
  const { w } = await windowOf(t, { answer: { departments: { ...REPORT, checks: [] } } });
  assert.equal(w.document.querySelectorAll('ul').length, 0);
  assert.deepEqual([...w.document.querySelector('.ux-dialog-body').children].map(part => part.querySelectorAll('table').length), [1, 1]);
});

/* The week planned group by group, as the result of a full rebuild says it. */
const WEEK = { groups: 1290, weeks: 4, kept: true, no_free_day: ['\u0623\u062d\u0645\u062f <b>X</b>', 'Dr. Two'] };
const WEEK_SAID = [
  ['This week was planned group by group. Groups of students: 1,290.', 'With their hours and sections these teachers can have no free day: \u0623\u062d\u0645\u062f <b>X</b>, Dr. Two.'],
  ['\u062e\u064f\u0637\u0637 \u0647\u0630\u0627 \u0627\u0644\u0623\u0633\u0628\u0648\u0639 \u0645\u062c\u0645\u0648\u0639\u0629 \u0628\u0639\u062f \u0645\u062c\u0645\u0648\u0639\u0629. \u0645\u062c\u0645\u0648\u0639\u0627\u062a \u0627\u0644\u0637\u0644\u0627\u0628: 1,290.', '\u0644\u0627 \u064a\u0645\u0643\u0646 \u0623\u0646 \u064a\u0643\u0648\u0646 \u0644\u0647\u0624\u0644\u0627\u0621 \u0627\u0644\u0645\u062f\u0631\u0633\u064a\u0646 \u064a\u0648\u0645 \u0641\u0627\u0631\u063a \u0645\u0639 \u0623\u0648\u0642\u0627\u062a\u0647\u0645 \u0648\u0634\u0639\u0628\u0647\u0645 \u0627\u0644\u062d\u0627\u0644\u064a\u0629: \u0623\u062d\u0645\u062f <b>X</b>\u060c Dr. Two.'],
];

test('a run says that its week was planned group by group, and who can have no free day', t => {
  const dom = new JSDOM('<!doctype html>', { runScripts: 'outside-only' });
  t.after(() => dom.window.close());
  dom.window.eval(read('static/js/timetable-departments.js'));
  const said = (result, arabic = false) => [...dom.window.TimetableDepartments.weekSaid(result, arabic)].map(plain);
  LANGUAGES.forEach(([, at]) => assert.deepEqual(said({ group_week: WEEK }, Boolean(at)), WEEK_SAID[at]));
  assert.deepEqual(said({ group_week: { ...WEEK, kept: false, no_free_day: [] } }), ['A week planned group by group was tried too, but another one was better.']);
  // Every planned week was left out: none of them was compared.
  assert.deepEqual(said({ group_week: { ...WEEK, kept: false, weeks: 0 } }), [WEEK_SAID[0][1]]);
  // Any other run, and one whose result was not applied.
  for (const none of [null, undefined, {}, { group_week: null }, { group_week: WEEK, safety_blocked: true }]) assert.deepEqual(said(none), []);
});

for (const [language, at] of LANGUAGES) {
  test(`a report that cannot be read is said in the window (${language})`, async t => {
    for (const answer of [null, { departments: null }]) {
      const { text, w } = await windowOf(t, { answer, arabic: Boolean(at) });
      assert.ok(text().includes(['This could not be read. Close and try again.', 'تعذرت القراءة. أغلق النافذة وحاول مجدداً.'][at]));
      assert.equal(w.document.querySelectorAll('table').length, 0);
    }
  });

  for (const [name, kind, prefix] of PAGES) {
    /* The page with a timetable of departments: CS112's class is of CS, the first two
       sections of CS163 still to place of AI/DS and CS. */
    const page = async (t, departments = LIST) => {
      const h = await kind.open(language);
      t.after(() => { h.w.close(); assert.deepEqual(h.errors, []); });
      if (departments) {
        h.placements[2].forEach(row => { row.department = row.id === 10 ? { code: 'CS', short: 'CS' } : null; });
        const budget = BUDGET.map(row => (row.course_code === 'CS163' ? { ...row, next_section_labels: ['S2', 'S3'], next_section_departments: [{ code: 'AIDS', short: 'AI/DS' }, { code: 'CS', short: 'CS' }] } : row));
        h.on(/\/budget\/$/, (_h, _found, body) => (Object.keys(body).length ? { ok: true, budget, departments, sent: body } : { ok: true, budget, departments }));
        h.on(/\/scenarios\/1\/departments\/$/, { ok: true, departments: REPORT });
        await (kind === split ? h.w.loadAndRenderPane(0) : h.w.selectBoard(2));
        await (kind === split ? h.w.loadSidebarBudget() : h.w.loadBudget());
        await h.rest();
      }
      h.passed.clear();
      return h;
    };
    const selection = async (h, id) => {
      if (kind === classic) await h.pick(id);
      else {
        h.S.selectedPlacementId = id;
        h.w.openSelectionInspector();
        await h.rest();
      }
      const fields = [...h.d.querySelectorAll('.tws-sel-field, .tw-sel-field')].map(row => [...row.children].map(part => plain(part.textContent)));
      return Object.fromEntries(fields)[['Department', 'القسم'][at]];
    };

    test(`${name} says which department opened a class (${language})`, async t => {
      const h = await page(t);
      const said = [['Opened by CS'], ['فتحها قسم CS']][at][0];
      if (kind === classic) {
        const chip = h.card(10).querySelector('.tw-card-department');
        assert.deepEqual([chip.textContent, plain(chip.title)], ['CS', said]);
        assert.equal(h.card(13).querySelector('.tw-card-department'), null);
      } else {
        assert.ok(plain(h.card(10).title).includes(said), h.card(10).title);
        assert.ok(!plain(h.card(13).title).includes(said.replace('CS', '').trim()));
      }
      assert.equal(await selection(h, 10), 'CS');
      assert.equal(await selection(h, 13), undefined);
      if (at) assert.deepEqual(split.english(h), []);
    });

    test(`${name} says whose the sections still to place are (${language})`, async t => {
      const h = await page(t);
      const rows = code => [...h.d.querySelectorAll(kind === classic ? `#twSectionList [data-course="${code}"]` : `.tws-sec-item[data-code="${code}"]`)]
        .map(row => plain(row.querySelector('.meta span').textContent).split(' ')[0]);
      // One line for each section on the classic page, one for the course (its next section) on split.
      assert.deepEqual(rows('CS163'), kind === classic ? ['AI/DS', 'CS'] : ['AI/DS']);
      assert.deepEqual(rows('GS104'), ['GS'], 'a course without them says its own department, as before');
    });

    test(`${name}: the filter finds the classes a department opened (${language})`, async t => {
      const h = await page(t), words = h.w[kind === classic ? 'placementText' : 'splitPlacementSearchText'];
      const [own, other] = [10, 13].map(id => ({ ...h.placements[2].find(row => row.id === id) }));
      own.department = LIST[0];
      assert.ok(words(own).includes('AI/DS'), words(own));
      assert.ok(!words(other).includes('AI/DS'));
      for (const row of [own, other]) assert.doesNotMatch(words(row), /OBJECT/);
    });

    test(`${name} opens the Departments window (${language})`, async t => {
      const h = await page(t), button = h.$(`#${prefix}Departments`);
      assert.deepEqual([button.hidden, plain(button.textContent)], [false, ['Departments', 'الأقسام'][at]]);
      await h.click(button);
      const dialog = h.d.querySelector('dialog[open]');
      assert.equal(dialog.getAttribute('aria-label'), ['Departments', 'الأقسام'][at]);
      assert.equal(dialog.dir, ['ltr', 'rtl'][at]);
      assert.equal(dialog.querySelectorAll('table').length, 2);
      assert.equal(dialog.querySelectorAll('ul').length, 4);
      if (at) {
        const text = plain(dialog.textContent);
        for (const words of ['يفتح كل قسم شعباً لطلابه', 'يحتاجون مقعداً في قسم آخر: 3', 'مقاعد خالية: 7', 'لا شعبة', 'الطلاب: 63، منهم غير منتظمين: 13', '21 بدلاً من 20', 'عدد الطلاب أكثر من المقاعد']) assert.ok(text.includes(words), words);
        // The catalogue's English names of the courses are the only Latin sentences.
        h.known = new RegExp([h.known?.source, 'PROGRAMMING I{1,2}|<b>Vision</b>'].filter(Boolean).join('|'), 'g');
        assert.deepEqual(split.english(h), []);
      }
    });

    test(`${name} says in the result of a rebuild that the week was planned group by group (${language})`, async t => {
      const h = await page(t);
      const run = { total_students: 9, unresolved_students: 0, elapsed_seconds: 2, best_candidate_id: 'morning_7', baseline_score: [0, 0, 0, 0, 0, 0], final_score: [0, 0, 0, 0, 0, 0], all_scores: [] };
      const lines = async result => {
        if (kind === split) h.w.showOptimiseResults(result, 'full');
        else {
          h.on(/\/optimise-v2\/$/, { ok: true, optimisation: result });
          h.w.runOptimiseV2('full');
          await h.rest();
        }
        const shown = kind === split ? h.$('#twsModal') : h.said();
        assert.equal(shown.querySelector('p b'), null, 'a name is written, never read as a page');
        const rows = [...shown.querySelectorAll('p')].map(row => plain(row.textContent));
        if (kind === classic) await h.agree();
        return rows;
      };
      const other = await lines(run);
      assert.deepEqual((await lines({ ...run, group_week: WEEK })).filter(row => !other.includes(row)), WEEK_SAID[at]);
    });

    test(`${name} asks which department opens a new section, and sends it (${language})`, async t => {
      const h = await page(t);
      await h.click(`#${prefix}AddCourse`);
      const form = h.d.querySelector('dialog[open] form');
      const [, department] = form.querySelectorAll('select');
      assert.equal(plain(form.querySelector(`label[for="${department.id}"]`)?.textContent || department.closest('label, div').textContent).includes(['Department that opens the section', 'القسم الذي يفتح الشعبة'][at]), true);
      assert.deepEqual([...department.options].map(one => [one.value, plain(one.textContent)]), [
        ['', ['Choose a department', 'اختر القسم'][at]], ...LIST.map(row => [row.code, `${row.short} · ${at ? row.name_ar : row.name}`])]);
      const chosen = form.querySelector('select');
      chosen.value = BUDGET[1].course_key;
      chosen.onchange();
      assert.equal(form.checkValidity(), false, 'nothing is guessed');
      department.value = 'AIDS';
      assert.equal(form.checkValidity(), true);
      await form.onsubmit({ preventDefault() {} });
      await h.rest();
      const [, body] = h.sent.filter(([url]) => /\/budget\/$/.test(url)).pop();
      assert.deepEqual([body.course_key, body.department], [BUDGET[1].course_key, 'AIDS']);
    });

    test(`${name} shows nothing of it for any other timetable (${language})`, async t => {
      const h = await page(t, null);
      assert.equal(h.$(`#${prefix}Departments`).hidden, true);
      assert.equal(h.d.querySelector('.tw-card-department'), null);
      assert.equal(await selection(h, 10), undefined);
      await h.click(`#${prefix}AddCourse`);
      const form = h.d.querySelector('dialog[open] form');
      assert.ok(!plain(form.textContent).includes(['Department that opens', 'القسم الذي يفتح'][at]));
      const chosen = form.querySelector('select');
      chosen.value = BUDGET[1].course_key;
      chosen.onchange();
      await form.onsubmit({ preventDefault() {} });
      await h.rest();
      const [, body] = h.sent.filter(([url]) => /\/budget\/$/.test(url)).pop();
      assert.ok(!('department' in body));
    });
  }
}

/* One timetable of departments is open; then what follows happens. */
for (const [name, kind, prefix] of PAGES) {
  const read = h => (kind === split ? h.w.loadSidebarBudget() : h.w.loadBudget());
  const choose = async (h, id) => {
    const list = h.$(`#${prefix}Scenario`);
    if (id) list.append(new h.w.Option('Another', id));
    list.value = id;
    await h.w.onScenarioChange();
  };
  for (const [what, answer, then] of [
    ['a timetable without departments is read', { ok: true, budget: BUDGET }, read],
    ['another timetable opens and its sections cannot be read', NO_ANSWER, h => choose(h, '9')],
    // (On the classic page that is the way to the list of them, another page.)
    ...(name === 'classic' ? [] : [['no timetable is open any more', NO_ANSWER, h => choose(h, '')]]),
  ]) {
    test(`${name}: the button goes when ${what}`, async t => {
      const h = await kind.open('en');
      t.after(() => h.w.close());
      h.on(/\/budget\/$/, { ok: true, budget: BUDGET, departments: LIST });
      await read(h);
      await h.rest();
      const button = h.$(`#${prefix}Departments`);
      assert.equal(button.hidden, false);
      h.on(/\/budget\/$/, answer);
      h.on(/\/scenarios\/9\/$/, { scenario: { ...SCENARIO, id: 9 }, active_job: null });
      h.on(/\/boards\/\?scenario_id=9/, { boards: [] });
      await then(h);
      await h.rest();
      assert.equal(button.hidden, true);
    });
  }
}

test('both pages load the script before their own', () => {
  for (const [file, own] of [['timetable_workspace', 'page-timetable-workspace.js'], ['timetable_workspace_split', 'page-timetable-workspace-split.js']]) {
    const page = read(`core/templates/core/${file}.html`), at = page.indexOf("js/timetable-departments.js'");
    assert.ok(at > 0 && at < page.indexOf(`js/${own}'`), file);
  }
});
