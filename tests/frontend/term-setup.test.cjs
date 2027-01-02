'use strict';
/* "Term setup" (static/js/page-term-setup.js) as somebody works with it. Run through
 * tests/test_term_setup_frontend.py on the page its view renders, in English and Arabic.
 *
 * The page's questions must be ones that the real server was asked, and get its real answers
 * (`told`), which a test may change a little. The scripts are the ones that the page names, as
 * they are. Time is played here, and so is leaving for another page. */
const assert = require('./page-assert.cjs');
const fs = require('node:fs');
const path = require('node:path');
const { test } = require('node:test');
const vm = require('node:vm');
const { JSDOM, VirtualConsole } = require('jsdom');

assert.ok(process.env.TERM_SETUP_DIR, 'Run through pytest tests/test_term_setup_frontend.py');
const TOLD = JSON.parse(fs.readFileSync(path.join(process.env.TERM_SETUP_DIR, 'told.json'), 'utf8'));
const AR = TOLD.language === 'ar';
const say = (en, ar) => (AR ? ar : en);
const copy = value => JSON.parse(JSON.stringify(value));
const plain = text => String(text).replace(/[\u2066-\u2069]/g, '').replace(/\s+/g, ' ').trim();
const settle = async () => { for (let i = 0; i < 12; i += 1) await new Promise(resolve => setImmediate(resolve)); };
const inSight = node => !node.closest('[hidden]');

const NEXT = say('Continue', 'متابعة'), SAVE_NEXT = say('Save and continue', 'حفظ ومتابعة'), SAVE = say('Save', 'حفظ');
const BACK = say('Back', 'رجوع'), UNDO = say('Undo', 'تراجع'), GENERATE = say('Generate timetable…', 'توليد الجدول…'), AGAIN = say('Try again', 'أعد المحاولة');
const COUNTING = say('Calculating…', 'جارٍ الحساب…'), NONE = say('No course chosen', 'لم يُختر مقرر'), COVERED = say('Every student has a course', 'لكل طالب مقرر');
const FIRST = [say('Save or undo your changes first.', 'احفظ تعديلاتك أو تراجع عنها أولاً.'), 'warning'];
const KEPT = why => [`${say('The limits were not saved.', 'لم تُحفظ الحدود.')} ${why}`, 'warning'];
const WITHOUT = n => say(`Students without a course: ${n}`, `طلاب بلا مقرر: ${n}`);
const NAMELESS = n => say(`Without a teacher: ${n}`, `شعب بلا مدرس: ${n}`), ALL_NAMED = say('Every section has one', 'لكل شعبة مدرس');
const UNSAVED = [say('Not saved yet: AI (M)', 'لم يُحفظ بعد: AI (M)'), 'unsaved'];
const ONE_LIMIT = [say('Not saved yet: 1 limit, for men only', 'حدود لم تُحفظ بعد، للطلاب فقط: 1'), 'unsaved'];
const SAVED_LIMITS = [say('Limits saved, for men only.', 'حُفظت الحدود، للطلاب فقط.'), ''];
const SAVED_LIST = say('Electives saved: AI (M)', 'حُفظت المقررات الاختيارية: AI (M)');
const NO_ANSWER = say('The server could not be reached. Check your connection, then try again.', 'تعذّر الوصول إلى الخادم. تحقّق من الاتصال ثم حاول مرة أخرى.');
const OF = (n, all) => say(`${n} of ${all}`, `${n} من ${all}`);
/* Who there is to teach: Dalal teaches no more, and Zaki has no Arabic name. */
const DR = AR ? { amal: 'د. أمل', badr: 'د. بدر', carim: 'د. كريم', dalal: 'د. دلال', zaki: 'Dr Zaki' } : { amal: 'Dr Amal', badr: 'Dr Badr', carim: 'Dr Carim', dalal: 'Dr Dalal', zaki: 'Dr Zaki' };
const WHO = Object.fromEntries([...TOLD.answers.everybody.answer.instructors, ...TOLD.answers['the men with teachers'].answer.teachers.people].map(one => [one.full_name.slice(3).toLowerCase(), one.id]));
const INACTIVE = say('Inactive', 'غير نشط'), COVERS = say('Every section has a teacher', 'لكل شعبة مدرس');
const NAMES = codes => [say(`Not saved yet: teachers of ${codes}, for men only`, `لم يُحفظ بعد: مدرسو ${codes}، للطلاب فقط`), 'unsaved'];
const SAVED_NAMES = [say('Teachers saved, for men only.', 'حُفظ المدرسون، للطلاب فقط.'), ''];
const OTHER_NAMES = [say('Somebody else has changed these teachers meanwhile: AI331. Your changes are on the new list now. Look at it, then save.', 'غيّر شخص آخر هؤلاء المدرسين أثناء تعديلك: AI331. تعديلاتك الآن على القائمة الجديدة. راجعها ثم احفظ.'), 'warning'];
const NOT_NAMED = why => [`${say('The teachers were not saved.', 'لم يُحفظ المدرسون.')} ${why}`, 'warning'];
const MEN = '?year=1448&term=1&section=M&department=AIDS&programs=AI,AI2';
const ARROW = say('→', '←');

async function open(t, address = '', { page = 'college' } = {}) {
  const errors = [], virtualConsole = new VirtualConsole();
  virtualConsole.on('jsdomError', error => errors.push(error.message));
  const dom = new JSDOM(TOLD.pages[page], { url: `http://staff.test/ops/term-setup/${address}`, runScripts: 'outside-only', pretendToBeVisual: true, virtualConsole });
  const w = dom.window, d = w.document;
  w.addEventListener('error', event => errors.push(String(event.error)));
  t.after(() => { w.close(); assert.deepEqual(errors, []); });
  d.cookie = 'csrftoken=the-token';
  w.matchMedia = () => ({ matches: false, addEventListener() {}, addListener() {} });

  const h = { w, d, asked: [], waiting: [], went: [] };
  let now = 0, last = 0;
  const timers = new Map();
  w.setTimeout = (run, wait = 0) => { last += 1; timers.set(last, { run, at: now + wait }); return last; };
  w.clearTimeout = id => { timers.delete(id); };
  h.pass = async ms => {
    const end = now + ms;
    for (;;) {
      const [next] = [...timers].filter(([, one]) => one.at <= end).sort(([, one], [, two]) => one.at - two.at);
      if (!next) break;
      timers.delete(next[0]);
      now = next[1].at;
      next[1].run();
      await settle();
    }
    now = end;
  };

  w.fetch = (url, init = {}) => new Promise((resolve, reject) => {
    const one = { url, body: init.body ? JSON.parse(init.body) : null };
    if (one.body) assert.deepEqual([init.method, new Headers([...init.headers]).get('X-CSRFToken')], ['POST', 'the-token']);
    one.reply = (status, body, headers = {}) => resolve({
      ok: status < 400, status, redirected: false, headers: { get: name => headers[name] ?? null },
      json: async () => { if (body === undefined) throw new SyntaxError('not JSON'); return copy(body); },
    });
    one.lost = () => reject(new TypeError('Failed to fetch'));
    h.asked.push(one);
    h.waiting.push(one);
  });
  /* The oldest question without an answer: `name` is what it must be, and its real answer. */
  h.next = name => {
    const one = h.waiting.shift(), real = TOLD.answers[name];
    assert.deepEqual([one?.url, one?.body], [real.url, real.body], name);
    return one;
  };
  h.told = async (name, edit = () => {}) => {
    const one = h.next(name), answer = copy(TOLD.answers[name].answer);
    edit(answer);
    one.reply(TOLD.answers[name].status, answer);
    await settle();
  };
  h.refused = async (name, status, body, headers) => { h.next(name).reply(status, body, headers); await settle(); };
  h.lost = async name => { h.next(name).lost(); await settle(); };

  const $ = id => d.getElementById(id);
  const on = node => d.activeElement === node;
  const event = (node, type) => node.dispatchEvent(new w.Event(type, { bubbles: true, cancelable: true }));
  const side = (value, box = 'tsSide') => $(box).querySelector(`input[value="${value}"]`);
  const tick = code => $('tsProgrammes').querySelector(`input[value="${code}"]`);
  const fields = code => [...$('tsLimits').querySelectorAll(`tr[data-code="${code}"] .ts-max > input`)];
  Object.assign(h, {
    $, on, event, side, tick, fields,
    text: id => plain($(id).textContent),
    /* Whether the numbers on the page are shown as old ones. */
    old: () => $('tsRoot').hasAttribute('data-stale'),
    // What is pressed has the keyboard too, as in a browser.
    press: async what => { const at = typeof what === 'string' ? $(what) : what; at.focus(); at.click(); await settle(); },
    choose: (id, value) => { $(id).value = value; event($(id), 'change'); },
    /* The browser's Back and Forward. jsdom goes there with a timer. */
    goes: async by => { w.history.go(by); await h.pass(0); },
    step: n => d.querySelector(`#tsSteps [data-step="${n}"]`),
    /* Which step is open, and what stands under each in the steps: [now|done, words, tone]. */
    panel: () => Number([...d.querySelectorAll('[data-panel]')].filter(inSight).map(one => one.dataset.panel).join()),
    steps: () => [...d.querySelectorAll('#tsSteps [data-step]')].map(one => [one.dataset.is, plain(one.querySelector('small').textContent), one.querySelector('small').dataset.tone]),
    title: n => $('tsRoot').querySelector(`[data-panel="${n}"] > h2`),
    address: () => w.location.search,
    /* The bar: what it says, and the buttons there are. */
    says: () => [plain($('tsSays').lastElementChild.textContent), $('tsSays').dataset.tone],
    bar: () => [...$('tsBar').querySelectorAll('button')].filter(inSight).map(one => plain(one.textContent)),
    /* What stands in place of the numbers, and whether they can be asked for again. */
    wait: () => [$('tsRoot').hasAttribute('data-wait'), plain($('tsWait').textContent), plain($('tsNext').textContent) === AGAIN],
    chosen: () => [$('tsTerm').value, side('M').checked ? 'M' : side('F').checked ? 'F' : '', [...$('tsProgrammes').querySelectorAll('input:checked')].map(one => one.value).join()],
    /* A limit as somebody types it. */
    type: (code, text, index = 0) => { const field = fields(code)[index]; field.focus(); field.value = text; event(field, 'input'); },
    key: (node, key) => node.dispatchEvent(new w.KeyboardEvent('keydown', { key, bubbles: true, cancelable: true })),
    /* The courses of step 3: [code, hours, students, what was, limit, sections, in each]. */
    rows: () => [...$('tsLimits').querySelectorAll('tr[data-key]')].map(tr => {
      const [code, , hours, students, max, sections, each] = [...tr.children].map(cell => plain(cell.textContent));
      const field = tr.querySelector('input');
      return [code, hours, students, plain(tr.querySelector('[data-part="was"]').textContent), field ? field.value || `(${field.placeholder})` : max, sections, each];
    }),
    row: (code, index = 0) => h.rows().filter(one => one[0] === code)[index],
    facts: (id = 'tsFacts') => Object.fromEntries([...$(id).children].map(one => [plain(one.querySelector('dt').textContent), plain(one.querySelector('dd').textContent)])),
  });
  /* The courses of step 4: [code, sections, its teachers and what each would get, what is missing]. */
  h.given = (box = 'tsGivenOurs') => [...$(box).querySelectorAll('[data-row]')].map(tr => {
    const [code, , sections, names, left] = tr.children, number = one => one.querySelector('small > [aria-hidden]') || one.querySelector('small');
    const named = () => [...names.querySelectorAll('.ts-chip')].map(one => plain(`${one.querySelector('bdi').textContent} ${number(one)?.textContent ?? ''}`));
    return [plain(code.textContent), plain(sections.textContent), names.querySelector('.ts-names') ? named() : plain(names.textContent), plain(left?.textContent ?? '')];
  });
  h.course = (code, index = 0) => [...d.querySelectorAll(`#tsPeople [data-row][data-code="${code}"]`)][index];
  h.opener = (code, index) => h.course(code, index).querySelector('[data-open]');
  h.dropper = (code, who) => h.course(code).querySelector(`[data-drop="${WHO[who]}"]`);
  h.adder = who => d.querySelector(`#tsPick [data-add="${WHO[who]}"]`);
  h.name = async (code, who) => {
    if (h.course(code).nextElementSibling?.className !== 'ts-pick') await h.press(h.opener(code));
    await h.press(h.adder(who));
  };
  /* Who can be chosen: [name, department, free hours]. */
  h.offered = () => [...d.querySelectorAll('#tsPick .el-options > li:not([hidden])')].map(one => ['.el-name', '.el-note', '.ts-free'].map(part => plain(one.querySelector(part).textContent)));
  h.find = () => d.querySelector('#tsPick input');
  h.seek = text => { h.find().focus(); h.find().value = text; event(h.find(), 'input'); };
  h.nobody = () => plain(d.querySelector('#tsPick .ux-choice-status').textContent);
  h.weeks = () => [...$('tsHours').querySelectorAll('li')].map(one => [plain(one.querySelector('bdi').textContent), plain(one.querySelector('span').textContent), one.querySelector('.el-bar')?.getAttribute('style')]);
  /* An elective of step 2: who needs it, its courses with who can take them, how it stands. */
  h.elective = (programme, slot) => d.querySelector(`[data-board="${programme}"] [data-elective="${slot}"]`);
  h.stands = (programme, slot) => {
    const part = name => h.elective(programme, slot).querySelector(`[data-part="${name}"]`);
    const can = one => plain(one.querySelector('.el-can > span')?.textContent ?? '');
    return [plain(part('need').textContent), [...part('courses').querySelectorAll('li')].map(one => [one.querySelector('.el-code').textContent, can(one)]), plain(part('state').textContent)];
  };
  h.add = async (programme, slot, code) => {
    const box = h.elective(programme, slot);
    if (!box.querySelector('.el-find > input')) await h.press(box.querySelector('[data-elective-open]'));
    await h.press(box.querySelector(`[data-elective-add="${code}"]`));
  };

  for (const tag of d.querySelectorAll('script[src]')) {
    const [, name] = /\/js\/([\w-]+)\.js/.exec(tag.src);
    let source = fs.readFileSync(path.join(__dirname, '../../static/js', `${name}.js`), 'utf8');
    if (name === 'page-term-setup') {
      w.leavesFor = url => h.went.push(url);
      assert.equal(source.split('window.location.assign(').length, 2);
      source = source.replace('window.location.assign(', 'window.leavesFor(');
    }
    vm.runInContext(source, dom.getInternalVMContext(), { filename: `${name}.js` });
  }
  await settle();
  return h;
}
/* The men of AI and AI2, at a step, with the numbers of `told`. */
async function men(t, step, told = 'the men', { page, edit } = {}) {
  const h = await open(t, `${MEN}&step=${step}`, { page });
  await h.told(told, edit);
  return h;
}

