/*
 * The Timetable Graph page's script in English and Arabic, on invented data:
 * what the server writes is put in the page's words, what somebody typed is
 * not, `false` and 0 still show, and search knows both names of a node.
 */
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const { test } = require('node:test');
const { JSDOM, VirtualConsole } = require('jsdom');

const script = name => fs.readFileSync(path.join(__dirname, '../../static/js', name), 'utf8');
const settle = async () => { for (let i = 0; i < 20; i++) await new Promise(resolve => setImmediate(resolve)); };
const IDS = 'Check Database Driver ExplorerDetail ExplorerEdges ExplorerEmpty ExplorerNodes ExplorerSvg GraphCanvas GraphCollapse GraphExpand GraphFit GraphLayout GraphSearch GraphToolStatus GraphZoomIn GraphZoomOut LoadScenarios Metrics MriLink Neo4jMessage Neo4jPill NodeCounts PlanControls PlanProgram PlanReset PlanStudents PlanTerm Preview RelCounts SampleCount Samples Scenario ScenarioName ScenarioStatus Sync Term TreeSummary Uri WorkspaceLink Year'.split(' ');
const TAGS = { GraphSearch: 'input', Year: 'input', Term: 'input', PlanStudents: 'input', Scenario: 'select', PlanProgram: 'select', PlanTerm: 'select' };

const NODES = [
  { id: 'scenario:1', type: 'TTScenario', label: 'Final Term 2' },
  { id: 'plan:AI:3', type: 'TTPlanTerm', label: 'AI Term 3', detail: 'Program AI' },
  { id: 'board:7', type: 'TTBoard', label: 'Term 3', detail: 'Term 3 | AI' },
  { id: 'course:AAA100', type: 'TTCourse', label: 'AAA100', detail: 'Program Elective', meta: { Course: 'AAA100', Name: 'Program Elective' } },
  {
    id: 'section:1', type: 'TTSection', label: 'AAA111 F1', detail: 'Program Elective | SUN 08:00-09:15',
    meta: { Placement: 9, Day: 'SUN', Time: '08:00-09:15', Instructor: ['Best', 'Time'], Registered: 0, Locked: 'No' },
  },
  { id: 'course:BBB200', type: 'TTCourse', label: 'BBB200', detail: 'Best' },
];
const EDGES = [
  { id: 'p1', type: 'HAS_PLAN_TERM', source: 'scenario:1', target: 'plan:AI:3', label: 'HAS_PLAN_TERM' },
  { id: 'p2', type: 'HAS_GROUP', source: 'plan:AI:3', target: 'board:7', label: 'HAS_GROUP' },
  ...['course:AAA100', 'section:1', 'course:BBB200'].map(target => (
    { id: `c-${target}`, type: 'SCHEDULES_COURSE', source: 'board:7', target, label: 'SCHEDULES_COURSE' })),
];
const CLASH = {
  id: 'x1', type: 'CLASHES_WITH', source: 'section:1', target: 'course:BBB200', label: 'CLASHES_WITH', detail: 'overlaps',
  meta: { Locked: false, 'Shared students': 0, Kind: '', Placement: null },
};
const BADGES = ['Best pattern', 'Least bad pattern', 'Clean pattern', 'Risky pattern'];
const CANDIDATES = BADGES.map((badge, index) => ({
  day: 'MON', start: `1${index}:00`, end: `1${index}:50`, badge, tone: 'clean',
  critical_count: 0, warning_count: 0, student_affected_count: 0, impact_improvement: 0,
  evidence: index ? [] : [
    { title: 'Room occupied on Term 3: R1', detail: 'BBB200-F1 at SUN 08:00-09:15', tone: 'warning' },
    { title: 'Instructor clash: A. Teacher', detail: 'BBB200-F1 is at SUN 08:00-09:15', tone: 'critical' },
  ],
}));

