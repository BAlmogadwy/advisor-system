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

/* ── What was begun and not sent ─────────────────────────────
   Words and choices begun on one of many stay when the page is read again because
   another one was saved: in this tab alone, each for half an hour.
   leaveBegun(name, rows) keeps { which one: { at, … } } as the page goes, and
   takeBegun(name) gives it back, once. Nothing of it outlives the person's visit:
   the pages to sign in clear it (page-gate.js). */
const BEGUN = 'begun:';
const BEGUN_MS = 30 * 60 * 1000;
function takeBegun(name) {
  try {
    const rows = JSON.parse(window.sessionStorage.getItem(BEGUN + name)) || {};
    window.sessionStorage.removeItem(BEGUN + name);
    return Object.fromEntries(Object.entries(rows).filter(([, one]) => Date.now() - one.at < BEGUN_MS));
  } catch (_error) {
    return {}; // Nothing is kept in this browser.
  }
}
function leaveBegun(name, rows) {
  try {
    if (Object.keys(rows).length) window.sessionStorage.setItem(BEGUN + name, JSON.stringify(rows));
    else window.sessionStorage.removeItem(BEGUN + name);
  } catch (_error) { /* As above. */ }
}

/* ── Course names for a screen ───────────────────────────────
   The registrar's catalogue writes names in capitals ("PROGRAMMING II",
   "ISLAMIC STUDIES: BELIEF AND WORSHIP"). courseDisplayName() returns the name
   a screen shows: "Programming II", "Islamic Studies: Belief and Worship".

   Only a name whose letters are ALL capitals changes. A name with any
   lower-case letter was typed by a person and stays as written, and Arabic has no
   capitals. Every name is tidied: no tabs, double spaces or spaces inside brackets
   (the catalogue holds them all), and no Arabic word that is stretched by lines.

   Kept in capitals: Roman numerals I to XII, the acronyms in
   COURSE_NAME_CAPITALS and any word with a digit (QZ101, 3D). "CO-OP" is one
   word: "Co-op". Small words
   (a, and, of, the, ...) are lower case unless they open the name, end it, or
   follow a colon, an opening bracket or a dash between words. Everything
   between words (spaces, hyphens, "&", brackets, full stops) is kept as is.

   A screen's text only: identities, requests, saved runs and exports keep the
   name exactly as stored. The pages the server writes have the same rule
   (core/services/readable_names.py). */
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
  const text = String(name ?? '').replace(/\s+/g, ' ').trim()
    .replace(/([\u0621-\u063a\u0641-\u064a])\u0640+(?=[\u0621-\u063a\u0641-\u064a])/g, '$1')
    .replaceAll('( ', '(').replaceAll(' )', ')').replace(/([\u0621-\u064a])\(/g, '$1 (');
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
    else if (/(?:^|[^\p{L}\p{N}])CO-$/u.test(text.slice(0, match.index))) shown = lower;
    else if (!opensPhrase && index < words.length - 1 && COURSE_NAME_SMALL_WORDS.has(lower)) shown = lower;
    else shown = lower.charAt(0).toUpperCase() + lower.slice(1);
    if (/\p{L}/u.test(word)) named = true;
    shownText += between + shown;
    end = match.index + word.length;
  });
  return shownText + text.slice(end);
}

/* ── A long word in a narrow card ───────────────────────────────
   A word that is wider than its card is parted where a reader would part it
   ("Leader-ship", and in the narrowest card "Entre-preneur-ship"): no browser is sure
   to know the place. The hyphen is a soft one: it is seen only where a line ends with it. */
const WORD_ENDING = /(ship|[st]ions?|ments?|tals?|tures?|tial|tive|matics|ics|security|bility|graphy|gence|gent|ming|ing)$/i;
const WORD_START = /^(entre|environ|commu|compo|govern|represen)/i;
const partedNames = new Set();
function partLongWords(names) {
  names.forEach(name => partedNames.add(name));
  partedNames.forEach(name => name.isConnected || partedNames.delete(name));
  // Each long word and its beginning are drawn aside in the letters of their name: only so are they
  // as wide as in the card with every browser. All are drawn before the first of them is measured.
  const aside = document.createElement('div');
  aside.style.cssText = 'position: fixed; inset: 0 auto auto 0; visibility: hidden; white-space: nowrap';
  const drawn = (text, look) => {
    const one = aside.appendChild(document.createElement('span'));
    for (const way of ['fontFamily', 'fontSize', 'fontWeight', 'letterSpacing']) one.style[way] = look[way];
    one.textContent = text;
    return one;
  };
  const cards = names.map(name => ({ name, room: name.clientWidth || name.parentElement.clientWidth })).filter(card => card.room);
  for (const card of cards) {
    const look = getComputedStyle(card.name);
    card.whole = card.name.textContent.replaceAll('\u00ad', '');
    card.words = new Map((card.whole.match(/[A-Za-z]{9,}/g) || []).map(word => {
      const parted = word.replace(WORD_ENDING, '\u00ad$1');
      return [word, { parted, asOne: drawn(word, look), start: drawn(`${parted.split('\u00ad')[0]}-`, look) }];
    }));
  }
  if (!aside.childElementCount) return;
  document.body.append(aside);
  const texts = cards.map(({ room, whole, words }) => whole.replace(/[A-Za-z]{9,}/g, word => {
    const { parted, asOne, start } = words.get(word);
    // A card of 91.6px says 92: one less, so that no word is taken for fitting that does not.
    const wide = one => one.getBoundingClientRect().width > room - 1;
    if (!wide(asOne)) return word;
    return wide(start) ? parted.replace(WORD_START, '$1\u00ad') : parted;
  }));
  aside.remove();
  cards.forEach(({ name }, i) => { if (texts[i] !== name.textContent) name.textContent = texts[i]; });
}
// The letters of the page can come after the page: then the words have another width.
document.fonts?.addEventListener('loadingdone', () => partLongWords([...partedNames]));