/* Their teachers, with everybody there is to choose from. */
async function people(t, told = 'the men with teachers', edit) {
  const h = await men(t, 4, told, { edit });
  await h.told('everybody');
  return h;
}

test('the page begins with the term that is being planned, and asks for no number until it knows whose', async t => {
  const h = await open(t);
  assert.deepEqual([...h.$('tsTerm').options].map(one => plain(one.textContent)), [say('1448 Term 1', '1448 الفصل 1'), say('1447 Term 2 (running)', '1447 الفصل 2 (الجاري)')]);
  assert.deepEqual([h.panel(), h.chosen(), inSight(h.$('tsProgrammes')), h.bar(), h.wait()], [1, ['1448/1', '', ''], false, [NEXT], [false, '', false]]);
  assert.deepEqual(h.steps(), [['now', '', ''], ['', '', ''], ['', '', ''], ['', '', '']]);

  // "Continue" can always be pressed: it says what is missing, and goes there.
  await h.press('tsNext');
  assert.deepEqual([h.says(), h.on(h.side('M'))], [[say('Choose Male (M) or Female (F).', 'اختر شطر الطلاب (M) أو الطالبات (F).'), 'warning'], true]);
  h.side('M').click();
  assert.deepEqual(h.says(), ['', '']);
  await h.press('tsNext');
  assert.deepEqual([h.says(), h.on(h.$('tsDepartment'))], [[say('Choose a department.', 'اختر القسم.'), 'warning'], true]);
  h.choose('tsDepartment', 'AIDS');
  const ticks = () => [...h.$('tsProgrammes').querySelectorAll('label')].map(one => [plain(one.textContent), one.querySelector('input').checked]);
  assert.deepEqual(ticks(), [
    [say('AI40 students', 'AIالطلاب: 40'), true], [say('AI220 students', 'AI2الطلاب: 20'), true], [say('DS0 students', 'DSالطلاب: 0'), true], [say('DS20 students', 'DS2الطلاب: 0'), true],
  ]);
  ['AI', 'AI2', 'DS', 'DS2'].forEach(code => h.tick(code).click());
  await h.press('tsNext');
  assert.deepEqual([h.says(), h.on(h.tick('AI')), h.panel()], [[say('Choose at least one programme.', 'اختر برنامجاً واحداً على الأقل.'), 'warning'], true, 1]);
  await h.pass(5000);
  assert.equal(h.asked.length, 0);

  // The numbers are on their way while the rest is still being looked at: once, for the last choice.
  h.tick('AI2').focus();
  h.tick('AI2').click();
  await h.pass(399);
  h.tick('AI').click();
  await h.pass(399);
  assert.deepEqual([h.asked.length, h.on(h.tick('AI2'))], [0, true]);
  await h.pass(1);
  await h.told('the men');
  assert.deepEqual([h.asked.length, h.address(), h.w.history.length, inSight(h.$('tsSideTop'))], [1, `${MEN}&step=1`, 1, false]);
  assert.deepEqual(h.steps(), [
    ['now', say('1448 Term 1, AI + AI2', '1448 الفصل 1، AI + AI2'), 'ok'],
    ['', say('No course chosen: 1', 'لم يُختر لها مقرر: 1'), 'warning'], ['done', say('8 sections', '8 شعب'), 'ok'], ['', NAMELESS(4), 'warning'],
  ]);

  await h.press('tsNext');
  assert.deepEqual([h.panel(), h.address(), h.w.history.length, h.on(h.title(2)), h.step(2).getAttribute('aria-current')], [2, `${MEN}&step=2`, 2, true, 'step']);
  assert.deepEqual([h.bar(), h.says(), h.asked.length], [[BACK, NEXT], ['', ''], 1]);
  for (const sign of h.d.querySelectorAll('#tsRoot .ux-info')) assert.ok(h.text(sign.getAttribute('aria-describedby')), sign.getAttribute('aria-label'));
});

test('another side or department has its own programmes, and all of them are ticked', async t => {
  const h = await men(t, 1);
  h.tick('AI2').click();
  h.choose('tsTerm', '1447/2');
  assert.deepEqual([h.chosen(), h.address()], [['1447/2', 'M', 'AI'], '?year=1447&term=2&section=M&department=AIDS&programs=AI&step=1']);
  h.side('F').click();
  assert.deepEqual([h.chosen(), plain(h.tick('AI').parentElement.textContent)], [['1447/2', 'F', 'AI'], say('AI30 students', 'AIالطلاب: 30')], 'the programmes stay for the other side');
  h.choose('tsDepartment', 'CS');
  assert.deepEqual(h.chosen(), ['1447/2', 'F', 'CS,CS2']);
  h.choose('tsDepartment', '');
  assert.deepEqual([h.chosen(), inSight(h.$('tsProgrammes')), h.steps()[0]], [['1447/2', 'F', ''], false, ['now', '', '']]);
  await h.pass(1000);
  assert.equal(h.asked.length, 1, 'nothing is asked for no department');
});

test('an address opens what it names, as far as that can be set up', async t => {
  const all = ['1448', '1', 'M', 'AI,AI2,DS,DS2'];
  for (const [address, step, told, asks] of [
    ['', 1, '?year=1448&term=1&step=1', null],
    ['?year=1447&term=2&section=F&department=AIDS&programs=AI2&step=3', 3, '?year=1447&term=2&section=F&department=AIDS&programs=AI2&step=3', ['1447', '2', 'F', 'AI2']],
    ['?year=1300&term=9&section=X&department=ZZ&programs=QQ&step=9', 1, '?year=1448&term=1&step=1', null],
    ['?section=M&department=AIDS&programs=ZZ,AI2&step=2', 2, '?year=1448&term=1&section=M&department=AIDS&programs=AI2&step=2', ['1448', '1', 'M', 'AI2']],
    ['?section=M&department=AIDS&programs=ZZ', 1, `${MEN},DS,DS2&step=1`, all],
    ['?department=AIDS&step=3', 1, '?year=1448&term=1&department=AIDS&programs=AI,AI2,DS,DS2&step=1', null],
    [`${MEN}&step=2.5`, 1, `${MEN}&step=1`, ['1448', '1', 'M', 'AI,AI2']],
  ]) {
    const h = await open(t, address);
    const { year, semester, section, program } = h.asked[0]?.body || {};
    assert.deepEqual([h.panel(), h.address(), h.asked.length ? [year, semester, section, program] : null], [step, told, asks], address);
  }
});

test('who has one department and one side is not asked for them', async t => {
  const h = await open(t, '', { page: 'department' });
  assert.deepEqual([h.$('tsDepartment'), h.chosen(), h.side('M').disabled, h.side('F').disabled], [null, ['1448/1', 'M', 'AI,AI2'], false, true]);
  assert.match(h.text('tsForm'), new RegExp(say('Department (?!Choose)', 'القسم (?!اختر)')));
  await h.told('the men');
  await h.press('tsNext');
  assert.deepEqual([h.panel(), h.side('F', 'tsSideTop').disabled, inSight(h.$('tsSideTop'))], [2, true, true]);
});