async function page(t, language) {
  const errors = [];
  const virtualConsole = new VirtualConsole();
  virtualConsole.on('jsdomError', error => errors.push(error.message));
  const body = IDS.map(name => `<${TAGS[name] || 'div'} id="tg${name}"></${TAGS[name] || 'div'}>`).join('')
    + '<button data-tg-mode="plan"></button><button data-tg-mode="clashes"></button>';
  const dom = new JSDOM(`<!doctype html><html lang="${language}"><body>${body}</body></html>`,
    { url: 'http://graph.test/', runScripts: 'outside-only', virtualConsole });
  const { window } = dom;
  t.after(() => { window.close(); assert.deepEqual(errors, []); });
  window.twGraphConfig = {
    initialScenario: '1', statusUrl: '/status', scenariosUrl: '/scenarios', summaryUrlTemplate: '/summary/__SCENARIO_ID__',
    viewUrlTemplate: '/view/__SCENARIO_ID__', syncUrlTemplate: '/sync/__SCENARIO_ID__', slotCandidatesUrlTemplate: '/slots/__PLACEMENT_ID__',
  };
  window.fetch = async url => {
    const answers = {
      '/status': { neo4j: {} },
      '/scenarios': { scenarios: [{ id: 1, name: 'Best', status: 'draft' }] },
      '/summary/1': { scenario: { name: 'Final Term 2' }, summary: {} },
      '/view/1': { mode: url.includes('mode=plan') ? 'plan' : 'clashes', scenario: { name: 'Final Term 2' }, nodes: NODES, edges: [...EDGES, CLASH] },
      '/slots/9': { current_impact: {}, candidates: CANDIDATES },
    };
    const answer = answers[url.split('?')[0]];
    assert.ok(answer, url);
    return { ok: true, status: 200, json: async () => answer };
  };
  /* Like the real viewer on a small graph: ready before render() returns. */
  window.TimetableCyGraphViewer = class {
    constructor(canvas, callbacks) { this.callbacks = callbacks; window.viewer = this; this.cy = { nodes: () => ({ data() {}, removeClass: name => { if (name === 'is-search-result') this.marked = ''; } }) }; }
    render(graph) { this.graph = graph; this.callbacks.onReady({ nodes: graph.nodes.length, edges: graph.edges.length }); }
    focusNode(id, mark) { if (mark) this.marked = id; return this.graph.nodes.find(node => node.id === id) || null; }
    clearFocus() {}
    destroy() {}
  };
  for (const name of ['shared-utils.js', 'page-timetable-graph.js']) {
    vm.runInContext(script(name), dom.getInternalVMContext(), { filename: name });
  }
  await settle();
  const $ = id => window.document.getElementById(`tg${id}`);
  const text = element => element.textContent.replace(/\s+/g, ' ').trim();
  const detail = () => text($('ExplorerDetail'));
  const title = () => text($('ExplorerDetail').querySelector('h4'));
  const line = () => text($('ExplorerDetail').querySelector('p'));
  const rows = () => Object.fromEntries([...$('ExplorerDetail').querySelectorAll('dl > div')]
    .map(row => [text(row.querySelector('dt')), text(row.querySelector('dd'))]));
  const search = async query => {
    $('GraphSearch').value = query;
    $('GraphSearch').dispatchEvent(new window.KeyboardEvent('keydown', { key: 'Enter' }));
    await settle();
  };
  const lens = async mode => { window.document.querySelector(`[data-tg-mode="${mode}"]`).click(); await settle(); };
  return { window, $, text, detail, title, line, rows, search, lens };
}

