'use strict';
/* The classic timetable workspace on the Arabic page: no English is left on any screen but
   names, codes and a program error's own words. What the check asks for is said in
   timetable-split-boards-arabic; both workspace pages say the server's texts with the
   words of timetable-said.js. Of both pages, too: no number stands before what it counts. */
const assert = require('./page-assert.cjs');
const fs = require('node:fs');
const path = require('node:path');
const { test } = require('node:test');
const { inArabic, open, run, SCREENS, walk } = require('./timetable-classic-harness.cjs');
const { english, shown } = require('./split-page-harness.cjs');
const { BLOCKED_RUN, FULL } = require('./split-page-server.cjs');

const sent = {};
for (const group of Object.keys(SCREENS)) {
  test(`no English is left: ${group}`, async () => {
    const page = await inArabic(group);
    sent[group] = page.sent;
    assert.deepEqual(page.faults, []);
  });
}

test('the English page has the same screens in English and sends the same', async () => {
  for (const group of Object.keys(SCREENS)) {
    const screens = [];
    const page = await walk('en', group, (h, name) => screens.push([name, english(h).length, shown(h).filter(([, , text]) => /[\u0600-\u06FF]/.test(text)).map(([, , text]) => text)]));
    if (group.startsWith('windows')) assert.ok(page.sent.length > 1, group);
    assert.deepEqual(sent[group] ?? (await inArabic(group)).sent, page.sent, group);
    // The check of the Arabic page finds English on each of these, and nothing is Arabic there.
    for (const [name, found, arabic] of screens) assert.deepEqual([found > 100, arabic], [true, []], `${group}, ${name}`);
  }
});

const ENGLISH = {
  issues: ['CS163 · 14 students · best 3', 'ENG102 × CS112 · 3 students'],
  table: [['Strategy', 'Tier-A', 'Unresolved', 'Clashes', 'Gaps', 'Quality'], ['compact', 'morning', 'balanced', 'load_balanced', 'optimal', 'hybrid', 'adaptive ★']],
  result: ['Run seed: 7', 'Total working days: 42 → 40', 'Time93s', 'Candidate Comparison (3 strategies)', 'Final Score (adaptive + local search)', 'Penalty: 10,740', 'student day overload: 5,250', 'room change: 12', 'Reserve Pressure', 'AI124::AI_PROGRAMMING_S1 100%'],
  publish: ['Board “Term 2”: 2 blocking clashes.', 'Board “Term 2”: 1 meeting on blocked times (SUN 09:00, THU 16:00).', 'Board “Term 2”: 1 room double-booked.', 'Board “Term 2”: 1 meeting without a room.',
    'CS163: 1 of 3 sections not placed (term 2).', 'CS163 S1: 1 of 2 meetings placed.', 'meeting pattern not allowed (English section requires a complete weekly pattern).',
    'Board “Term 2”: 3 warnings.', '1 cross-board overlap shared by 20 or more students.'],
  tabs: ['40 + 3 students · 12 meetings · 5 issues block publishing · 5 sections to place', '25 students · 3 meetings · 1 issue blocks publishing'],
};
const tabsSay = h => [...h.d.querySelectorAll('#twBoardTabs [data-board-id]')].map(one => [one.title, one.getAttribute('aria-label')]);
test('the English page says what it said before', async () => {
  const h = await open('en');
  const all = (selector, within = h.d) => [...within.querySelectorAll(selector)].map(one => one.textContent.trim());
  assert.deepEqual(all('#twBoardTabs [data-board-id] > bdi'), ['Term 2', 'Term 4']);
  assert.deepEqual(tabsSay(h), ENGLISH.tabs.map((said, i) => [said, `Term ${i ? 4 : 2}: ${said.replaceAll(' · ', ', ')}`]));
  assert.deepEqual(all('.tw-issue-subject').slice(0, 2), ENGLISH.issues);
  await run(h, 'full', FULL);
  const table = h.said().querySelector('table');
  assert.deepEqual([all('th', table), all('tbody tr td:first-child', table)], ENGLISH.table);
  for (const part of ENGLISH.result) assert.ok(h.said().textContent.replace(/\s+/g, ' ').includes(part), part);
  await h.leave();
  await h.click('#twPublish');
  for (const part of ENGLISH.publish) assert.ok(h.said().textContent.includes(part), part);
  assert.equal(h.$('#twPublishLabel').textContent, 'Publish · 9 blockers');
  h.w.close();
});