test('the electives: who needs each, who can take what, and what the choice comes to before it is saved', async t => {
  const h = await open(t, `${MEN}&step=2`);
  assert.deepEqual([h.panel(), h.wait(), h.text('tsPlans')], [2, [true, COUNTING, false], '']);
  await h.told('the men');
  assert.deepEqual([h.wait(), [...h.d.querySelectorAll('.ts-plan-head > h3')].map(one => plain(one.textContent))], [[false, '', false], [say('Programme AI', 'برنامج AI'), say('Programme AI2', 'برنامج AI2')]]);
  const need = n => say(`${n} students need it`, `الطلاب الذين يحتاجونه: ${n}`);
  assert.deepEqual(h.stands('AI', 'AI1'), [need(40), [['AI471', OF(40, 40)]], COVERED]);
  assert.deepEqual(h.stands('AI', 'AI3'), [need(40), [], NONE]);
  assert.deepEqual(h.stands('AI2', 'AI1'), [need(20), [['AI471', OF(20, 20)]], COVERED]);
  // What nobody needs is there, and out of the way.
  const aside = programme => h.d.querySelector(`[data-board="${programme}"] details`);
  assert.deepEqual(['AI', 'AI2'].map(one => [plain(aside(one).querySelector('summary').textContent), [...aside(one).querySelectorAll('[data-elective]')].map(each => each.dataset.elective)]), [
    [say('Not needed in this term: 1', 'غير مطلوبة في هذا الفصل: 1'), ['AI5']], [say('Not needed in this term: 2', 'غير مطلوبة في هذا الفصل: 2'), ['AI3', 'AI5']],
  ]);

  // The courses that most can take stand first.
  await h.press(h.elective('AI', 'AI3').querySelector('[data-elective-open]'));
  const offer = [...h.elective('AI', 'AI3').querySelectorAll('.el-options > li')].map(one => [one.querySelector('.el-code').textContent, plain(one.querySelector('.el-can > span').textContent)]);
  assert.deepEqual(offer, [['AI471', OF(40, 40)], ['AI474', OF(40, 40)], ['AI472', OF(20, 40)], ['AI473', OF(0, 40)]]);

  await h.add('AI', 'AI3', 'AI472');
  assert.deepEqual([h.says(), h.bar(), h.text('tsNews')], [UNSAVED, [BACK, UNDO, SAVE_NEXT], say('Added to AI3: AI472', 'أُضيف إلى AI3: AI472')]);
  // How many it leaves without a course is not known yet, and the numbers of before are not its.
  assert.deepEqual([h.stands('AI', 'AI3'), h.$('tsRoot').hasAttribute('data-stale')], [[need(40), [['AI472', OF(20, 40)]], ''], true]);
  assert.deepEqual(h.steps().slice(1), [['now', '…', ''], ['', '…', ''], ['', '…', '']]);
  assert.deepEqual(h.stands('AI2', 'AI3')[1], [['AI472', '']], 'a later version of the plan offers it too');
  await h.pass(400);
  await h.told('a course in AI3');
  assert.deepEqual([h.stands('AI', 'AI3')[2], h.$('tsRoot').hasAttribute('data-stale'), h.steps()[1][1]], [WITHOUT(20), false, WITHOUT(20)]);

  // The list stayed open, with the keyboard in it. Escape takes back what was typed there, then the list.
  const find = () => h.elective('AI', 'AI3').querySelector('.el-find > input');
  assert.ok(h.elective('AI', 'AI3').querySelector('.el-offer').contains(h.d.activeElement));
  find().focus();
  find().value = 'zz';
  h.key(find(), 'Escape');
  assert.deepEqual([find().value, h.on(find())], ['', true]);
  h.key(find(), 'Escape');
  assert.deepEqual([find(), h.on(h.elective('AI', 'AI3').querySelector('[data-elective-open]'))], [null, true]);
  await h.add('AI', 'AI3', 'AI474');
  await h.pass(400);
  await h.told('two courses in AI3');
  assert.deepEqual([h.stands('AI', 'AI3')[2], h.steps().slice(1)], [COVERED, [['now', say('All chosen', 'اختيرت كلها'), 'ok'], ['done', say('9 sections', '9 شعب'), 'ok'], ['', NAMELESS(6), 'warning']]]);

  await h.press('tsNext');
  assert.deepEqual([h.says()[0], h.$('tsNext').getAttribute('aria-disabled'), h.d.querySelector('[data-panel="2"]').inert], [say('Saving…', 'جارٍ الحفظ…'), 'true', true]);
  await h.press('tsNext');
  await h.press('tsBack');
  await h.press('tsUndo');
  assert.equal(h.asked.length, 4, 'nothing can be pressed while it is being saved');
  await h.told('the list is saved');
  assert.deepEqual([h.panel(), h.says(), h.address(), h.steps()[2][1]], [3, [say('Electives saved: AI (M)', 'حُفظت المقررات الاختيارية: AI (M)'), ''], `${MEN}&step=3`, say('9 sections', '9 شعب')]);
  await h.told('the men after the list');
  assert.deepEqual([h.says()[0], h.bar(), h.waiting.length], [say('Electives saved: AI (M)', 'حُفظت المقررات الاختيارية: AI (M)'), [BACK, NEXT], 0]);
});

test('numbers that were asked for before the last change are never shown', async t => {
  const h = await men(t, 2);
  await h.add('AI', 'AI3', 'AI472');
  await h.pass(400);
  await h.add('AI', 'AI3', 'AI474');
  await h.pass(400);
  assert.equal(h.waiting.length, 1, 'one question at a time');
  await h.told('a course in AI3');
  assert.deepEqual([h.stands('AI', 'AI3')[2], h.steps()[1][1]], ['', '…']);
  await h.told('two courses in AI3');
  assert.deepEqual([h.stands('AI', 'AI3')[2], h.waiting.length], [COVERED, 0]);

  // Nor when the change is so new that nothing was asked about it yet.
  const quick = await men(t, 2);
  await quick.add('AI', 'AI3', 'AI472');
  await quick.pass(400);
  await quick.add('AI', 'AI3', 'AI474');
  await quick.told('a course in AI3');
  assert.deepEqual([quick.stands('AI', 'AI3')[2], quick.stands('AI', 'AI1')[2], quick.steps()[1][1]], ['', COVERED, '…'], 'what is known of the others stays');
  await quick.told('two courses in AI3');
  await quick.pass(5000);
  assert.deepEqual([quick.stands('AI', 'AI3')[2], quick.asked.length], [COVERED, 3], 'and it is not asked twice');

  // Nor during a save: they can have been counted after it, and it is nobody else's.
  const saving = await men(t, 2);
  await saving.add('AI', 'AI3', 'AI472');
  await saving.add('AI', 'AI3', 'AI474');
  await saving.pass(400);
  await saving.press('tsNext');
  const saved = TOLD.answers['the men after the list'].answer.programmes;
  await saving.told('two courses in AI3', answer => { answer.programmes.forEach((one, index) => { one.lists = saved[index].lists; }); });
  assert.deepEqual([saving.says()[0], saving.bar(), saving.waiting.length], [say('Saving…', 'جارٍ الحفظ…'), [BACK, UNDO, SAVE_NEXT], 1]);
  await saving.told('the list is saved');
  assert.deepEqual([saving.panel(), saving.steps().map(one => one[1]).slice(1)], [3, ['…', '…', '…']], 'the numbers there are from before the change');
  await saving.told('the men after the list');
  assert.deepEqual([saving.steps()[2][1], saving.says()[1], saving.waiting.length], [say('9 sections', '9 شعب'), '', 0]);

  // And not the men's for the women, also when nothing was asked for the women yet.
  const first = await open(t, `${MEN}&step=1`);
  first.side('F').click();
  await first.told('the men');
  assert.deepEqual(first.steps().slice(1), [['', '', ''], ['', '', ''], ['', '', '']]);
  await first.told('the women');
  assert.equal(first.steps()[2][1], say('5 sections', '5 شعب'));
  const other = await open(t, `${MEN}&step=3`);
  other.side('F', 'tsSideTop').click();
  await other.told('the men');
  assert.deepEqual([other.wait(), other.rows(), other.steps()[2][1]], [[true, COUNTING, false], [], '']);
  await other.told('the women');
  assert.deepEqual([other.address(), other.steps()[2][1], other.row('AI331').slice(2, 3)], ['?year=1448&term=1&section=F&department=AIDS&programs=AI,AI2&step=3', say('5 sections', '5 شعب'), ['30']]);
  assert.match(other.text('tsMaxMeans'), new RegExp(say('^For women only\\.', '^للطالبات فقط\\.')));
  assert.equal(plain(other.$('tsLimits').querySelector('tr[data-code="MATH205"] .ts-apart').textContent), 'AI 45', 'only one of its programmes has set a limit');
});

test('new numbers come in while somebody works: what is written and where the keyboard is stay', async t => {
  const h = await men(t, 2);
  await h.add('AI', 'AI3', 'AI472');
  await h.add('AI', 'AI3', 'AI474');
  await h.press('tsNext');
  await h.told('the list is saved');
  h.type('AI331', '12');
  h.fields('AI331')[0].setSelectionRange(1, 1);
  await h.told('the men after the list');
  const field = h.fields('AI331')[0];
  assert.deepEqual([h.on(field), field.value, field.selectionStart, h.row('AI331')[5], h.says()], [true, '12', 1, `2 ${ARROW} 4`, ONE_LIMIT]);
  // The same words are not said again.
  const words = h.$('tsSays').lastElementChild.firstChild;
  h.type('AI331', '11');
  assert.ok(h.says()[0] === ONE_LIMIT[0] && h.$('tsSays').lastElementChild.firstChild === words);

  // What stands above the sections is new even when no section is another.
  const same = await men(t, 2);
  await same.add('AI', 'AI3', 'AI472');
  await same.pass(400);
  const before = TOLD.answers['the men'].answer.sections;
  await same.told('a course in AI3', answer => {
    answer.sections = before;
    answer.programmes[0].needs.AI5 = { students: 9, can: { AI471: 3 }, without: 9 };
  });
  assert.equal(same.facts()[say('Students without an elective course', 'طلاب بلا مقرر اختياري')], '20');
  // An elective that is needed by now comes out of those put aside, and the list stays open.
  assert.deepEqual([h.d.querySelectorAll('[data-board="AI"] details').length, same.d.querySelectorAll('[data-board="AI"] details').length], [1, 0]);
  assert.equal(same.stands('AI', 'AI5')[0], say('9 students need it', 'الطلاب الذين يحتاجونه: 9'));
  assert.ok(same.elective('AI', 'AI3').querySelector('.el-offer').contains(same.d.activeElement));
});

test('a list that somebody else has saved meanwhile is not replaced: the change stands on the new one', async t => {
  const h = await men(t, 2, 'the men after the list');
  await h.add('AI', 'AI1', 'AI472');
  await h.press('tsNext');
  await h.told('the list is another one');
  await h.told('the list as it is');
  const words = say('Somebody else has changed this list meanwhile: AI (M). Your changes are on the new list now. Look at it, then save.', 'غيّر شخص آخر هذه القائمة أثناء تعديلك: AI (M). تعديلاتك الآن على القائمة الجديدة. راجعها ثم احفظ.');
  assert.deepEqual([h.panel(), h.says(), h.bar()], [2, [words, 'warning'], [BACK, UNDO, SAVE_NEXT]]);
  assert.deepEqual([h.stands('AI', 'AI1')[1].map(([code]) => code), h.stands('AI', 'AI3')[1]], [['AI472', 'AI474'], []]);
  await h.told('AI472 in AI1 of the other list');
  assert.deepEqual([h.says(), h.stands('AI', 'AI3')[2]], [[words, 'warning'], NONE]);
  await h.press('tsNext');
  await h.told('both lists are saved');
  assert.deepEqual([h.panel(), h.says()[1]], [3, '']);
});

test('somebody else\'s list also comes with the numbers', async t => {
  const h = await men(t, 2);
  const theirs = TOLD.answers['the list as it is'].answer.lists.M;
  await h.add('AI', 'AI3', 'AI472');
  await h.pass(400);
  await h.told('a course in AI3', answer => { answer.programmes[0].lists.lists.M = theirs; answer.programmes[1].lists.lists.M.base = theirs.own; });
  assert.match(h.says()[0], new RegExp(say('^Somebody else has changed this list meanwhile: AI \\(M\\)', '^غيّر شخص آخر هذه القائمة أثناء تعديلك: AI \\(M\\)')));
  assert.deepEqual([h.stands('AI', 'AI1')[1].map(([code]) => code), h.stands('AI', 'AI3')[1].map(([code]) => code), h.stands('AI', 'AI3')[2]], [['AI474'], ['AI472'], '']);
  await h.told('AI472 in AI3 of the other list');
  assert.deepEqual([h.stands('AI', 'AI3')[2], h.says()[1]], [WITHOUT(20), 'warning']);

  // Where nothing is being changed there is nothing to say: the new list is there.
  const calm = await men(t, 2);
  await calm.add('AI', 'AI3', 'AI472');
  await calm.pass(400);
  await calm.told('a course in AI3', answer => { answer.programmes[1].lists.lists.M.version = 'another'; });
  assert.deepEqual([calm.says(), calm.waiting.length], [UNSAVED, 0]);
});

