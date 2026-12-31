'use strict';
/* Avoiding late classes in the split view's Generate form: the same tick as in the main page's
   window, with the same words behind its sign, in English and Arabic; what is sent; that it is
   out of reach with the new engine, and that engine's refusal. The main page's window:
   timetable-generate-times. How many are left after a run: timetable-outcomes. The sign itself:
   ux-info. The server's side: tests/test_timetable_late_classes.py. */
const assert = require('node:assert/strict');
const { test } = require('node:test');
const classic = require('./timetable-classic-harness.cjs');
const split = require('./split-page-harness.cjs');
const { refusal } = require('./split-page-server.cjs');

const REFUSED = 'The new scheduler engine cannot avoid late classes: use the current generator.';
const plain = node => node.textContent.replace(/\s+/g, ' ').trim();

/* The split page with its Generate form open, for a programme. */
async function form(t, language) {
  const h = await split.open(language);
  t.after(() => { h.w.close(); assert.deepEqual(h.errors, []); });
  await h.click('#twsGenerate');
  h.$('#twsGenProgram').value = 'AI';
  return Object.assign(h, {
    tick: () => h.$('#twsGenAvoidLate'),
    generate: async answer => {
      h.on(/\/generate-workspace\/$/, answer);
      await h.window('primary');
      return h.sent.filter(([url]) => /generate-workspace/.test(url)).at(-1)[1];
    },
  });
}

for (const language of ['en', 'ar']) {
  test(`the split view has the tick of the main page, word for word (${language})`, async t => {
    const h = await form(t, language);
    const main = await classic.open(language);
    t.after(() => main.w.close());
    const mine = { tick: h.tick(), name: h.tick().closest('label'), sign: h.$('.tws-gen-wish .ux-info'), words: h.$('#twsGenAvoidLateMeans') };
    const theirs = { tick: main.$('#twGenAvoidLate'), name: main.$('#twGenAvoidLateName'), sign: main.$('.gen-wish .ux-info'), words: main.$('#twGenAvoidLateMeans') };
    assert.deepEqual([mine.tick.checked, theirs.tick.checked], [false, false]);
    assert.deepEqual([plain(mine.name), plain(mine.words)], [plain(theirs.name), plain(theirs.words)]);
    assert.equal(mine.sign.getAttribute('aria-label'), theirs.sign.getAttribute('aria-label'));
    for (const { tick, sign, words } of [mine, theirs]) {
      assert.deepEqual([words.hidden, tick.getAttribute('aria-describedby'), sign.getAttribute('aria-describedby')], [true, words.id, words.id]);
    }
    if (language === 'ar') assert.deepEqual([split.english(h), split.english(main)], [[], []]);
  });

  test(`the server’s refusal is said in the form, which keeps the tick (${language})`, async t => {
    const h = await form(t, language);
    await h.click(h.tick());
    const body = await h.generate(refusal(REFUSED, 400, 'LATE_CLASSES_NEED_CLASSIC'));
    assert.equal(body.avoid_late_classes, true);
    const words = language === 'ar' ? 'لا يتجنّب المحرك الجديد الأوقات المتأخرة: استخدم المولّد الحالي.' : REFUSED;
    assert.ok(plain(h.$('#twsGenStatus')).includes(words), plain(h.$('#twsGenStatus')));
    assert.equal(h.tick().checked, true);
    if (language === 'ar') assert.deepEqual(split.english(h), []);
  });
}

test('with the new engine the tick is off and out of reach, and free again without it', async t => {
  const h = await form(t, 'en');
  const engine = async name => {
    h.$('#twsGenEngine').value = name;
    h.$('#twsGenEngine').dispatchEvent(new h.w.Event('change', { bubbles: true }));
    return [h.tick().disabled, h.tick().checked];
  };
  await h.click(h.tick());
  assert.deepEqual(await engine('scheduler'), [true, false]);
  const body = await h.generate(refusal('stop here', 400, 'STOP'));
  assert.deepEqual([body.engine, 'avoid_late_classes' in body], ['scheduler', false]);
  assert.deepEqual(await engine('classic'), [false, false]);
});

test('the split view asks for it only when the tick is set, and every form starts without it', async t => {
  const h = await form(t, 'en');
  assert.ok(!('avoid_late_classes' in await h.generate(refusal('stop here', 400, 'STOP'))));
  await h.click(h.tick());
  assert.equal((await h.generate(refusal('stop here', 400, 'STOP'))).avoid_late_classes, true);
  h.w.closeModal();
  await h.click('#twsGenerate');
  assert.equal(h.tick().checked, false);
});