/* A text as it reads: what is set apart, by <bdi> or by marks, stands between ‹ and ›. */
const reads = said => {
  const copy = said.cloneNode?.(true);
  [...copy?.querySelectorAll('bdi') ?? []].reverse().forEach(one => one.replaceWith(`‹${one.textContent}›`));
  return (copy ? copy.textContent : said).replace(/\u2066/g, '‹').replace(/\u2069/g, '›').replace(/\s+/g, ' ').trim();
};

test('word for word, where the check above cannot tell: each name and count in its own place', async () => {
  const h = await open('ar');
  const all = (selector, within = h.d) => [...within.querySelectorAll(selector)].map(reads);
  assert.deepEqual(all('#twBoardTabs [data-board-id] .tw-tab-name, #twBoardTabs [data-board-id] > bdi').slice(0, 2), ['المستوى 2', 'المستوى 4']);
  assert.deepEqual(tabsSay(h).map(one => one.map(reads)), [['الطلاب: ‹40 + 3› · اللقاءات: 12 · موانع النشر: 5 · شعب لم توضع: 5', 'المستوى 2: الطلاب: ‹40 + 3›، اللقاءات: 12، موانع النشر: 5، شعب لم توضع: 5'],
    ['الطلاب: ‹25› · اللقاءات: 3 · موانع النشر: 1', 'المستوى 4: الطلاب: ‹25›، اللقاءات: 3، موانع النشر: 1']]);

  // The issue list: a line that begins with a code still runs from right to left.
  await h.click('#twRightTabs [data-tab="issues"], [data-panel-tab="issues"], #twTabIssues');
  const issues = all('.tw-issue-subject');
  for (const line of ['‹‹CS163› · 14 طالباً · الأفضل 3›', '‹‹ENG102› × ‹CS112› · 3 طلاب›']) assert.ok(issues.includes(line), `${line}\n${issues.join('\n')}`);

  await run(h, 'full', FULL);
  const table = h.said().querySelector('table');
  assert.deepEqual(all('th', table), ['الطريقة', 'الخطر A', 'غير محلول', 'تعارض', 'فراغ', 'الجودة']);
  assert.deepEqual(all('tbody tr td:first-child', table), ['مضغوط', 'صباحي', 'متوازن', 'موزون الأعباء', 'الحل الأمثل', 'مختلط', 'تكيّفي ★']);
  const said = reads(h.said());
  for (const part of ['93 ث', 'مجموع أيام العمل: 42 ← 40', 'مقاعد المقررات المرنة غير المعينة: 20 ← 18', 'أوقات أقل تفضيلاً: 2,000', '‹AI124 S1› 100%']) assert.ok(said.includes(part), `${part}\n${said}`);
  assert.doesNotMatch(said, /→/);
  await h.leave();

  await run(h, 'current', BLOCKED_RUN);
  assert.doesNotMatch(reads(h.said()), /→/);
  await h.leave();

  // The publish check, whose counts stand after their words, and the board of a suggested move.
  await h.click('#twPublish');
  const checked = all('li', h.said());
  assert.deepEqual([...checked.slice(2, 8), ...checked.slice(9, 11)], ['اللوحة «المستوى 2»، التعارضات المانعة: 2.', 'اللوحة «المستوى 2»، لقاءات في أوقات محجوبة: 1 (الأحد ‹09:00›، الخميس ‹16:00›).',
    'اللوحة «المستوى 2»، قاعات محجوزة مرتين: 1.', 'اللوحة «المستوى 2»، لقاءات بلا قاعة: 1.', '‹CS163›، شعب لم توضع: 1 من 3 (المستوى 2).', '‹CS163 S1›، لقاءاتها الموضوعة: 1 من 2.',
    'اللوحة «المستوى 2»، التحذيرات: 3.', 'تداخلات بين اللوحات، يشترك في كل منها 20 طالباً أو أكثر: 1.']);
  // (Such a number stays on the line of its word.)
  assert.ok(h.said().textContent.includes('أو أكثر:\u00a01.'));
  assert.equal(h.$('#twPublishLabel').textContent, 'نشر · الموانع: 9');
  await h.leave();
  await h.click('#twSuggestMoves');
  assert.ok(all('.ux-choice-desc', h.said())[0].endsWith('· ‹المستوى 2›'), all('.ux-choice-desc', h.said())[0]);
  await h.leave();

  // Students without a programme, in the reason of a lane.
  await h.click('#twGroupBy input[value="programme"]');
  await h.pick(20);
  assert.ok(reads(h.$('.tw-sel-lane:last-of-type')).includes('معظم طلابها من بلا برنامج'), reads(h.$('.tw-sel-lane:last-of-type')));

  // A board somebody named keeps its name.
  assert.equal(h.w.TimetableSaid.boardName('Evening (M)'), 'Evening (M)');
  h.w.close();
});