test('a course that leaves the catalogue while it is being chosen is pointed out', async t => {
  const h = await men(t, 2, 'the men after somebody else');
  await h.add('AI', 'AI3', 'AI473');
  await h.pass(400);
  await h.told('AI473 is no elective any more');
  await h.told('the list without AI473');
  assert.match(plain(h.elective('AI', 'AI3').querySelector('.el-courses').textContent), new RegExp(say('Does not fit this elective any more. It goes when you save.', 'لم يعد يناسب هذا المقرر الاختياري. يُزال عند الحفظ.')));
  await h.told('the choice without AI473');
  assert.deepEqual([h.stands('AI', 'AI3')[2], h.says(), h.waiting.length], [WITHOUT(40), UNSAVED, 0]);

  // Where the list says that it still fits, it is not asked for over and over: the page says why.
  const again = await men(t, 2, 'the men after somebody else');
  await again.add('AI', 'AI3', 'AI473');
  await again.pass(400);
  await again.told('AI473 is no elective any more');
  await again.told('the list without AI473', answer => { answer.slots.forEach(one => one.fits.push('AI473')); });
  assert.deepEqual([again.says(), again.waiting.length], [[say('AI3 -> AI473: course not found in catalogue', 'AI3 ← AI473: المقرر ليس في قائمة المقررات الاختيارية'), 'warning'], 0]);

  // Not when somebody has gone on meanwhile: then the newest choice is asked for.
  const on = await men(t, 2, 'the men after somebody else');
  await on.add('AI', 'AI3', 'AI473');
  await on.pass(400);
  await on.told('AI473 is no elective any more');
  await on.press(on.elective('AI', 'AI3').querySelector('[data-elective-drop="AI473"]'));
  await on.pass(400);
  await on.lost('the list without AI473');
  await on.told('the men after somebody else');
  assert.deepEqual([on.says(), on.steps()[2][1]], [['', ''], say('11 sections', '11 شعبة')]);
});

test('nothing that was changed is lost without a word', async t => {
  const h = await men(t, 1);
  await h.press('tsNext');
  const free = new h.w.Event('beforeunload', { cancelable: true });
  h.w.dispatchEvent(free);
  assert.equal(free.defaultPrevented, false);
  await h.add('AI', 'AI3', 'AI472');
  for (const leave of ['tsBack', h.step(1), h.step(3)]) {
    await h.press(leave);
    assert.deepEqual([h.says(), h.panel()], [FIRST, 2]);
  }
  h.side('F', 'tsSideTop').click();
  assert.deepEqual([h.says(), h.side('M', 'tsSideTop').checked, h.address()], [FIRST, true, `${MEN}&step=2`]);
  await h.goes(-1);
  assert.deepEqual([h.says(), h.panel(), h.address()], [FIRST, 2, `${MEN}&step=2`]);
  const leaves = new h.w.Event('beforeunload', { cancelable: true });
  h.w.dispatchEvent(leaves);
  assert.equal(leaves.defaultPrevented, true);

  await h.press('tsUndo');
  assert.deepEqual([h.says(), h.bar(), h.stands('AI', 'AI3')[1], h.on(h.$('tsNext'))], [['', ''], [BACK, NEXT], [], true]);
  await h.press('tsBack');
  assert.deepEqual([h.panel(), h.on(h.title(1))], [1, true]);
});

test('the numbers of before a change come back with Undo', async t => {
  const h = await men(t, 2);
  await h.add('AI', 'AI3', 'AI472');
  await h.pass(400);
  await h.told('a course in AI3');
  await h.press('tsUndo');
  assert.deepEqual([h.stands('AI', 'AI3')[2], h.steps()[2][1]], [NONE, '…']);
  await h.pass(400);
  await h.told('the men');
  assert.equal(h.steps()[2][1], say('8 sections', '8 شعب'));

  // That others did not come says nothing about them.
  const failed = await men(t, 2);
  await failed.add('AI', 'AI3', 'AI472');
  await failed.pass(400);
  await failed.lost('a course in AI3');
  await failed.press('tsUndo');
  await failed.pass(400);
  assert.deepEqual([failed.says(), failed.bar(), failed.old(), failed.stands('AI', 'AI3')[2], failed.waiting.length], [['', ''], [BACK, NEXT], false, NONE, 0]);
});

test('what goes with a save is gone from the page after it', async t => {
  const h = await open(t, `${MEN}&step=2`);
  await h.told('the men', answer => { answer.programmes[0].lists.lists.M.own.push(['AI9', 'AI470']); });
  const gone = () => [...h.$('tsPlans').querySelectorAll('.el-doubt')].map(one => plain(one.textContent));
  assert.deepEqual(gone(), [say('Not in the plan any more. They go when you save: AI9: AI470', 'لم تعد هذه في الخطة، وتُزال عند الحفظ: AI9: AI470')]);
  await h.add('AI', 'AI3', 'AI472');
  await h.add('AI', 'AI3', 'AI474');
  await h.press('tsNext');
  await h.told('the list is saved');
  await h.told('the men after the list');
  assert.deepEqual([h.panel(), h.says(), gone()], [3, [SAVED_LIST, ''], []]);
});

test('a save whose answer is lost is nobody else\'s', async t => {
  const onFile = TOLD.answers['the men after the list'].answer.programmes;
  const saving = async () => {
    const h = await men(t, 2);
    await h.add('AI', 'AI3', 'AI472');
    await h.add('AI', 'AI3', 'AI474');
    await h.press('tsNext');
    await h.lost('the list is saved');
    assert.deepEqual([h.panel(), h.says(), h.bar()], [2, [`${say('Not saved: AI (M).', 'لم يُحفظ: AI (M).')} ${NO_ANSWER}`, 'warning'], [BACK, UNDO, SAVE_NEXT]]);
    return h;
  };
  // The numbers come with the list as it is on file.
  const h = await saving();
  await h.told('two courses in AI3', answer => { answer.programmes.forEach((one, index) => { one.lists = onFile[index].lists; }); });
  assert.deepEqual([h.panel(), h.says(), h.bar()], [2, [SAVED_LIST, ''], [BACK, NEXT]]);
  await h.told('the men after the list');
  assert.deepEqual([h.stands('AI', 'AI3')[2], h.waiting.length], [COVERED, 0]);

  // They do not come either, and the list is saved once more.
  const again = await saving();
  await again.lost('two courses in AI3');
  await again.press('tsNext');
  await again.refused('the list is saved', 409, { ok: false, code: 'LIST_CHANGED', error: 'Somebody else has changed this list meanwhile.' });
  await again.told('the list as it is', answer => { answer.lists = onFile[0].lists.lists; });
  assert.deepEqual([again.panel(), again.says()], [3, [SAVED_LIST, '']]);
});

test('numbers that do not come after a save are missed, and asked for again', async t => {
  const h = await men(t, 2);
  await h.add('AI', 'AI3', 'AI472');
  await h.add('AI', 'AI3', 'AI474');
  await h.press('tsNext');
  await h.told('the list is saved');
  await h.lost('the men after the list');
  assert.deepEqual([h.panel(), h.says(), h.bar(), h.old()], [3, [`${SAVED_LIST}. ${NO_ANSWER}`, 'warning'], [BACK, AGAIN], true]);
  await h.press('tsNext');
  assert.deepEqual([h.says(), h.bar(), h.old(), h.panel()], [[SAVED_LIST, ''], [BACK, NEXT], true, 3]);
  await h.told('the men after the list');
  assert.deepEqual([h.says(), h.old(), h.steps()[2][1]], [[SAVED_LIST, ''], false, say('9 sections', '9 شعب')]);

  // Also by who may make no timetable, and has nothing else to press at the end.
  const part = await open(t, `${MEN}&step=4`);
  const none = answer => { answer.may.timetable = false; answer.may.teachers = false; };
  await part.told('the men', none);
  part.w.dispatchEvent(Object.assign(new part.w.Event('pageshow'), { persisted: true }));
  await part.lost('the men');
  assert.deepEqual([part.says(), part.bar()], [[NO_ANSWER, 'warning'], [BACK, AGAIN]]);
  await part.press('tsNext');
  await part.told('the men', none);
  assert.deepEqual([part.says(), part.bar()], [['', ''], [BACK]]);
});

test('the sections, with the limit that somebody types, before it is saved', async t => {
  const h = await men(t, 3);
  const facts = (sections, more) => ({ [say('Students', 'الطلاب')]: '60', [say('Courses', 'المقررات')]: '5', [say('Sections', 'الشعب')]: sections, ...more });
  const left = { [say('Students without an elective course', 'طلاب بلا مقرر اختياري')]: '40', [say('Students with no recorded section', 'طلاب بلا شطر مسجَّل')]: '1' };
  assert.deepEqual(h.facts(), facts('8', left));
  assert.deepEqual(h.rows(), [
    ['AI3', '3', '40', '', '(40)', '1', '40'], ['AI331', '4', '40', '', '(25)', '2', '20'], ['AI471', '3', '60', '', '(40)', '2', '30'],
    ['MATH205', '3', '20', '', '35', '1', '20'], ['MATH205', '3', '40', '', '35', '2', '20'],
  ]);
  const groups = () => [...h.$('tsLimits').querySelectorAll('.ts-group')].map(one => plain(one.textContent));
  const ours = n => say(`Courses of this department 3 courses, ${n} sections`, `مقررات هذا القسم المقررات: 3، الشعب: ${n}`);
  assert.deepEqual(groups(), [ours(5), say('Courses of other departments 2 courses, 3 sections', 'مقررات الأقسام الأخرى المقررات: 2، الشعب: 3')]);
  // What a row says besides its numbers.
  const row = code => h.$('tsLimits').querySelector(`tr[data-code="${code}"]`);
  assert.match(plain(row('AI3').children[1].textContent), new RegExp(NONE));
  assert.equal(plain(row('AI471').children[1].textContent), `AI471 Name ${say('←', '→')} AI1`, 'called as in the list it was chosen from');
  assert.equal(plain(row('MATH205').querySelector('.ts-apart').textContent), say('AI 45, AI2 35', 'AI 45، AI2 35'));
  assert.equal(row('AI331').querySelector('.ts-apart'), null);
  assert.equal(h.fields('AI331')[0].getAttribute('aria-label'), say('Max per section of AI331 AI331 Name', 'الحد الأقصى لشعبة AI331 AI331 Name'));
  assert.match(h.text('tsMaxMeans'), new RegExp(say('^For men only\\.', '^للطلاب فقط\\.')));
  assert.match(h.text('tsOff'), new RegExp(say('^Not on the timetable: 1.* AI492 .*40 students$', '^خارج الجدول: 1.* AI492 .*الطلاب: 40$')));

  h.type('AI331', '10');
  assert.deepEqual([h.row('AI331'), h.facts()[say('Sections', 'الشعب')]], [['AI331', '4', '40', say('was 25', 'كان 25'), '10', `2 ${ARROW} 4`, '10'], `8 ${ARROW} 10`]);
  assert.deepEqual([groups()[0], h.says(), h.bar(), row('AI331').hasAttribute('data-changed')], [ours(7), ONE_LIMIT, [BACK, UNDO, SAVE_NEXT], true]);
  assert.deepEqual(h.steps().slice(2).map(one => one[1]), [say('10 sections', '10 شعب'), ''], 'who teaches the new sections is not known');
  await h.pass(5000);
  assert.equal(h.asked.length, 1, 'nothing is asked for a limit');

  // The digits of any keyboard; emptied it is as before; the rule's own number is a limit too.
  h.type('AI331', '٢٠');
  assert.deepEqual([h.row('AI331').slice(3), h.steps()[3][1]], [[say('was 25', 'كان 25'), '٢٠', '2', '20'], NAMELESS(4)]);
  h.type('AI331', '');
  assert.deepEqual([h.row('AI331').slice(3), h.says(), h.bar()], [['', '(25)', '2', '20'], ['', ''], [BACK, NEXT]]);
  h.type('AI331', '25');
  assert.deepEqual([h.row('AI331').slice(3), h.says()], [['', '25', '2', '20'], ONE_LIMIT]);
  await h.press('tsUndo');
  assert.deepEqual([h.row('AI331').slice(3), h.says()], [['', '(25)', '2', '20'], ['', '']]);

  // Two courses of one code have one limit, and emptied they have the rule.
  h.type('MATH205', '5', 1);
  assert.deepEqual([h.row('MATH205', 0).slice(3), h.row('MATH205', 1).slice(3), h.says()], [[say('was 35', 'كان 35'), '5', `1 ${ARROW} 4`, '5'], [say('was 35', 'كان 35'), '5', `2 ${ARROW} 8`, '5'], ONE_LIMIT]);
  h.type('MATH205', '');
  assert.deepEqual([h.row('MATH205', 0).slice(3), h.row('MATH205', 1).slice(3)], [[say('was 35', 'كان 35'), '(50)', '1', '20'], [say('was 35', 'كان 35'), '(50)', `2 ${ARROW} 1`, '40']]);
  await h.press('tsUndo');

  // The lowest limit of its programmes stands in the field. Typed, it becomes the limit of each.
  assert.equal(h.fields('MATH205')[0].value, '35');
  h.type('MATH205', '35');
  assert.deepEqual([h.says(), h.row('MATH205', 0).slice(3), row('MATH205').hasAttribute('data-changed')], [ONE_LIMIT, ['', '35', '1', '20'], true]);
  await h.press('tsUndo');

  // Down and up as in a sheet.
  h.fields('AI331')[0].focus();
  h.key(h.fields('AI331')[0], 'ArrowDown');
  assert.ok(h.on(h.fields('AI471')[0]));
  h.key(h.fields('AI471')[0], 'Enter');
  assert.ok(h.on(h.fields('MATH205')[0]));
  h.key(h.fields('MATH205')[0], 'ArrowUp');
  assert.ok(h.on(h.fields('AI471')[0]));
  assert.equal(h.key(h.fields('AI471')[0], 'ArrowRight'), true, 'other keys do what they do');
});

