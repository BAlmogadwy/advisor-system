/**
 * Shared utilities — Advisor Portal
 * q(), esc(), CSRF helpers
 */

/* ── DOM shorthand ──────────────────────────────────────────── */
const q = (id) => document.getElementById(id);

/* ── Arabic plural forms ─────────────────────────────────────
   An Arabic count takes a different form for 1, 2, 3–10, 11–99 and 100+.
   `forms` = { zero, one, two, few, many, other }, "{n}" for the number; a
   missing form falls back to `other`. */
function pluralAr(n, forms) {
  const rule = (typeof Intl !== 'undefined' && Intl.PluralRules) ? new Intl.PluralRules('ar').select(n) : 'other';
  return String(forms[rule] ?? forms.other).replace('{n}', n);
}

/* ── HTML entity escaper ────────────────────────────────────── */
function esc(s) {
  return String(s)
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
    .replace(/'/g, '&#39;');
}

/* ── Safe HTML ──────────────────────────────────────────────
   safeHtml`<b title="${t}">${v}</b>` escapes every value with esc().
   Quote every attribute. Never interpolate inside on*= attributes.
   A nested safeHtml result, or an array of them, passes through as markup.
   null, undefined and false render nothing; 0 renders "0".
   safeHtml.raw(s) is the only way to insert markup, and the ratchet lists
   every use (tests/frontend/template-scan.cjs). The result is an object: a
   sink that tests typeof x === 'string' must be given String(x).
   esc is captured here, so a page that declares its own esc (split does)
   cannot change what safeHtml escapes. */
const safeHtmlEscape = esc;
class SafeHtml {
  constructor(s) { this.s = s; Object.freeze(this); }
  toString() { return this.s; }
  valueOf() { return this.s; }
}
function safeHtmlValue(v) {
  if (v === null || v === undefined || v === false) return '';
  if (v instanceof SafeHtml) return v.s;
  if (Array.isArray(v)) return v.map(safeHtmlValue).join('');
  return safeHtmlEscape(v);
}
function safeHtml(strings, ...values) {
  let out = strings[0];
  for (let i = 0; i < values.length; i++) out += safeHtmlValue(values[i]) + strings[i + 1];
  return new SafeHtml(out);
}
safeHtml.raw = s => new SafeHtml(s === null || s === undefined ? '' : String(s));
safeHtml.isSafe = v => v instanceof SafeHtml;

/* ── Search folding ─────────────────────────────────────────────
   What a person types against what the record holds: case, spacing, the hamza
   on an alef, ta marbuta, alef maqsura, vowel marks, tatweel and Arabic-Indic
   digits never decide a match. The same rule as the exam lists' own fold
   (exam-roster.js, which also runs without this file) and the server's. */
const SEARCH_FOLD = new Map([
  [0x0623, 0x0627], [0x0625, 0x0627], [0x0622, 0x0627], [0x0671, 0x0627],
  [0x0649, 0x064A], [0x0629, 0x0647],
  ...Array.from({ length: 10 }, (_, d) => [0x0660 + d, 0x30 + d]),
  ...Array.from({ length: 10 }, (_, d) => [0x06F0 + d, 0x30 + d]),
]);
function foldSearch(text) {
  let out = '';
  for (const char of String(text ?? '').normalize('NFKC')) {
    const code = char.codePointAt(0);
    if ((code >= 0x064B && code <= 0x065F) || code === 0x0670 || code === 0x0640) continue;
    out += SEARCH_FOLD.has(code) ? String.fromCodePoint(SEARCH_FOLD.get(code)) : char;
  }
  return out.toLowerCase().split(/\s+/).filter(Boolean).join(' ');
}

/* ── CSRF helpers ───────────────────────────────────────────── */
function getCookie(name) {
  const v = `; ${document.cookie}`;
  const p = v.split(`; ${name}=`);
  return p.length === 2 ? p.pop().split(';').shift() : '';
}

function getCsrfToken() {
  return getCookie('csrftoken');
}

const csrfToken = getCsrfToken();

function csrfHeaders(extra = {}) {
  return { 'X-CSRFToken': csrfToken, ...extra };
}

/* ── Theme check ────────────────────────────────────────────── */
const _isDark = () => document.documentElement.getAttribute('data-theme') === 'dark';

/* ── Per-course deterministic colouring ──────────────────────
   Hashes a course code to a hue and returns an HSL colour
   tuned for dark / light mode. Used across planner,
   exam-timetable, and advisor-portfolio. */
function colorForCourse(code) {
  let h = 0;
  const s = String(code || '');
  for (let i = 0; i < s.length; i++) h = (h * 31 + s.charCodeAt(i)) % 360;
  return _isDark() ? `hsl(${h} 45% 22%)` : `hsl(${h} 70% 92%)`;
}
function colorForCourseBorder(code) {
  let h = 0;
  const s = String(code || '');
  for (let i = 0; i < s.length; i++) h = (h * 31 + s.charCodeAt(i)) % 360;
  return _isDark() ? `hsl(${h} 40% 40%)` : `hsl(${h} 50% 72%)`;
}

/* ── Course names for a screen ───────────────────────────────
   The registrar's catalogue writes names in capitals ("PROGRAMMING II",
   "ISLAMIC STUDIES: BELIEF AND WORSHIP"). courseDisplayName() returns the name
   a screen shows: "Programming II", "Islamic Studies: Belief and Worship".

   Only a name whose letters are ALL capitals changes. A name with any
   lower-case letter was typed by a person and stays as written; Arabic has no
   capitals and stays as written. Whitespace is tidied in every name (the
   catalogue holds tabs and double spaces).

   Kept in capitals: Roman numerals I to XII, the acronyms in
   COURSE_NAME_CAPITALS and any word with a digit (QZ101, 3D). Small words
   (a, and, of, the, ...) are lower case unless they open the name, end it, or
   follow a colon, an opening bracket or a dash between words. Everything
   between words (spaces, hyphens, "&", brackets, full stops) is kept as is.

   A screen's text only: identities, requests, saved runs and exports keep the
   name exactly as stored. */
const COURSE_NAME_CAPITALS = new Set([
  'I', 'II', 'III', 'IV', 'V', 'VI', 'VII', 'VIII', 'IX', 'X', 'XI', 'XII',
  'AI', 'API', 'CAD', 'CPU', 'ERP', 'GIS', 'GPU', 'HCI', 'ICT', 'IOT', 'IT', 'KSA',
  'ML', 'NLP', 'OOP', 'PC', 'SQL', 'UAE', 'UI', 'UK', 'USA', 'UX', 'VR',
  // Not in the catalogue yet: common in computing course names, never English words.
  'AR', 'CMOS', 'CRM', 'CS', 'CSS', 'DB', 'DBMS', 'DNS', 'DSP', 'FPGA', 'GPS', 'HTML', 'HTTP',
  'IP', 'JSON', 'LAN', 'MATLAB', 'MIS', 'OS', 'PHP', 'RF', 'SDLC', 'TCP', 'UML', 'VLSI', 'VPN', 'WAN', 'XML',
]);
const COURSE_NAME_SMALL_WORDS = new Set([
  'a', 'an', 'and', 'as', 'at', 'by', 'for', 'from', 'in', 'into', 'of', 'on', 'or', 'the', 'to', 'via', 'with',
]);
function courseDisplayName(name) {
  const text = String(name ?? '').replace(/\s+/g, ' ').trim();
  const letters = text.match(/\p{L}/gu);
  if (!letters || !letters.every(letter => /\p{Lu}/u.test(letter))) return text;
  // A word is a run of letters, digits and apostrophes ("PROPHET’S").
  const words = [...text.matchAll(/[\p{L}\p{N}'\u2019]+/gu)];
  let shownText = '';
  let end = 0;
  let named = false;
  words.forEach((match, index) => {
    const word = match[0];
    const between = text.slice(end, match.index);
    const opensPhrase = !named || /[:(]|\s[-\u2013\u2014]\s/.test(between);
    const lower = word.toLowerCase();
    let shown;
    if (COURSE_NAME_CAPITALS.has(word) || /\p{N}/u.test(word)) shown = word;
    else if (!opensPhrase && index < words.length - 1 && COURSE_NAME_SMALL_WORDS.has(lower)) shown = lower;
    else shown = lower.charAt(0).toUpperCase() + lower.slice(1);
    if (/\p{L}/u.test(word)) named = true;
    shownText += between + shown;
    end = match.index + word.length;
  });
  return shownText + text.slice(end);
}
