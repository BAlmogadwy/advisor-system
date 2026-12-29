'use strict';
/* The timetable split view on the Arabic page, second half: the side panel (selection,
   issues, students, capacity), the guided fix and the fix queue, the drawer, a new
   section, the optimiser and the windows. What the check asks for is said in
   timetable-split-boards-arabic. */
const assert = require('node:assert/strict');
const { test } = require('node:test');
const { PANEL_SCREENS, open, walk, shown, english, inArabic } = require('./split-page-harness.cjs');

const sent = {};
for (const group of Object.keys(PANEL_SCREENS)) {
  test(`no English is left: ${group}`, async () => {
    const page = await inArabic(group);
    sent[group] = page.sent;
    assert.deepEqual(page.faults, []);
  });
}

test('both pages send the same: what is stored stays English', async () => {
  for (const group of ['new section', 'windows that save']) {
    const screens = [];
    const page = await walk('en', group, (h, name) => screens.push([name, english(h).length, shown(h).filter(([, , text]) => /[\u0600-\u06FF]/.test(text)).length]));
    assert.ok(page.sent.length > 5, group);
    assert.deepEqual(sent[group] ?? (await inArabic(group)).sent, page.sent, group);
    // The check of the Arabic page finds English on each of these, and nothing is Arabic there.
    for (const [name, found, turned] of screens) assert.deepEqual([found > 100, turned], [true, 0], `${group}, ${name}`);
  }
});

/* A text as it reads: what is set apart, by <bdi> or by marks, stands between ‹ and ›. */
const reads = said => {
  const copy = said.cloneNode?.(true);
  copy?.querySelectorAll('bdi').forEach(one => one.replaceWith(`‹${one.textContent}›`));
  return (copy ? copy.textContent : said).replace(/\u2066/g, '‹').replace(/\u2069/g, '›').replace(/\s+/g, ' ').trim();
};