test('thousands have a comma', async t => {
  const h = await open(t, `${MEN}&step=3`);
  await h.told('the men', answer => { answer.students = 2285; answer.without_elective = 1040; });
  const facts = h.facts();
  assert.deepEqual([facts[say('Students', 'الطلاب')], facts[say('Students without an elective course', 'طلاب بلا مقرر اختياري')]], ['2,285', '1,040']);
});

test('a number that is no limit is not sent, and the page goes to it', async t => {
  const h = await men(t, 3);
  h.type('AI471', '30');
  for (const text of ['0', '501', '1.5', '-3', 'ten', '1e2']) {
    h.type('AI331', text);
    assert.deepEqual([h.fields('AI331')[0].getAttribute('aria-invalid'), h.row('AI331').slice(5)], ['true', ['2', '20']], text);
    h.$('tsNext').focus();
    await h.press('tsNext');
    assert.deepEqual([h.says(), h.on(h.fields('AI331')[0]), h.asked.length], [[say('AI331: a whole number from 1 to 500.', 'AI331: رقم صحيح من 1 إلى 500.'), 'warning'], true, 1], text);
  }
  for (const text of ['1', '500', ' 30 ']) {
    h.type('AI331', text);
    assert.equal(h.fields('AI331')[0].getAttribute('aria-invalid'), 'false', text);
  }
  assert.equal(h.says()[0], say('Not saved yet: 2 limits, for men only', 'حدود لم تُحفظ بعد، للطلاب فقط: 2'));
});

test('a limit is looked at, saved for this side only, and then the numbers are the new ones', async t => {
  const h = await men(t, 3, 'the men after the list');
  h.type('AI331', '10');
  await h.press('tsNext');
  assert.deepEqual([h.says()[0], h.d.querySelector('[data-panel="3"]').inert], [say('Saving…', 'جارٍ الحفظ…'), true]);
  await h.told('a look at AI331');
  await h.told('AI331 is saved');
  assert.equal(h.says()[0], say('Saving…', 'جارٍ الحفظ…'), 'until the new numbers are there');
  await h.told('the men after the limit');
  assert.deepEqual([h.says(), h.bar(), h.panel(), h.old(), h.steps()[3][1]], [SAVED_LIMITS, [BACK, GENERATE], 4, false, NAMELESS(8)]);
  await h.told('everybody');
  await h.press('tsBack');
  assert.deepEqual([h.says(), h.panel(), h.row('AI331').slice(3), h.$('tsLimits').querySelectorAll('[data-changed]').length, h.d.querySelector('[data-panel="3"]').inert], [['', ''], 3, ['', '10', '4', '10'], 0, false]);

  // Emptied it goes back to the rule.
  h.type('AI331', '');
  assert.deepEqual([h.row('AI331').slice(3), h.says()], [[say('was 10', 'كان 10'), '(25)', `4 ${ARROW} 2`, '20'], ONE_LIMIT]);
  await h.press('tsNext');
  await h.told('a look at no limit for AI331');
  await h.told('AI331 has none');
  await h.told('the men after the list');
  assert.deepEqual([h.says(), h.panel(), h.row('AI331').slice(3), h.waiting.length], [SAVED_LIMITS, 4, ['', '(25)', '2', '20'], 0]);
});

test('the limit of one programme can be given to the others too', async t => {
  const h = await men(t, 3, 'the men at last');
  const apart = of => plain(of.$('tsLimits').querySelector('tr[data-code="MATH205"] .ts-apart')?.textContent ?? '');
  assert.deepEqual([h.fields('MATH205')[0].value, apart(h)], ['35', say('AI 45, AI2 35', 'AI 45، AI2 35')]);
  h.type('MATH205', '35');
  // New numbers that say the same change nothing about that.
  h.w.dispatchEvent(Object.assign(new h.w.Event('pageshow'), { persisted: true }));
  await h.told('the men at last');
  assert.deepEqual([h.says(), h.bar()], [ONE_LIMIT, [BACK, UNDO, SAVE_NEXT]]);
  await h.press('tsNext');
  await h.told('a look at one limit for both');
  await h.told('one limit for both');
  await h.told('the men with one limit for both');
  assert.deepEqual([h.says(), h.fields('MATH205')[0].value, apart(h)], [SAVED_LIMITS, '35', '']);
  await h.told('everybody');
  await h.press('tsBack');
  h.type('MATH205', '35');
  assert.deepEqual(h.says(), ['', ''], 'now it is the limit of both');

  const women = await open(t, `${MEN.replace('section=M', 'section=F')}&step=3`);
  await women.told('the women');
  assert.deepEqual([women.fields('MATH205')[0].value, apart(women)], ['45', 'AI 45']);
  for (const text of ['45', '']) {
    women.type('MATH205', text);
    assert.equal(women.says()[1], 'unsaved', text);
  }
});

test('a limit that somebody else has saved meanwhile is shown before anything replaces it', async t => {
  const words = [say('Somebody else has changed these limits meanwhile: AI331. Look at them, then save.', 'غيّر شخص آخر هذه الحدود أثناء تعديلك: AI331. راجعها ثم احفظ.'), 'warning'];
  const shown = [say('was 12', 'كان 12'), '10', '4', '10'];
  const look = await men(t, 3);
  look.type('AI331', '10');
  await look.press('tsNext');
  await look.told('a look at the other limit');
  await look.told('the men after somebody else');
  assert.deepEqual([look.says(), look.row('AI331').slice(3), look.bar()], [words, shown, [BACK, UNDO, SAVE_NEXT]], 'seen in the look: nothing was saved');

  // Now it has been seen, and may be replaced.
  await look.press('tsNext');
  await look.told('a look at the other limit');
  assert.equal(look.waiting[0].body.dry_run, false);

  const save = await men(t, 3);
  save.type('AI331', '10');
  await save.press('tsNext');
  await save.told('a second look at AI331');
  await save.told('the limit is another one');
  await save.told('the men after somebody else');
  assert.deepEqual([save.says(), save.row('AI331').slice(3)], [words, shown], 'seen in the save: it was refused');

  // Without the new numbers nobody has seen it, so it is looked at again.
  const unseen = async () => {
    const h = await men(t, 3);
    h.type('AI331', '10');
    await h.press('tsNext');
    await h.told('a look at the other limit');
    await h.lost('the men after somebody else');
    assert.deepEqual([h.says(), h.row('AI331').slice(3, 5), h.bar(), h.old()], [KEPT(NO_ANSWER), [say('was 25', 'كان 25'), '10'], [BACK, UNDO, SAVE_NEXT], true]);
    return h;
  };
  const again = await unseen();
  await again.press('tsNext');
  await again.told('a look at the other limit');
  await again.told('the men after somebody else');
  assert.deepEqual([again.says(), again.row('AI331').slice(3)], [words, shown]);
  const left = await unseen();
  await left.press('tsUndo');
  assert.deepEqual([left.says(), left.old()], [['', ''], true]);
  await left.pass(400);
  await left.told('the men after somebody else');
  assert.deepEqual([left.row('AI331').slice(3), left.old()], [['', '12', '4', '10'], false]);

  // Two who have the same in mind are in nobody's way.
  const same = await men(t, 3);
  same.type('AI331', '12');
  await same.press('tsNext');
  const answer = copy(TOLD.answers['a look at the other limit'].answer);
  same.waiting.shift().reply(200, { ...answer, changes: [], unchanged: 2 });
  await settle();
  await same.told('the men after somebody else');
  assert.deepEqual([same.says(), same.row('AI331').slice(3)], [SAVED_LIMITS, ['', '12', '4', '10']]);
});

test('a limit that is not saved stays in its field, with the reason', async t => {
  const h = await men(t, 3);
  const press = async () => { h.type('AI331', '10'); await h.press('tsNext'); };
  await press();
  await h.lost('a look at AI331');
  assert.deepEqual([h.says(), h.row('AI331').slice(3, 5), h.waiting.length, h.old()], [KEPT(NO_ANSWER), [say('was 25', 'كان 25'), '10'], 0, false]);

  await press();
  await h.told('a look at AI331');
  await h.refused('AI331 is saved', 503, { ok: false, code: 'audit_unavailable', error: 'The audit log could not be written.' });
  await h.told('the men');
  assert.deepEqual([h.says(), h.row('AI331').slice(3, 5), h.bar()], [KEPT(say('The change could not be recorded in the audit log. Try again.', 'تعذّر تسجيل التغيير في سجل التدقيق. حاول مرة أخرى.')), [say('was 25', 'كان 25'), '10'], [BACK, UNDO, SAVE_NEXT]]);

  // The answer of a save is lost: the new numbers say whether it was saved.
  await press();
  await h.told('a look at AI331');
  await h.lost('AI331 is saved');
  await h.lost('the men');
  assert.deepEqual([h.says(), h.row('AI331')[4], h.old()], [KEPT(NO_ANSWER), '10', true], 'they can be from before the save');
  await press();
  await h.told('a look at AI331');
  await h.lost('AI331 is saved');
  await h.told('the men after the limit');
  assert.deepEqual([h.says(), h.row('AI331').slice(3), h.panel()], [SAVED_LIMITS, ['', '10', '4', '10'], 4]);
});

test('after a save without new numbers no old ones are shown', async t => {
  const h = await men(t, 3);
  h.type('AI331', '10');
  await h.press('tsNext');
  await h.told('a look at AI331');
  await h.told('AI331 is saved');
  await h.lost('the men after the limit');
  assert.deepEqual([h.says(), h.bar(), h.wait(), h.panel(), h.steps()[2][1]], [SAVED_LIMITS, [BACK, AGAIN], [true, NO_ANSWER, true], 4, '']);
  await h.press('tsNext');
  assert.deepEqual([h.wait(), h.bar()], [[true, COUNTING, false], [BACK, GENERATE]]);
  await h.told('the men after the limit');
  assert.deepEqual([h.wait(), h.row('AI331')[4]], [[false, '', false], '10']);
});