test('a name in one language runs its own way in the title, one in both languages as the page', async () => {
  const h = await open('ar');
  const way = h.own(`name => { TW.scenario.name = name; nameScenarioOptions(); return $('twScenario').selectedOptions[0].dir; }`);
  assert.deepEqual(['Term two', 'المستوى الثاني', 'AI رجال', '1448'].map(name => way(name)), ['auto', 'auto', '', 'auto']);
  h.w.close();
});

test('the card of a run says the stage and the failure in Arabic, and a program error in its own words', async () => {
  const job = { job_id: '00000000-0000-0000-0000-000000000001', status: 'failed', last_stage_seen: 'chain' };
  for (const [language, stage, failure] of [['ar', 'نقلات متسلسلة', /^أُعيد تشغيل الخادم قبل بدء العملية/], ['en', 'chain', /^the server restarted before the job/]]) {
    const h = await open(language);
    const field = name => reads(h.$(`[data-pr8-field="${name}"]`));
    const tell = error_message => h.w.dispatchEvent(new h.w.CustomEvent('tw:planner-job', { detail: { scenarioId: 1, jobId: job.job_id, job: { ...job, error_message } } }));
    tell('the server restarted before the job could start; nothing was changed');
    assert.equal(field('last_stage_seen'), stage);
    assert.match(field('error_message'), failure);
    h.w.close();
  }
  const h = await open('ar');
  h.w.dispatchEvent(new h.w.CustomEvent('tw:planner-job', { detail: { scenarioId: 1, jobId: job.job_id, job: { ...job, error_message: 'KeyError: 17' } } }));
  assert.match(reads(h.$('[data-pr8-field="error_message"]')), /‹KeyError: 17›/);
  h.w.close();
});

/* In Arabic the word after a number changes with it (طالب واحد، طالبان، 3 طلاب، 11 طالباً): a sentence puts
   the number after its word («الطلاب: 3»), or asks pluralAr() for the form that fits. */
const COUNTED = /(?:\}(?:<\/?\w[^<>]*>)*\s*(?:\$\{[^{}]*\? ['"`])?|\+\s*['"`]\s+)((?:طالب|طلاب|لقاء|شعب|مقرر|لوح|تعارض|تداخل|تحذير|مانع|موانع|قاع|حصة|حصص|حزم|محاضر|معمل|معامل|عمود|أعمدة|ربط|روابط|مقعد|مقاعد|مجموع|نقلة|نقلات|محسوب|طلب)[\u0621-\u0652]*)/g;
const counts = source => [...source.matchAll(COUNTED)].map(({ 0: all, 1: word, index }) => {
  if (all[0] === '+') return `+ ${word}`;
  // Back to the brace it closes: pluralAr's own «{n} طلاب» has no $ before it.
  let from = index, open = 0;
  do { open += { '}': 1, '{': -1 }[source[from]] || 0; from -= 1; } while (open);
  const number = source.slice(from, index + 1);
  // (A choice of two texts is no number.)
  return number[0] === '$' && !/\? '[^']*' : '/.test(number) ? `${number} ${word}` : '';
}).filter(Boolean);
test('no number stands before the Arabic word it counts, on either page', () => {
  assert.deepEqual(counts("`${a[0].n} طالب` `<b>${n}</b>${IS_AR ? 'طلاب' : 'students'}` `${m} ${lanes ? W.more : LANGUAGE_CODE === 'ar' ? 'لوحات' : 'panes'}` n + ' لقاءات' `${IS_AR ? 'جدول' : 'Table'} ${IS_AR ? 'مجموع' : 'total'}` pluralAr(n, { few: '{n} طلاب' }) `الطلاب: ${n}`"), ['${a[0].n} طالب', '${n} طلاب', '${m} لوحات', '+ لقاءات']);
  const root = path.join(__dirname, '../..');
  const scripts = new Set(['timetable_workspace', 'timetable_workspace_split'].flatMap(page =>
    [...fs.readFileSync(path.join(root, `core/templates/core/${page}.html`), 'utf8').matchAll(/{% static '(js\/[\w-]+\.js)' %}/g)].map(([, script]) => script)));
  assert.ok(scripts.size > 15 && scripts.has('js/page-timetable-workspace-split.js') && scripts.has('js/page-timetable-workspace.js'), [...scripts].join());
  // These are limits, always the same number.
  assert.deepEqual([...scripts].flatMap(script => counts(fs.readFileSync(path.join(root, 'static', script), 'utf8'))).sort(),
    ['${p.threshold} طالباً', '${shared} طالباً', '${shown} قاعة', '${tooMany[1]} عموداً']);
});
