'use strict';
/* The timetable split view on the Arabic page (2026-12-28): no English sentence or
   label is left. Codes (a course, a section, a programme, a room), the keys of the
   keyboard and names that people or the catalogue wrote stay as they are. A time
   range, a room and a signed number are each set apart: in an Arabic line their parts
   change places otherwise. And a word fits the number before it (3 طلاب, 25 طالباً).
   This suite opens the boards and what is done on them; the side panel, the drawer,
   the windows and the optimiser are in timetable-split-panels-arabic, the repair panel
   in timetable-split-repair-arabic. Every text the server can send is in
   tests/test_timetable_split_page_arabic.py. */
const assert = require('./page-assert.cjs');
const { test } = require('node:test');
const { BOARD_SCREENS, open, walk, shown, english, miscounted, inArabic } = require('./split-page-harness.cjs');

for (const group of Object.keys(BOARD_SCREENS)) {
  test(`no English is left: ${group}`, async () => {
    assert.deepEqual((await inArabic(group)).faults, []);
  });
}

test('the same check finds English on every screen of the English page, where nothing is Arabic', async () => {
  for (const group of ['boards', 'refusals']) {
    const screens = [];
    await walk('en', group, (h, name) => screens.push([name, english(h).length, shown(h).filter(([, , text]) => /[\u0600-\u06FF]/.test(text))]));
    assert.ok(screens.length > 10, group);
    for (const [name, found, arabic] of screens) {
      assert.ok(found > 100, `${group}, ${name}: ${found}`);
      assert.deepEqual(arabic.map(([, , text]) => text), [], `${group}, ${name}`);
    }
  }
});

test('a number before the wrong form of its word is found, in one piece or in two', async () => {
  const h = await open('ar');
  assert.deepEqual(miscounted(h), []);
  const right = ['3 طلاب', '110 طلاب', '25 طالباً', '100 طالب', '0 طالب', '37 ساعة', 'الطلاب: 25', '(المستوى 2 شعب أخرى)', 'S1 طلاب', '<b>3</b> طلاب', '<span>طلاب <b>25</b> لوحات</span>', '<b>2</b> <span>الطلاب</span>'];
  const wrong = ['1 طلاب', '2 لوحات', '7 طالب', '12 طلاب', '25 طالب', '1,000 شعب', '<b>31</b> طالب', '<b>1</b><span>شعب لم توضع</span>'];
  h.d.body.insertAdjacentHTML('beforeend', [...right, ...wrong].map(line => `<p>${line}</p>`).join(''));
  assert.deepEqual(miscounted(h).sort(), ['1 طلاب', '2 لوحات', '7 طالب', '12 طلاب', '25 طالب', '1,000 شعب', '31 طالب', '1 شعب'].map(said => `the wrong form: «${said}»`).sort());
  h.w.close();
});

test('a name in one language runs its own way in the title, one in both languages as the page', async () => {
  const h = await open('ar');
  const way = h.own(`name => { S.scenarios[0].name = name; nameSplitScenario(); return $('twsScenario').selectedOptions[0].dir; }`);
  assert.deepEqual(['Term two', 'المستوى الثاني', 'AI رجال', '1448'].map(name => way(name)), ['auto', 'auto', '', 'auto']);
  h.w.close();
});

test('a sentence of the server without Arabic is shown as it came, set apart; an Arabic one as it is', async () => {
  const [OPEN, CLOSE] = [0x2066, 0x2069].map(code => String.fromCharCode(code));
  const arabic = await open('ar');
  const said = arabic.own('serverSaid');
  assert.equal(said('Board not found'), 'اللوحة غير موجودة');
  assert.equal(said('Ask the dean first'), `${OPEN}Ask the dean first${CLOSE}`);
  assert.equal(said('راجعته مع القسم'), 'راجعته مع القسم');
  assert.equal(said(''), '');
  assert.equal(said(undefined), '');
  // A word every object knows ("constructor") is no entry of the table.
  assert.equal(said('constructor'), `${OPEN}constructor${CLOSE}`);
  // Of two sentences in one, both are known or the text is shown as it came.
  assert.equal(said('duplicate normalized mapping; mapping resolves to no course'), 'ربط مكرر؛ ربط بلا مقرر');
  assert.equal(said('duplicate normalized mapping; ask the dean'), `${OPEN}duplicate normalized mapping; ask the dean${CLOSE}`);
  arabic.w.close();

  const page = await open('en');
  for (const text of ['Board not found', 'Ask the dean first', '', undefined]) assert.equal(page.own('serverSaid')(text), text);
  page.w.close();
});