test('the teachers: who may teach each course, what each would get, and which sections have nobody', async t => {
  const h = await open(t, `${MEN}&step=4`);
  assert.deepEqual([h.panel(), h.wait(), h.given()], [4, [true, COUNTING, false], []]);
  await h.told('the men with teachers');
  assert.deepEqual([h.wait(), h.bar(), h.says(), h.steps()[3]], [[false, '', false], [BACK, GENERATE], ['', ''], ['now', NAMELESS(5), 'warning']]);
  assert.deepEqual(h.given(), [
    ['AI3', '1', say('Choose its course first', 'اختر مقررها أولاً'), ''], ['AI331', '4', [`${DR.amal} 2`, `${DR.dalal} ${INACTIVE}`], '2'], ['AI472', '1', [], '1'], ['AI474', '2', [], '2'],
  ]);
  assert.equal(plain(h.course('AI472').children[1].textContent), 'AI472 Name');
  const number = h.course('AI331').querySelector('.ts-each');
  assert.deepEqual([number.title, plain(number.lastElementChild.textContent)], Array(2).fill(say('2 sections', 'شعبتان')), 'said in words too');
  assert.deepEqual(h.facts('tsGivenFacts'), { [say('Courses', 'المقررات')]: '3', [say('Sections', 'الشعب')]: '7', [say('Hours to teach', 'ساعات التدريس المطلوبة')]: '25', [say('Teachers’ hours', 'ساعات المدرسين')]: '8' });
  assert.deepEqual(h.weeks(), [[DR.amal, OF(8, 8), '--w: 100']]);
  // Those of other colleges are put aside, and nobody is missed there.
  assert.equal(h.text('tsOutsideName'), say('Taught by other colleges: 2', 'تدرّسها كليات أخرى: 2'));
  assert.deepEqual([h.$('tsOutside').open, h.given('tsOutside')], [false, [['MATH205', '1', [], ''], ['MATH205', '2', [DR.zaki], '']]]);
  assert.equal(inSight(h.$('tsTheirs')), false, 'no other department teaches them anything');

  // What no timetable gives a time to stands in the steps that list courses.
  const off = () => inSight(h.$('tsOff'));
  assert.equal(off(), true);
  await h.told('everybody');
  await h.press(h.course('AI3').querySelector('[data-choose]'));
  assert.deepEqual([h.panel(), h.on(h.title(2)), off()], [2, true, false], 'its course is chosen there');
  await h.press('tsNext');
  assert.deepEqual([h.panel(), off()], [3, true]);

  // Who may name teachers and choose no electives is not sent there.
  const part = await men(t, 4, 'the men with teachers', { edit: answer => { answer.may.electives = { AI: ['F'], AI2: [] }; } });
  assert.deepEqual([part.given()[0], part.course('AI3').querySelector('button')], [['AI3', '1', NONE, ''], null]);
});

test('a course has one list for the students of every department, and another department names its own', async t => {
  const h = await people(t, 'the men beside other departments');
  const name = code => plain(h.course(code).children[1].textContent);
  assert.deepEqual(h.given().map(([code, sections]) => [code, sections]), [['AI331', '5']]);
  assert.equal(name('AI331'), `AI331 Name${say('AI/AI2 4, IS 1', 'AI/AI2 4، IS 1')}`);
  assert.deepEqual(h.facts('tsGivenFacts')[say('Sections', 'الشعب')], '5', 'theirs wants a teacher of ours too');

  // Whom another department has chosen is read here, and changed there.
  const box = h.$('tsTheirs'), cells = code => [...h.course(code).children].map(cell => plain(cell.textContent));
  assert.deepEqual([h.text('tsTheirsName'), box.open], [say('Taught by other departments: 2', 'تدرّسها أقسام أخرى: 2'), false]);
  const by = say('Information Systems', 'نظم المعلومات');
  assert.deepEqual(['IS201', 'IS202'].map(cells), [
    ['IS201', 'IS201 Name', '1', `${DR.carim}${say(', ', '، ')}${DR.zaki}`, by], ['IS202', 'IS202 Name', '1', say('Nobody yet', 'لا أحد بعد'), by],
  ]);
  assert.equal(box.querySelector('button'), null);
  assert.deepEqual(h.weeks().map(([who]) => who), [DR.badr, DR.carim], 'the hours of our own courses');

  // What is added goes to the one list there is.
  await h.name('AI331', 'amal');
  assert.deepEqual([h.says(), h.given('tsTheirs').length], [NAMES('AI331'), 2]);
});

test('a teacher is added to a course, and taken off it', async t => {
  const h = await people(t);
  const button = h.opener('AI331');
  assert.deepEqual([plain(button.textContent), button.getAttribute('aria-label'), button.getAttribute('aria-expanded')], [say('Teacher', 'مدرس'), say('Add a teacher to AI331', 'إضافة مدرس إلى AI331'), 'false']);
  await h.press(button);
  // Those of the department first, and nobody who is named already or teaches no more.
  const free = n => say(`${n} h free`, `${n} ساعة متاحة`);
  assert.deepEqual(h.offered(), [[DR.badr, 'AI2', ''], [DR.carim, 'CS', free(12)], [DR.zaki, 'Languages', '']]);
  assert.deepEqual([h.on(h.find()), h.course('AI331').nextElementSibling === h.d.querySelector('.ts-pick'), h.opener('AI331').getAttribute('aria-expanded')], [true, true, 'true']);

  await h.press(h.adder('badr'));
  assert.deepEqual([h.says(), h.bar(), h.text('tsNews')], [NAMES('AI331'), [BACK, UNDO, SAVE], say('Added to AI331: Dr Badr', 'أُضيف إلى AI331: د. بدر')]);
  // What that comes to is not known yet, and the numbers there are look old.
  assert.deepEqual([h.given()[1], h.old(), h.steps()[3], h.weeks()[1]], [['AI331', '4', [`${DR.amal} 2`, `${DR.dalal} ${INACTIVE}`, DR.badr], '2'], true, ['now', '…', ''], [DR.badr, '', undefined]]);
  assert.deepEqual([h.course('AI331').hasAttribute('data-changed'), h.course('AI472').hasAttribute('data-changed')], [true, false]);
  await h.pass(400);
  await h.told('Badr for AI331');
  const both = [`${DR.amal} 2`, `${DR.dalal} ${INACTIVE}`, `${DR.badr} 2`];
  assert.deepEqual([h.given()[1], h.old(), h.steps()[3]], [['AI331', '4', both, COVERS], false, ['now', NAMELESS(3), 'warning']]);
  assert.deepEqual(h.weeks(), [[DR.amal, OF(8, 8), '--w: 100'], [DR.badr, say('8 h', '8 ساعات'), undefined]]);
  assert.deepEqual(Object.keys(h.facts('tsGivenFacts')).length, 3, 'what somebody without a limit can teach is not known');

  // The list is still open, and the keyboard is where the next name stands.
  assert.deepEqual([h.offered().map(([name]) => name), h.on(h.adder('carim'))], [[DR.carim, DR.zaki], true]);
  // Under another course it is another list, and one is open at a time.
  await h.press(h.opener('AI472'));
  assert.deepEqual([h.offered()[0], h.d.querySelectorAll('.ts-pick').length, h.opener('AI331').getAttribute('aria-expanded')], [[DR.amal, 'AI, AI2', say('No hours free', 'لا ساعات متاحة')], 1, 'false']);
  await h.press(h.opener('AI472'));
  assert.deepEqual([h.find(), h.on(h.opener('AI472'))], [null, true]);

  // Taken off again there is nothing to save.
  await h.press(h.dropper('AI331', 'badr'));
  assert.deepEqual([h.says(), h.bar(), h.text('tsNews'), h.on(h.dropper('AI331', 'dalal'))], [['', ''], [BACK, GENERATE], say('Taken off AI331: Dr Badr', 'أُزيل من AI331: د. بدر'), true]);
  await h.press(h.dropper('AI331', 'amal'));
  assert.ok(h.on(h.dropper('AI331', 'dalal')), 'on the name that comes into its place');
  await h.press(h.dropper('AI331', 'dalal'));
  assert.deepEqual([h.says(), h.on(h.opener('AI331')), h.given()[1][2], h.weeks()], [NAMES('AI331'), true, [], []]);
  assert.equal(h.text('tsNobodyNamed'), say('No teacher is named yet.', 'لم يُسمَّ أي مدرس بعد.'));
  assert.ok(inSight(h.$('tsNobodyNamed')) && inSight(h.$('tsHours')));
  await h.pass(400);
  await h.told('nobody for AI331');
  assert.deepEqual([h.given()[1], h.steps()[3][1]], [['AI331', '4', [], '4'], NAMELESS(7)]);

  await h.press('tsUndo');
  assert.deepEqual([h.says(), h.given()[1][2].map(one => one.slice(0, DR.amal.length)), h.on(h.$('tsNext')), h.old()], [['', ''], [DR.amal, DR.dalal.slice(0, DR.amal.length)], true, true]);
  await h.pass(400);
  await h.told('the men with teachers');
  assert.deepEqual([h.given()[1], h.old(), h.waiting.length], [['AI331', '4', [`${DR.amal} 2`, `${DR.dalal} ${INACTIVE}`], '2'], false, 0]);
});

test('somebody is found by any of their names or by their department, and named with Enter', async t => {
  const h = await people(t);
  await h.press(h.opener('AI331'));
  const left = text => { h.seek(text); return h.offered().map(([name]) => name); };
  assert.deepEqual(['cs', 'BADR', 'بدر', 'dr  lang', 'cs badr', ''].map(left), [[DR.carim], [DR.badr], [DR.badr], [DR.zaki], [], [DR.badr, DR.carim, DR.zaki]]);
  left('nobody');
  assert.equal(h.nobody(), say('No teacher matches.', 'لا يوجد مدرس مطابق.'));
  // Enter takes the only one left, and no one where there are more.
  left('dr');
  h.key(h.find(), 'Enter');
  left('');
  h.key(h.find(), 'Enter');
  assert.deepEqual([h.says(), h.given()[1][2].length], [['', ''], 2]);
  left('carim');
  h.key(h.find(), 'Enter');
  assert.deepEqual([h.says(), h.given()[1][2][2], h.on(h.find()), h.find().value, h.offered().map(([name]) => name)], [NAMES('AI331'), DR.carim, true, '', [DR.badr, DR.zaki]]);
  assert.deepEqual(h.weeks()[1], [DR.carim, OF(0, 12), '--w: 0'], 'with the limit, as far as it is known');

  // Escape takes back what was typed, then the list. Elsewhere it does nothing.
  left('zz');
  assert.equal(h.key(h.find(), 'Escape'), false);
  assert.deepEqual([h.find().value, h.offered().length, h.on(h.find())], ['', 2, true]);
  h.key(h.find(), 'Escape');
  assert.deepEqual([h.find(), h.on(h.opener('AI331'))], [null, true]);
  await h.press(h.opener('AI331'));
  h.opener('AI472').focus();
  assert.deepEqual([h.key(h.opener('AI472'), 'Escape'), Boolean(h.find())], [true, true]);

  await h.name('AI331', 'badr');
  await h.press(h.adder('zaki'));
  assert.deepEqual([h.offered(), h.nobody(), h.on(h.find())], [[], say('Every teacher is on it already.', 'كل المدرسين مضافون من قبل.'), true]);

  // Who is of the department comes first, whatever the names. The keyboard stays at its place.
  const near = await men(t, 4, 'the men with teachers');
  await near.told('everybody', answer => { answer.instructors.find(one => one.id === WHO.amal).programmes = []; });
  await near.press(near.opener('AI472'));
  assert.deepEqual(near.offered().map(([name]) => name), [DR.badr, DR.amal, DR.carim, DR.zaki]);
  await near.press(near.adder('amal'));
  assert.ok(near.on(near.adder('carim')));
});