test('word for word, where the check above cannot tell: each name and count in its own place', async () => {
  const h = await open('ar');
  const all = selector => [...h.d.querySelectorAll(selector)].map(reads);
  const notice = () => reads(h.notices.splice(0).join(' + '));

  await h.click('#twsGroupByToggle [data-group-by="section"]');
  h.w.beginSlotAssist(0, 10);
  await h.rest();
  const at = (day, start) => reads(h.$(`.tws-pane .cell[data-day="${day}"][data-start="${start}"]`).dataset.slotAssistTitle);
  assert.equal(at('MON', '10:30'), 'الطلاب المتأثرون 2 | توزيع غير متوازن على الأيام | نقص في الجودة بمقدار 84. | إشارات: توزيع غير متوازن على الأيام 84، الطلاب 2');
  assert.equal(at('WED', '09:00'), 'تعارض مدرس: ‹Dr. One› | المستوى 4: ‹CS240-S1›، الأربعاء ‹09:00–10:15› | إشارات: توزيع غير متوازن على الأيام 84، المدرس');

  // The plans of a class; one that is shared and not taken yet has no counts.
  const plans = {};
  for (const id of [10, 15]) { await h.click(h.card(id)); await h.tab('selection'); plans[id] = all('#twsSelLens .value'); }
  assert.deepEqual(plans, { 10: ['‹AI2› · ‹DS2›', '‹AI2 14› · ‹DS2 2› · المجموع 16'], 15: ['مشتركة', '—'] });

  // A class without a room, and a student without a programme: in words, not with the stored mark.
  await h.w.loadAndRenderPane(0);
  assert.equal(reads(h.card(13).title), 'CS163 S1 · بلا قاعة · المقاعد: 30');
  assert.equal(reads(h.card(13).getAttribute('aria-label')), '‹CS163 S1›، الثلاثاء ‹10:30–11:45›، بلا قاعة');
  await h.click(h.card(13));
  await h.tab('selection');
  assert.ok(all('.tws-sel-field').includes('القاعةبلا قاعة'), all('.tws-sel-field').join(' | '));
  await h.tab('repair');
  assert.match(reads(h.$('.tws-repair-target')), / · بلا قاعة · ‹DISCRETE STRUCTURES›$/);
  const badges = id => [...h.card(id).querySelectorAll('.plan-badges')].map(one => [one.textContent, one.title]);
  assert.deepEqual([badges(14), badges(15), badges(19)], [[['DS2', 'DS2، بلا برنامج | للعدد الزائد']], [['مشتركة', 'مشتركة | زائدة']], []]);
  assert.equal(reads(h.$('#twsPlanLens [data-plan="UNKNOWN"]')), 'بلا برنامج');

  await h.click(h.card(19));
  await h.tab('selection');
  assert.ok(all('.tws-conflict-evidence strong').includes('‹Dr. Two› | ‹STAT103-S1›'));

  await h.click(h.card(10));
  await h.tab('selection');
  await h.click('.tws-protect-btn[data-protect="room"]');
  notice();
  await h.w.movePlacementToSlot({ placementId: 10, targetPaneIdx: 0, sourcePaneIdx: 0, day: 'WED', start: '16:00', end: '17:15' });
  assert.equal(notice(), '‹CS112 S1› محمية: قاعة محمية ‹172FB012›');
  await h.w.beginCrossBoardStudentFix({ a: 2, b: 4, board_id: 2, placement_id: 10, placement_ids: [10] });
  assert.equal(notice(), '‹CS112 S1› محمية');

  await h.tab('issues');
  assert.ok(all('.tws-issue .title').includes('‹Dr. Two› · ‹STAT103-S1›P1'));
  await h.tab('students');
  await h.click('.tws-blocker-course');
  assert.equal(reads(h.$('#twsStatusHover')), '‹CS163› | الطلاب: 10 | الطلبات العالقة: 10 | لقاءاته المضاءة على اللوحات: 2');
  assert.deepEqual([all('.tws-blocker-totals .m'), all('.tws-blocker-count')], [['17الطلاب العالقون', '18الطلبات العالقة', '3التعارضات المسجلة', '2المقررات'], ['10الطلاب', '7الطلاب']]);
  const counted = [];
  for (const tab of ['demand', 'resources']) { h.w.setBpanelTab(tab); await h.rest(); counted.push(reads(h.$('#twsBpanelMeta'))); }
  assert.deepEqual(counted, ['المقررات: 2 · اللوحات: 2', 'التعارضات: 2']);
  assert.deepEqual(all('#twsBpanelBody td:nth-child(2)'), ['‹CS163-S1›، ‹MATH105-S2›', '‹CS112-S1›، ‹MATH105-S2›']);

  h.w.toggleSidebar(true);
  await h.rest();
  assert.match(reads(h.$('.tws-sec-item[data-code="GS104"]')), /‹AI2 20› ‹DS2 15› ‹بلا برنامج 1›$/);
  await h.click('.tws-sec-item[data-code="GS104"]');
  assert.equal(reads(h.$('.tws-create-assist-summary b')), '‹GS104 S2›');
  assert.match(reads(h.$('#twsStatusHover')), /^أفضل هدف ‹GS104 S2›: اللوحة ‹A› · المستوى 2 · معمل الأحد ‹10:45› \| /);

  // What the server left out has a word of its own.
  assert.equal(h.w.createAssistLabel({}), 'المقرر');
  assert.equal(h.w.createAssistDetail({ critical_count: 2 }), 'التعارضات الحرجة: 2 | مشكلات 2');
  assert.equal(h.w.createAssistDetail({ warning_count: 1 }), 'التحذيرات: 1 | تحذيرات 1');
  h.on(/\/clean-room-assignments\/\?/, { ok: true, assignments: [{ placement_id: 14, board_id: 2 }] });
  assert.equal((await h.w.collectCleanRoomAssignments()).items[0].boardLabel, 'اللوحة 2');
  // A board somebody named keeps its name.
  assert.equal(reads(h.own('SPLIT_WEEK_WORDS').changeThere('Evening (M)')), 'هذا اللقاء على ‹Evening (M)›؛ عدّله في تلك اللوحة.');
  h.w.close();
});
