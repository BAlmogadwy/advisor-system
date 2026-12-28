/* The split page's words, for a test that runs one function of the page by
   itself: the tables and the small functions that say a text in the page's
   language, read from the page as they stand there. The context brings IS_AR and
   safeHtml (shared-utils), and esc and pluralAr for what draws or counts. */
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const source = fs.readFileSync(path.join(__dirname, '../../static/js/page-timetable-workspace-split.js'), 'utf8').replace(/\r\n/g, '\n');
const between = (begin, end) => {
  const from = source.indexOf(`\n${begin}`) + 1;
  const to = source.indexOf(end, from);
  if (!from || to < 0) throw new Error(`the split page has no "${begin}" up to "${end}"`);
  return source.slice(from, to);
};
const WORDS = [
  between('const ltrIsolate =', '\n'),
  between('const DAYS =', '\n\n'),
  between('function boardName(', '\n};') + '\n};',
  between('const repairCount =', '\nfunction repairMetricHtml('),
  between('const RESULT_WORDS =', '\nfunction showOptimiseResults('),
];

const loadSplitWords = context => WORDS.forEach(part => vm.runInContext(part, context));

module.exports = { loadSplitWords };