test('the names are saved for this side only, and nothing is lost without a word', async t => {
  const h = await people(t);
  for (const code of ['AI474', 'AI331', 'AI472']) await h.name(code, 'badr');
  const unsaved = NAMES(say('AI331, AI472, AI474', 'AI331، AI472، AI474'));
  assert.deepEqual(h.says(), unsaved);
  for (const leave of ['tsBack', h.step(1), h.step(3)]) {
    await h.press(leave);
    assert.deepEqual([h.says(), h.panel()], [FIRST, 4]);
  }
  h.side('F', 'tsSideTop').click();
  assert.deepEqual([h.says(), h.side('M', 'tsSideTop').checked], [FIRST, true]);
  const leaves = new h.w.Event('beforeunload', { cancelable: true });
  h.w.dispatchEvent(leaves);
  assert.equal(leaves.defaultPrevented, true);

  // It need not wait for the numbers.
  await h.press('tsNext');
  assert.deepEqual([h.says()[0], h.d.querySelector('[data-panel="4"]').inert], [say('Saving…', 'جارٍ الحفظ…'), true]);
  await h.told('the names are saved');
  assert.deepEqual([h.says(), h.bar(), h.panel(), h.old(), h.d.querySelectorAll('#tsPeople [data-changed]').length], [SAVED_NAMES, [BACK, GENERATE], 4, true, 0]);
  await h.told('the men after the names');
  assert.deepEqual([h.says(), h.old(), h.steps()[3], h.waiting.length], [SAVED_NAMES, false, ['now', ALL_NAMED, 'ok'], 0]);
  assert.deepEqual(h.given().slice(1).map(one => one[3]), [COVERS, COVERS, COVERS]);

  // What was counted before the save is what is saved now.
  const seen = await people(t);
  for (const code of ['AI331', 'AI472', 'AI474']) await seen.name(code, 'badr');
  await seen.pass(400);
  await seen.told('Badr for all');
  assert.deepEqual([seen.says(), seen.steps()[3][1]], [unsaved, ALL_NAMED]);
  await seen.press('tsNext');
  await seen.told('the names are saved');
  assert.deepEqual([seen.old(), seen.steps()[3][1], seen.says()], [false, ALL_NAMED, SAVED_NAMES]);
  await seen.told('the men after the names');
  assert.equal(seen.waiting.length, 0);

  // More than four courses are not all named.
  const many = await people(t, 'the men with teachers', answer => {
    const { courses } = answer.teachers, one = courses.find(each => each.course_code === 'AI472');
    for (const code of ['AI401', 'AI402', 'AI403', 'AI404']) courses.push({ ...copy(one), course_code: code, course: `${code}::MORE` });
  });
  for (const code of ['AI401', 'AI402', 'AI403', 'AI404']) await many.name(code, 'badr');
  assert.deepEqual(many.says(), NAMES(say('AI401, AI402, AI403, AI404', 'AI401، AI402، AI403، AI404')));
  await many.name('AI331', 'badr');
  assert.deepEqual(many.says(), NAMES(say('AI331, AI401, AI402 and 2 more', 'AI331، AI401، AI402 و2 أخرى')));
});

test('names that somebody else has saved meanwhile are not replaced: the change stands on the new list', async t => {
  const theirs = [`${DR.dalal} ${INACTIVE}`, `${DR.badr} 2`, `${DR.carim} 2`];
  const saved = async h => {
    assert.deepEqual([h.says(), h.bar(), h.given()[1][2]], [OTHER_NAMES, [BACK, UNDO, SAVE], theirs]);
    await h.press('tsNext');
    await h.told('both names are saved');
    await h.told('the men after both names');
    assert.deepEqual([h.says(), h.given()[1], h.waiting.length], [SAVED_NAMES, ['AI331', '4', theirs, COVERS], 0]);
  };
  // Seen in the save: it was refused.
  const h = await people(t, 'the men after the names');
  await h.press(h.dropper('AI331', 'amal'));
  await h.press('tsNext');
  await h.told('the names are others');
  assert.deepEqual([h.says(), h.old(), h.given()[1][2]], [OTHER_NAMES, true, [theirs[0], theirs[1], DR.carim]], 'the name is known, and the rest is being counted');
  await h.told('Amal off the other names');
  await saved(h);

  // Seen in the numbers, before anything was saved.
  const asked = await people(t, 'the men after the names');
  await asked.press(asked.dropper('AI331', 'amal'));
  await asked.pass(400);
  const now = TOLD.answers['the men after another name'].answer.teachers;
  await asked.told('Amal off AI331', answer => { answer.teachers = now; });
  assert.deepEqual([asked.says(), asked.old()], [OTHER_NAMES, true]);
  await asked.told('Amal off the other names');
  await saved(asked);

  // Where nothing is being changed there is nothing to say.
  const calm = await people(t, 'the men after the names');
  calm.w.dispatchEvent(Object.assign(new calm.w.Event('pageshow'), { persisted: true }));
  await calm.told('the men after another name');
  assert.deepEqual([calm.says(), calm.given()[1][2].at(-1)], [['', ''], `${DR.carim} 1`]);

  // Two who have the same in mind are in nobody's way.
  const same = await people(t, 'the men after another name');
  await same.press(same.dropper('AI331', 'amal'));
  await same.pass(400);
  await same.told('Amal off the other names', answer => { answer.teachers = copy(TOLD.answers['the men after both names'].answer.teachers); });
  await same.told('the men after both names');
  assert.deepEqual([same.says(), same.bar(), same.given()[1][2]], [SAVED_NAMES, [BACK, GENERATE], theirs]);
});

test('names that are not saved stay, with the reason', async t => {
  const named = async () => {
    const h = await people(t);
    for (const code of ['AI331', 'AI472', 'AI474']) await h.name(code, 'badr');
    await h.press('tsNext');
    return h;
  };
  const kept = (h, why) => assert.deepEqual([h.says(), h.bar(), h.given()[1][2].length, h.panel()], [NOT_NAMED(why), [BACK, UNDO, SAVE], 3, 4]);
  const no = TOLD.answers['who may only look saves'].answer, refused = await named();
  await refused.refused('the names are saved', 403, no);
  kept(refused, no.error.message);
  await refused.told('Badr for all');
  kept(refused, no.error.message);
  const unheard = await named();
  await unheard.refused('the names are saved', 503, { ok: false, error: { code: 'AUDIT_UNAVAILABLE', message: 'The audit log could not be written.' } });
  kept(unheard, say('The change could not be recorded in the audit log. Try again.', 'تعذّر تسجيل التغيير في سجل التدقيق. حاول مرة أخرى.'));

  // The answer of a save is lost: the new numbers say that it was saved.
  const lost = await named();
  await lost.lost('the names are saved');
  kept(lost, NO_ANSWER);
  const onFile = TOLD.answers['the men after the names'].answer.teachers;
  await lost.told('Badr for all', answer => { answer.teachers = onFile; });
  assert.deepEqual([lost.says(), lost.bar()], [SAVED_NAMES, [BACK, GENERATE]]);
  await lost.told('the men after the names');
  assert.deepEqual([lost.steps()[3][1], lost.waiting.length], [ALL_NAMED, 0]);

  // They do not come either: saved once more, it turns out to be saved.
  const again = await named();
  await again.lost('the names are saved');
  await again.lost('Badr for all');
  assert.equal(again.says()[1], 'warning');
  await again.press('tsNext');
  await again.refused('the names are saved', 409, { ok: false, error: { code: 'STALE', message: 'Somebody else has changed these teachers meanwhile. Nothing was saved.', details: { lists: TOLD.answers['the names are saved'].answer.lists } } });
  assert.deepEqual([again.says(), again.bar()], [SAVED_NAMES, [BACK, GENERATE]]);
  await again.told('the men after the names');
  assert.deepEqual([again.says(), again.old()], [SAVED_NAMES, false]);
});

test('when the teachers to choose from do not come, the list says why and asks again', async t => {
  const h = await men(t, 4, 'the men with teachers');
  const reading = say('Reading the teachers…', 'جارٍ قراءة المدرسين…');
  await h.press(h.opener('AI331'));
  assert.deepEqual([h.offered(), h.nobody(), inSight(h.d.querySelector('[data-teachers-retry]'))], [[], reading, false]);
  await h.lost('everybody');
  const again = () => h.d.querySelector('[data-teachers-retry]');
  assert.deepEqual([h.nobody(), plain(again().textContent), inSight(again()), h.says()], [NO_ANSWER, AGAIN, true, ['', '']]);
  await h.press(h.opener('AI331'));
  await h.press(h.dropper('AI331', 'amal'));
  assert.equal(h.waiting.length, 0, 'not by itself');
  await h.press('tsUndo');
  await h.pass(400);
  await h.told('the men with teachers');
  await h.pass(5000);
  assert.equal(h.waiting.length, 0);
  // Opened again it is asked for, and with the button.
  await h.press(h.opener('AI472'));
  await h.refused('everybody', 500, { ok: false });
  assert.equal(h.nobody(), say('The server answered with error 500. Try again.', 'ردّ الخادم بالخطأ 500. حاول مرة أخرى.'));
  await h.press(again());
  assert.deepEqual([h.nobody(), inSight(again()), h.on(h.find())], [reading, false, true]);
  await h.told('everybody');
  assert.deepEqual([h.offered().length, h.nobody(), h.asked.length], [4, '', 5]);

  // A head sees the limits of their own staff only.
  const head = await men(t, 4, 'the men with teachers', { page: 'department' });
  await head.told('everybody, for a head');
  await head.press(head.opener('AI331'));
  assert.deepEqual(head.offered(), [[DR.badr, 'AI2', ''], [DR.carim, 'CS', ''], [DR.zaki, 'Languages', '']]);
});

test('new numbers come in while somebody is being looked for: the list stays as it is', async t => {
  const h = await people(t);
  await h.name('AI331', 'badr');
  await h.pass(400);
  h.seek('dr');
  h.find().setSelectionRange(1, 1);
  const list = h.d.querySelector('#tsPick .el-options');
  list.scrollTop = 30;
  await h.told('Badr for AI331');
  assert.deepEqual([h.on(h.find()), h.find().value, h.find().selectionStart, list.scrollTop, list.isConnected, h.given()[1][3]], [true, 'dr', 1, 30, true, COVERS]);

  // A name that is being looked at keeps the keyboard, also when the rows are drawn anew.
  h.dropper('AI331', 'amal').focus();
  h.w.dispatchEvent(Object.assign(new h.w.Event('pageshow'), { persisted: true }));
  await h.told('Badr for AI331', answer => { answer.teachers.courses.find(one => one.course_code === 'AI331').given = { [WHO.amal]: 1, [WHO.badr]: 2 }; });
  assert.deepEqual([h.given()[1][2][0], h.on(h.dropper('AI331', 'amal'))], [`${DR.amal} 1`, true]);

  // So does somebody in the list whose free hours are others by now.
  await h.press('tsUndo');
  await h.pass(400);
  await h.told('the men with teachers');
  await h.press(h.opener('AI472'));
  h.adder('amal').focus();
  h.w.dispatchEvent(Object.assign(new h.w.Event('pageshow'), { persisted: true }));
  await h.told('the men with teachers', answer => { answer.teachers.people[0].hours = 4; });
  assert.deepEqual([h.offered()[0][2], h.on(h.adder('amal'))], [say('4 h free', '4 ساعات متاحة'), true]);

  // Other courses, other rows: a list under a row that is gone closes.
  await h.press(h.opener('AI331'));
  h.w.dispatchEvent(Object.assign(new h.w.Event('pageshow'), { persisted: true }));
  await h.told('the men with teachers', answer => { answer.teachers.courses = answer.teachers.courses.filter(one => one.course_code !== 'AI331'); });
  assert.deepEqual([h.given().map(([code]) => code), h.find()], [['AI3', 'AI472', 'AI474'], null]);
});

test('the other side has its own teachers, and who may not see them is told', async t => {
  const h = await people(t);
  await h.press(h.opener('AI331'));
  h.side('F', 'tsSideTop').click();
  await settle();
  assert.deepEqual([h.wait(), h.find()], [[true, COUNTING, false], null]);
  await h.told('the women');
  assert.deepEqual([h.given().slice(1), h.weeks(), h.waiting.length], [[['AI331', '2', [], '2'], ['AI471', '1', [], '1']], [], 0], 'everybody is known already');

  const hidden = await men(t, 3, 'the men', { edit: answer => { answer.teachers = null; answer.may.teachers = false; } });
  assert.deepEqual(hidden.steps()[3], ['', '', '']);
  await hidden.press('tsNext');
  assert.deepEqual([hidden.panel(), inSight(hidden.$('tsNotSeen')), inSight(hidden.$('tsGiving')), hidden.bar(), hidden.waiting.length], [4, true, false, [BACK, GENERATE], 0]);

  // Who may name them and make no timetable has "Save", and nothing to go on to.
  const part = await people(t, 'the men with teachers', answer => { answer.may.timetable = false; });
  assert.deepEqual(part.bar(), [BACK]);
  await part.press(part.dropper('AI331', 'amal'));
  assert.deepEqual(part.bar(), [BACK, UNDO, SAVE]);
  await part.press('tsUndo');
  assert.deepEqual([part.bar(), part.on(part.$('tsBack'))], [[BACK], true]);
});

