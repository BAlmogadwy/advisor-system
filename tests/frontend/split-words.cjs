/* The split page's words, for a test that runs one function of the page by
   itself: what both workspace pages say the same way (timetable-said.js, also by
   itself: `loadSaid`), and the page's own tables, read from the page as they
   stand there. The context brings IS_AR and safeHtml (shared-utils), and esc and
   pluralAr for what draws or counts. */
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const read = name => fs.readFileSync(path.join(__dirname, '../../static/js', name), 'utf8').replace(/\r\n/g, '\n');
const source = read('page-timetable-workspace-split.js');
const between = (begin, end) => {
  const from = source.indexOf(`\n${begin}`) + 1;
  const to = source.indexOf(end, from);
  if (!from || to < 0) throw new Error(`the split page has no "${begin}" up to "${end}"`);
  return source.slice(from, to);
};
const WORDS = [
  between('const DAYS =', '\n\n'),
  between('const SPLIT_MOVE_WORDS =', '\n};') + '\n};',
  between('const REPAIR_WORDS =', '\nfunction repairMetricHtml('),
  // And what draws a sign, a line of a panel and a field of a window.
  between('const icon =', '\n'),
  between('const quietHtml =', '\n\n'),
  between('const windowFieldHtml =', '\n'),
];

/* As the page has them: each by its own name. */
function loadSaid(context) {
  context.LANGUAGE_CODE = context.IS_AR ? 'ar' : 'en';
  vm.runInContext(read('timetable-said.js'), context);
  Object.assign(context, context.TimetableSaid);
}
function loadSplitWords(context) {
  loadSaid(context);
  WORDS.forEach(part => vm.runInContext(part, context));
}

module.exports = { loadSaid, loadSplitWords };
