const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const { test } = require('node:test');
const { loadSplitWords } = require('./split-words.cjs');
const read = name => fs.readFileSync(path.join(__dirname, '../../static/js', name), 'utf8');
const slice = (source, begin, end) => source.slice(source.indexOf(begin), source.indexOf(end, source.indexOf(begin)));
const graph = read('page-timetable-graph.js');
const split = read('page-timetable-workspace-split.js');

test('graph cross-board detail labels course demand without mutating graph evidence or API property names', () => {
  const context = vm.createContext({});
  vm.runInContext(slice(graph, '  function demandEvidenceView(', '  function renderGraphDetail('), context);
  const input = { type: 'CLASHES_WITH', label: 'CLASHES_WITH', detail: 'cross_board_student_clash', shared_students: 9, meta: { Kind: 'cross_board_student_clash', 'Shared students': 9 } };
  const view = context.demandEvidenceView(input);
  assert.equal(view.shared_students, 9);
  assert.equal(view.type, 'CLASHES_WITH');
  assert.equal(view.label, 'Potential course-demand overlap');
  assert.match(view.detail, /Assignment to both sections has not been confirmed/);
  assert.equal(view.meta['Students with common course demand'], 9);
  assert.equal(input.meta['Shared students'], 9);
});

test('split aggregate cross-board KPI does not claim actual assigned student clashes', () => {
  const elements = {};
  for (const id of ['twsStStudents', 'twsStLinks', 'twsStPlaced', 'twsStCross', 'twsStCrossMeans']) elements[id] = { classList: { toggle() {} } };
  const context = vm.createContext({ IS_AR: false, S: { boards: [{}], scenarioSummary: { cross_board_affected_students: 12, cross_board_conflicts: 4, cross_board_student_conflict_incidences: 16 } }, $: id => elements[id] });
  vm.runInContext(slice(split, 'function updateAggregateMetrics()', '/* ── The board of each place'), context);
  context.updateAggregateMetrics();
  assert.equal(elements.twsStCross.textContent, '12 students');
  // The word before that number, and what the sign after it says.
  assert.match(fs.readFileSync(path.join(__dirname, '../../core/templates/core/timetable_workspace_split.html'), 'utf8'), /Possible overlap{% endif %} <b id="twsStCross">/);
  const means = elements.twsStCrossMeans.textContent;
  assert.match(means, /common course demand/);
  assert.match(means, /Assignment to both sections is not confirmed/);
  assert.doesNotMatch(means, /actual students affected/);
});

test('graph handoff links preserve the current scenario and an available selected board', () => {
  const elements = { tgWorkspaceLink: {} };
  const parentNodes = {
    section: { id: 'course', type: 'TTCourse' },
    course: { id: 'board:76', type: 'TTBoard' },
  };
  const context = vm.createContext({
    URLSearchParams,
    state: { selectedScenarioId: '42', graphData: { edges: [] } },
    $: id => elements[id],
    getPlanParent: id => parentNodes[id] || null,
  });
  vm.runInContext(slice(graph, '  function workspaceContextUrl(', '  function placementUrlFor('), context);
  context.updateWorkspaceContextLinks();
  assert.equal(elements.tgWorkspaceLink.href, '/timetable-workspace/?scenario=42');
  const boardId = context.graphBoardContext({ id: 'section', type: 'TTSection' });
  assert.equal(boardId, '76');
  assert.equal(context.workspaceContextUrl('/timetable-workspace/split/', boardId), '/timetable-workspace/split/?scenario=42&board=76');
  context.state.graphData.edges.push({ type: 'ON_BOARD', source: 'section', target: 'board:81' });
  assert.equal(context.graphBoardContext({ id: 'section', type: 'TTSection' }), '81');
  context.state.selectedScenarioId = '99';
  context.updateWorkspaceContextLinks();
  assert.equal(elements.tgWorkspaceLink.href, '/timetable-workspace/?scenario=99');
  context.state.selectedScenarioId = '';
  context.updateWorkspaceContextLinks();
  assert.equal(elements.tgWorkspaceLink.href, '/timetable-workspace/');
});

test('split Arabic interface strings retain readable Unicode text', () => {
  assert.doesNotMatch(split, /[ØÙÃâ]/);
  assert.match(split, /IS_AR \? 'لا تعارض'/);
  assert.match(split, /IS_AR \? 'فشل تطبيق الإصلاح'/);
  assert.match(split, /IS_AR \? 'جودة الجدول'/);
});

function splitScenarioHarness(initial = '665', scenarios = {}) {
  const { JSDOM } = require('jsdom');
  const dom = new JSDOM('<select id="twsScenario"></select>');
  const calls = [], opened = [], warnings = [];
  const defaultScenario = { id: 662, name: 'Term 1 default', status: 'draft', academic_year: '1448', term: '1' };
  const context = vm.createContext({ DEFAULT_YEAR: 1448, DEFAULT_TERM: 1, INITIAL_SCENARIO: initial, IS_AR: false, URLSearchParams, safeHtml: String.raw,
    window: { history: { state: null } },
    S: { scenarioId: null, scenarios: [] }, T: { selectScenario: 'Select scenario' }, document: dom.window.document, OWN_TIME: null, ELECTIVES: null,
    $: id => dom.window.document.getElementById(id), notify: { warning: message => warnings.push(message) },
    onScenarioChange: async () => opened.push(dom.window.document.getElementById('twsScenario').value),
    api: async url => {
      calls.push(url);
      if (url === '/ops/tw/scenarios/?year=1448&term=1') return { scenarios: [defaultScenario] };
      const id = url.match(/^\/ops\/tw\/scenarios\/(\d+)\/$/)?.[1];
      if (id) return scenarios[id] ? { scenario: scenarios[id] } : null;
      const scope = new URLSearchParams(url.split('?')[1]);
      return { scenarios: Object.values(scenarios).filter(row => row.academic_year === scope.get('year') && row.term === scope.get('term')) };
    },
  });
  loadSplitWords(context);
  vm.runInContext(slice(split, 'const COPY_ACTIVITY =', 'async function api('), context);
  vm.runInContext(slice(split, 'async function loadScenarios(', 'async function onScenarioChange('), context);
  return { context, calls, opened, warnings, dom };
}

test('explicit split scenario outside the default term resolves its actual scope instead of another scenario', async () => {
  const h = splitScenarioHarness('665', { 665: { id: 665, name: 'Fresh term 2', status: 'draft', academic_year: '1448', term: '2' } });
  await h.context.loadScenarios();
  assert.deepEqual(h.opened, ['665']);
  assert.ok(h.calls.includes('/ops/tw/scenarios/665/'));
  assert.ok(h.calls.includes('/ops/tw/scenarios/?year=1448&term=2'));
  assert.equal(h.context.S.scenarios.length, 1);
  assert.equal(h.context.S.scenarios[0].id, 665);
  h.dom.window.close();
});

test('a newly-created split scenario takes priority over current and initial scenarios', async () => {
  const h = splitScenarioHarness('665', { 666: { id: 666, name: 'New term 3', status: 'draft', academic_year: '1449', term: '3' } });
  h.context.S.scenarioId = 664;
  await h.context.loadScenarios('666');
  assert.deepEqual(h.opened, ['666']);
  assert.ok(h.calls.includes('/ops/tw/scenarios/?year=1449&term=3'));
  h.dom.window.close();
});

test('an unavailable explicit split scenario does not silently open the default scenario', async () => {
  const h = splitScenarioHarness('999');
  await h.context.loadScenarios();
  assert.deepEqual(h.opened, ['']);
  assert.equal(h.warnings.length, 1);
  h.dom.window.close();
});