for (const language of ['en', 'ar']) {
  const ar = language === 'ar';
  const say = (en, arabic) => (ar ? arabic : en);

  test(`${language}: the server's words are translated and names are left alone`, async t => {
    const ui = await page(t, language);
    await ui.lens('clashes');
    await ui.search('course:AAA100');
    assert.equal(ui.line(), 'Program Elective');
    assert.equal(ui.rows()[say('Name', 'الاسم')], 'Program Elective');
    await ui.search('course:BBB200');
    assert.equal(ui.line(), 'Best');
    await ui.search('section:1');
    assert.equal(ui.line(), say('Program Elective | SUN 08:00-09:15', 'Program Elective | الأحد 08:00-09:15'));
    assert.equal(ui.rows()[say('Instructor', 'المدرس')], 'Best,Time');
    assert.equal(ui.rows()[say('Registered', 'المسجلون')], '0');
    assert.equal(ui.rows()[say('Day', 'اليوم')], say('SUN', 'الأحد'));
    await ui.search('plan:AI:3');
    assert.equal(ui.line(), say('Program AI', 'البرنامج AI'));
    assert.equal(ui.title(), say('AI Term 3', 'AI المستوى 3'));
    await ui.search('scenario:1');
    assert.equal(ui.title(), 'Final Term 2');
  });

  test(`${language}: false, 0 and empty details show as they are`, async t => {
    const ui = await page(t, language);
    await ui.lens('clashes');
    ui.window.viewer.callbacks.onSelect(CLASH, 'edge');
    const rows = ui.rows();
    assert.equal(rows[say('Locked', 'مقفل')], say('false', 'لا'));
    assert.equal(rows[say('Students with common course demand', 'طلاب لديهم طلب مشترك على المقررين')], '0');
    assert.equal(rows[say('Kind', 'الصنف')], '');
    assert.equal(rows[say('Placement', 'موضع الشعبة')], '');
  });

  test(`${language}: a move's badges and evidence are in the page's words`, async t => {
    const ui = await page(t, language);
    await ui.lens('clashes');
    await ui.search('section:1');
    ui.$('ExplorerDetail').querySelector('[data-tg-placement-slots]').click();
    await settle();
    const badges = [...ui.$('ExplorerDetail').querySelectorAll('.tg-candidate-head span')].map(ui.text);
    assert.deepEqual(badges, say(BADGES, ['أفضل نمط', 'أقل الأنماط ضرراً', 'نمط بلا تعارض', 'نمط فيه مخاطرة']));
    const evidence = [...ui.$('ExplorerDetail').querySelectorAll('.tg-preview-evidence')].map(ui.text);
    assert.deepEqual(evidence, say(
      ['Room occupied on Term 3: R1 BBB200-F1 at SUN 08:00-09:15', 'Instructor clash: A. Teacher BBB200-F1 is at SUN 08:00-09:15'],
      ['القاعة R1 مشغولة في اللوحة المستوى 3 BBB200-F1: الأحد 08:00-09:15', 'تعارض مدرس: A. Teacher موعد BBB200-F1: الأحد 08:00-09:15'],
    ));
  });

  test(`${language}: search finds a node by the name shown and by the name sent`, async t => {
    const ui = await page(t, language);
    for (const mode of ['plan', 'clashes']) {
      await ui.lens(mode);
      const names = [['Term 3', say('Term 3', 'المستوى 3')], ['AI Term 3', say('AI Term 3', 'AI المستوى 3')]];
      if (ar) names.push(['المستوى 3', 'المستوى 3'], ['AI المستوى 3', 'AI المستوى 3'], ['السيناريو', 'Final Term 2']);
      for (const [query, found] of names) {
        await ui.search(query);
        assert.equal(ui.title(), found, `${mode}: ${query}`);
      }
    }
    await ui.search('BBB200');
    assert.equal(ui.window.viewer.marked, 'course:BBB200');
    await ui.search('nothing like it');
    assert.equal(ui.window.viewer.marked, '', 'the last find is not marked any more');
    assert.equal(ui.text(ui.$('GraphToolStatus')), say('No visible node found for "nothing like it".', 'لا توجد عقدة ظاهرة تطابق nothing like it.'));
  });

  test(`${language}: a view that is ready at once does not stay "loading"`, async t => {
    const ui = await page(t, language);
    assert.equal(ui.title(), say('Scenario root', 'جذر السيناريو'));
    await ui.lens('clashes');
    assert.equal(ui.title(), say('Graph loaded', 'تم تحميل المخطط'));
  });
}