test('when the numbers do not come, the page says why and asks again', async t => {
  const h = await open(t, `${MEN}&step=3`);
  await h.refused('the men', 500, { ok: false });
  const failed = say('The server answered with error 500. Try again.', 'ردّ الخادم بالخطأ 500. حاول مرة أخرى.');
  assert.deepEqual([h.wait(), h.says()], [[true, failed, true], ['', '']]);
  await h.press('tsNext');
  await h.told('the men');
  assert.deepEqual([h.wait(), h.rows().length], [[false, '', false], 5]);

  // On the first step they are not missed yet.
  const first = await open(t, `${MEN}&step=1`);
  await first.refused('the men', 500, { ok: false });
  assert.deepEqual([first.says(), first.bar(), first.wait()], [['', ''], [NEXT], [false, '', false]]);
  await first.press('tsNext');
  assert.deepEqual([first.panel(), first.wait(), first.bar()], [2, [true, failed, true], [BACK, AGAIN]]);
  await first.press('tsNext');
  await first.told('the men');
  assert.deepEqual([first.panel(), first.bar()], [2, [BACK, NEXT]]);

  // Too many questions: it waits as long as the server says, and asks by itself.
  h.side('F', 'tsSideTop').click();
  await settle();
  await h.refused('the women', 429, { error: 'Rate limit exceeded. Please try again later.' }, { 'Retry-After': '30' });
  assert.deepEqual(h.wait(), [true, COUNTING, false]);
  await h.pass(29999);
  assert.equal(h.waiting.length, 0);
  await h.pass(1);
  await h.told('the women');
  assert.deepEqual(h.wait(), [false, '', false]);

  // With numbers on the page the reason stands in the bar.
  const again = await men(t, 2);
  await again.add('AI', 'AI3', 'AI472');
  await again.pass(400);
  await again.lost('a course in AI3');
  assert.deepEqual([again.says(), again.stands('AI', 'AI3')[2], again.bar()], [[NO_ANSWER, 'warning'], '', [BACK, UNDO, SAVE_NEXT]]);
  await again.add('AI', 'AI3', 'AI474');
  assert.deepEqual(again.says()[1], 'warning', 'until the next numbers');
  await again.pass(400);
  await again.told('two courses in AI3');
  assert.deepEqual(again.says(), UNSAVED);
});

test('who may only look finds nothing to change', async t => {
  const h = await open(t, `${MEN}&step=2`);
  await h.told('for who may only look');
  const only = of => [...of.d.querySelectorAll('#tsPlans .ts-only')].map(one => [plain(one.textContent), plain(one.parentElement.querySelector(':scope > h3')?.textContent ?? '')]);
  const view = say('You can view this list. Your roles do not include changing it.', 'يمكنك عرض هذه القائمة، ولا تشمل أدوارك تعديلها.');
  assert.deepEqual(only(h), [[view, '']], 'said once for all lists');
  assert.deepEqual([h.d.querySelectorAll('#tsPlans button:not(.ux-info)').length, h.stands('AI', 'AI1')[1].length, h.bar()], [0, 2, [BACK, NEXT]]);
  await h.press('tsNext');
  assert.deepEqual([h.d.querySelectorAll('#tsLimits input').length, inSight(h.$('tsLimitsOnly')), h.bar()], [0, true, [BACK, NEXT]]);
  assert.deepEqual([h.row('AI331').slice(4, 6), h.row('AI472').slice(4, 6)], [['12', '4'], ['40', '1']]);
  const rule = code => h.$('tsLimits').querySelector(`tr[data-code="${code}"] [data-rule]`).dataset.rule;
  assert.deepEqual([rule('AI331'), rule('AI472')], ['false', 'true']);

  await h.press('tsNext');
  assert.deepEqual([h.panel(), h.d.querySelectorAll('#tsPeople button:not(.ux-info)').length, inSight(h.$('tsNamesOnly')), h.bar(), h.waiting.length], [4, 0, true, [BACK], 0]);
  assert.deepEqual(h.given().slice(0, 2), [['AI3', '1', NONE, ''], ['AI331', '4', [`${DR.dalal} ${INACTIVE}`, `${DR.badr} 2`, `${DR.carim} 2`], COVERS]]);

  // Somebody who can change one of two lists is told so at the name of the other.
  const other = await open(t, `${MEN}&step=2`);
  await other.told('the men', answer => { answer.may.electives.AI2 = []; });
  assert.deepEqual(only(other), [[view, say('Programme AI2', 'برنامج AI2')]]);
  assert.deepEqual(['AI', 'AI2'].map(one => other.d.querySelectorAll(`[data-board="${one}"] [data-elective-open]`).length > 0), [true, false]);

  // Who may save limits and change no electives.
  const part = await open(t, `${MEN}&step=3`);
  await part.told('the men', answer => {
    answer.sections.find(one => one.course_code === 'AI471').limit_programmes = [];
    answer.sections.find(one => one.course_code === 'AI3').no_course = 'invalid_mapping';
  });
  assert.deepEqual([part.bar(), inSight(part.$('tsLimitsOnly'))], [[BACK, NEXT], false]);
  assert.deepEqual([part.fields('AI471').length, part.row('AI471')[4]], [0, '40'], 'of a course in no plan there is no limit to save');
  const unusable = part.$('tsLimits').querySelector('tr[data-code="AI3"] .ts-together');
  assert.deepEqual([plain(unusable.textContent), unusable.querySelector('button')], [say('The chosen courses cannot be used', 'لا يمكن استخدام المقررات المختارة'), null]);
});

test('the end is the window that generates the timetable, filled in', async t => {
  const h = await people(t, 'the men');
  assert.deepEqual(h.bar(), [BACK, GENERATE]);
  h.$('tsNext').focus();
  await h.press('tsNext');
  const box = () => h.d.querySelector('.dlg-backdrop');
  const sum = () => Object.fromEntries([...box().querySelectorAll('.ts-sum > div')].map(one => [...one.children].map(cell => plain(cell.textContent))));
  assert.equal(plain(box().querySelector('.dlg-title').textContent), say('Generate the timetable', 'توليد الجدول'));
  assert.deepEqual(sum(), {
    [say('Term', 'الفصل الدراسي')]: say('1448 Term 1', '1448 الفصل 1'), [say('Section', 'الشطر')]: say('Male (M)', 'طلاب (M)'), [say('Programmes', 'البرامج')]: 'AI, AI2',
    [say('Sections', 'الشعب')]: '8', [say('Students without an elective course', 'طلاب بلا مقرر اختياري')]: '40', [say('Sections of your courses without a teacher', 'شعب مقرراتكم بلا مدرس')]: '4',
  });
  await h.press(box().querySelector('.btn-cancel'));
  await h.pass(500);
  assert.deepEqual([box(), h.went, h.on(h.$('tsNext'))], [null, [], true]);
  await h.press('tsNext');
  await h.press(box().querySelector('.btn-confirm'));
  await h.pass(500);
  assert.deepEqual(h.went, ['/timetable-workspace/?generate=1&year=1448&term=1&section=M&programs=AI%2CAI2']);

  // Its numbers are the newest: pressed while they are on their way, it waits for them.
  const soon = await open(t, `${MEN}&step=4`);
  await soon.press('tsNext');
  for (const other of ['tsNext', 'tsBack', soon.step(1)]) await soon.press(other);
  assert.deepEqual([soon.d.querySelector('.dlg-backdrop'), soon.says()[0], soon.panel()], [null, COUNTING, 4]);
  await soon.told('the men after the names', answer => { answer.without_elective = 0; });
  assert.equal(soon.d.querySelectorAll('.dlg-backdrop').length, 1);
  assert.equal(soon.d.querySelectorAll('.ts-sum > div').length, 4, 'nobody is without a course, and no section without a teacher: nothing to say');
  const never = await open(t, `${MEN}&step=4`);
  await never.press('tsNext');
  await never.lost('the men');
  assert.deepEqual([never.d.querySelector('.dlg-backdrop'), never.wait()], [null, [true, NO_ANSWER, true]]);
});

test('the browser\'s Back and Forward go through the steps and the sides', async t => {
  const h = await men(t, 1);
  await h.press('tsNext');
  await h.press('tsNext');
  await h.goes(-1);
  assert.deepEqual([h.panel(), h.on(h.title(2)), h.asked.length], [2, true, 1]);
  await h.goes(1);
  assert.equal(h.panel(), 3);
  h.side('F', 'tsSideTop').click();
  await settle();
  await h.told('the women');
  await h.goes(-1);
  assert.deepEqual([h.panel(), h.chosen()[1], h.side('M', 'tsSideTop').checked, h.wait()], [2, 'M', true, [true, COUNTING, false]]);
  await h.told('the men');
  assert.deepEqual(h.stands('AI', 'AI3')[2], NONE);

  // Back from another page, the browser may show this one as it was left: its numbers are asked for anew.
  const shown = persisted => { h.w.dispatchEvent(Object.assign(new h.w.Event('pageshow'), { persisted })); };
  shown(false);
  assert.equal(h.waiting.length, 0);
  shown(true);
  assert.deepEqual([h.waiting.length, h.wait()[0]], [1, false]);
  await h.told('the men after the list');
  assert.equal(h.stands('AI', 'AI3')[2], COVERED);
});

test('where nobody needs a course, or a plan has no electives, the page says so', async t => {
  const h = await open(t, '?year=1448&term=1&section=F&department=AIDS&programs=AI2&step=2');
  await h.told('the women of AI2');
  assert.deepEqual(h.steps().slice(1), [['now', say('None needed', 'غير مطلوبة'), 'ok'], ['done', say('0 sections', '0 شعبة'), 'ok'], ['', NAMELESS(3), 'warning']]);
  // It is said where the electives are put aside, which can still be read.
  const aside = [...h.d.querySelectorAll('#tsPlans details')];
  assert.deepEqual(aside.map(one => plain(one.querySelector('summary').textContent)), [say('No student needs an elective in this term.', 'لا يحتاج أي طالب إلى مقرر اختياري في هذا الفصل.')]);
  assert.ok(aside[0].querySelector('[data-elective]'));
  assert.ok(h.d.querySelector('.ts-plan-head > h3').classList.contains('visually-hidden'), 'one programme needs no heading');
  await h.press('tsNext');
  assert.deepEqual([inSight(h.$('tsLimits')), inSight(h.$('tsNobody')), inSight(h.$('tsOff'))], [false, true, false]);
  // The other programmes of the department go by the same lists of teachers.
  await h.press('tsNext');
  const parts = of => ['tsGiven', 'tsNoneOurs', 'tsOutside', 'tsTheirs', 'tsHours', 'tsOff'].filter(id => inSight(of.$(id)));
  assert.deepEqual([h.panel(), parts(h), h.given()], [4, ['tsGiven', 'tsOutside', 'tsHours'], [['AI331', '2', [], '2'], ['AI471', '1', [], '1']]]);
  assert.match(plain(h.course('AI331').children[1].textContent), /AI\/DS\/DS2 2$/);
  const idle = await open(t, '?year=1448&term=1&section=F&department=AIDS&programs=AI2&step=4');
  await idle.told('the women of AI2', answer => { answer.teachers = { courses: [], people: [] }; });
  assert.deepEqual([idle.steps()[3], parts(idle)], [['now', say('None needed', 'لا حاجة إلى مدرسين'), 'ok'], ['tsNoneOurs']]);

  // A programme that needs something stands before one that needs nothing.
  const one = await open(t, `${MEN}&step=2`);
  await one.told('the men', answer => { answer.programmes[0].needs = {}; });
  assert.deepEqual([...one.d.querySelectorAll('.ts-plan-head > h3 > bdi')].map(each => each.textContent), ['AI2', 'AI']);

  const bare = await open(t, `${MEN}&step=2`);
  await bare.told('the men', answer => { answer.programmes.forEach(one => { one.lists.slots = []; one.needs = {}; }); });
  assert.equal(bare.text('tsPlans'), say('The plans of these programmes have no electives.', 'لا مقررات اختيارية في خطط هذه البرامج.'));
});
