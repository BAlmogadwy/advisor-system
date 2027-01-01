/* courseDisplayName() in static/js/shared-utils.js: the name a screen shows
   for a catalogue name. The cases are the registrar's own names, read from the
   catalogue and saved exam runs, plus a few made-up names that pin one rule
   each (marked "rule"). Run by tests/test_course_display_name_frontend.py. */
'use strict';
const assert = require('node:assert/strict');
const { test } = require('node:test');

const { loadSharedUtils } = require('./shared-utils-harness.cjs');

const { courseDisplayName } = loadSharedUtils();

const CASES = [
  // Plain capitals become title case; Roman numerals stay.
  ['PROGRAMMING II', 'Programming II'],
  ['CALCULUS III', 'Calculus III'],
  ['CLINICAL TRAINING IV', 'Clinical Training IV'],
  ['SYNTAX VI', 'Syntax VI'],
  // Small words are lower case inside a name.
  ['INTRODUCTION TO PHYSICS', 'Introduction to Physics'],
  ['INTRO TO PARALLEL COMPUTING', 'Intro to Parallel Computing'],
  ['THE RISE OF THE NOVEL', 'The Rise of the Novel'],
  ['THE HOLY QURAN', 'The Holy Quran'],
  // A colon opens a phrase; the typographic apostrophe stays inside its word.
  ['ISLAMIC STUDIES: BELIEF AND WORSHIP', 'Islamic Studies: Belief and Worship'],
  ['ISLAMIC STUDIES: FEATURES OF THE PROPHET’S BIOGRAPHY', 'Islamic Studies: Features of the Prophet’s Biography'],
  ['ISLAMIC STUDIES: THE QURAN', 'Islamic Studies: The Quran'], // rule
  // Acronyms stay in capitals.
  ['INNOVATION AND ENTREPRENEURSHIP FOR DATA SCIENCE AND AI', 'Innovation and Entrepreneurship for Data Science and AI'],
  ['IT SYSTEMS COMPONENTS', 'IT Systems Components'],
  ['TCP/IP NETWORKS', 'TCP/IP Networks'], // rule
  ['WEB DESIGN WITH HTML AND CSS', 'Web Design with HTML and CSS'], // rule
  ['DATABASE SYSTEMS (DBMS)', 'Database Systems (DBMS)'], // rule
  // Hyphens, brackets and a dash between words.
  ['CO-OP  TRAINING', 'Co-op Training'],
  ['E-COMMERCE', 'E-Commerce'],
  ['PRE - ISLAMIC LITERATURE', 'Pre - Islamic Literature'],
  ['HISTORY - THE MODERN ERA', 'History - The Modern Era'], // rule
  ['CO-OPERATIVE TRAINING (CON. IN SUMMER)', 'Co-operative Training (Con. in Summer)'],
  ['COOP TRAINING (CONTINUING WITH SUMMER)', 'Coop Training (Continuing with Summer)'],
  ['TRAINING (IN SUMMER)', 'Training (In Summer)'], // rule
  ['STATE-OF-THE-ART METHODS', 'State-of-the-Art Methods'], // rule
  // Symbols, digits and the leftovers some old saved runs still carry.
  ['ALGORITHMS & DATA STRUCTURES', 'Algorithms & Data Structures'],
  ['DATA PRIVACY, GOVERNANCE & STEWARDSHIP', 'Data Privacy, Governance & Stewardship'],
  ['OPERATING SYSTEM CONFIG & USE', 'Operating System Config & Use'],
  [')\t243\t LINEAR ALGEBRA I', ') 243 Linear Algebra I'],
  [') 243 THE NOVEL', ') 243 The Novel'], // rule: the first word with a letter opens the name
  ['345\t WEB APPLICATION DEVELOPMENT II', '345 Web Application Development II'],
  ['QZ101', 'QZ101'],
  // A small word that ends the name, or opens it, keeps its capital.
  ['PROGRAMMING IN C', 'Programming in C'], // rule
  ['WRITING A THESIS', 'Writing a Thesis'], // rule
  ['VITAMIN A', 'Vitamin A'], // rule
  ['A FIRST COURSE', 'A First Course'], // rule
  ['WHAT TO LOOK FOR', 'What to Look For'], // rule
  // Anything a person typed, and Arabic, stays as written (tidied).
  ['Ethical hacking', 'Ethical hacking'],
  ['Big Data Analytics', 'Big Data Analytics'],
  ['Deep Learning for Business', 'Deep Learning for Business'],
  ['استرجاع  المعلومات', 'استرجاع المعلومات'],
  ['فيزيـــــــــاء (1)', 'فيزياء (1)'],
  ['تفـاضل وتكامل ( 1 )', 'تفاضل وتكامل (1)'],
  ['مشروع التخرج(2)', 'مشروع التخرج (2)'],
  ['خطة 1448هـ', 'خطة 1448هـ'], // rule: a short form ends in that line
  ['PROGRAMMING البرمجة', 'PROGRAMMING البرمجة'], // rule
];

test('catalogue names in capitals read in title case; everything else stays as written', () => {
  for (const [stored, shown] of CASES) assert.equal(courseDisplayName(stored), shown, JSON.stringify(stored));
});

test('a name with no letters, or no name at all, comes back as text', () => {
  assert.equal(courseDisplayName(undefined), '');
  assert.equal(courseDisplayName(null), '');
  assert.equal(courseDisplayName(''), '');
  assert.equal(courseDisplayName('  101  '), '101');
});

test('showing a shown name again changes nothing', () => {
  for (const [stored] of CASES) {
    const once = courseDisplayName(stored);
    assert.equal(courseDisplayName(once), once, JSON.stringify(stored));
  }
});

test('only letter case, spacing and the lines that stretch a word ever change', () => {
  const bare = (name) => String(name).replace(/[\s\u0640]/g, '').toLowerCase();
  for (const [stored] of CASES) {
    assert.equal(bare(courseDisplayName(stored)), bare(stored), JSON.stringify(stored));
  }
});
