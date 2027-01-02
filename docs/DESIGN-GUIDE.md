# How the pages look, and what to build them from

Advisure is used all year by the same people: a student for years, an advisor many times a day. So a
page is made for the hundredth visit. It shows the work at once, explains nothing that its words
already say, and works the same way as every other page.

Read this before you make or change a page. The decision behind it is
[ADR-040](../DECISIONS.md). The parts themselves are in `static/css/global.css`, each with a comment.

## Rules

1. **The work comes first.** No introduction under a title, no welcome, no card around a card. A page
   begins with its table, its week or its form.
2. **Names only.** A control says what it does by its name. What needs more words stands behind one
   information sign (`{% info %}`). A warning, a deadline and what cannot be undone stay in view.
3. **Nothing twice.** A number, a state or an action has one place on a page.
4. **Colour means something.** Green is for the one main action and for what is chosen. Amber, red
   and blue are for a state, always as a dot with its word. A course has a colour in a week only.
   Pink means a clash and nothing else.
5. **One filled button a page**, in the bar or at the foot. A dialog may have its own.
6. **A list and the open thing side by side** on a wide screen, instead of a page to go to and come
   back from. On a narrow one the row opens its own page.
7. **Lines, not boxes.** Thin lines part the page. A shadow is for what floats: a menu, a dialog, a
   short message.
8. **Both languages, both themes, every width.** English from the left, Arabic from the right, light,
   dark, and a phone of 320 px. A number in Arabic stands after its word.
9. **Fingers.** On a phone every link, button and field is at least 44 px high and wide.

## Measures

| What | How much |
|---|---|
| Fonts | Inter, and Noto Naskh Arabic for Arabic. Weights 400, 500, 600. No other font, no capitals as style |
| Bar of a page | 52 px: the title, quiet facts, the page's actions at the end |
| Line of tabs or filters | 44 to 48 px |
| Controls | 32 px, small ones 28 px; at a finger all of them 44 px (`--control-h`, `--control-h-sm`), so no page says it again |
| Rows | 32 to 36 px, with two lines 44 to 50 px |
| Panel beside a list | 332 to 340 px |
| Corners | 4 px tags, 6 px controls, 8 px menus, 10 px dialogs |
| Sizes of text | `--text-xs` 12, `--text-sm` 13, `--text-base` 14, `--text-md` 16, `--text-lg` 18, `--text-xl` 20; a little larger in Arabic |

Colours are names (`--t0` to `--t4` for ink, `--card`, `--surface`, `--line`, `--sel`, `--teal`,
`--sev-critical`, `--edge-warning` and so on). Dark mode is the same names with other values, so a
page that writes no colour of its own is right in both.

**Letters come late.** Until the two fonts have come, a computer draws others of the same size in
their place, so nothing jumps: `Inter Stand-in` from Arial, `Naskh Stand-in` from Times New Roman, or
from DejaVu on Linux (`global.css`, and again in the error pages 404 and 500). An Android phone has
none of these for Arabic and shows its own letters for that moment. A script that measures words
measures them again at `loadingdone` of `document.fonts`.

**Arabic is looked at with the font from the web.** Chrome and Firefox draw the Naskh that Google
sends at 112 % of its size, Safari at 100 %: a page has room for both. A Naskh that is installed on
the computer is drawn at 100 % in every browser.

## The frame of a page

`base.html` has one place for everything above the work:

| Block | What goes there |
|---|---|
| `page_back` | the way back, a `.ph-back` link |
| `page_heading`, `page_chips` | the title, and quiet facts beside it |
| `page_header_right` | the page's actions; on a phone a `.ph-sign` button is its sign alone |
| `content_fill` | `data-fill="viewport"`: the page fills the window and its parts scroll by themselves |
| `content`, `extra_css`, `extra_js` | the work |

`.work` holds a main part (`.work-main`) and one beside it (`.work-side`). `.pane-foot` is the foot that
stays in view. The five large tools start with the narrow menu (`core/sidebar_context.py`).

Where the whole page scrolls, its bar lies over the top of it, on a phone in up to four lines. What an
address leads to (`#rules`) needs a `scroll-margin-block-start` for that. After a form was sent, what
came of it is in sight: the first field that is marked has the focus, or a `.page-note` says what was
done, on a page in parts right above the part that comes next (`partials/ext_notice.html`). A browser
forgets the files of a form that is shown again: say so at each of them (`extension_pages.marked`).

## Parts

| For | Use |
|---|---|
| A note over the page | `.page-note` with `data-tone="done"`, `info`, `warning` or `critical` |
| Tabs, a choice of two or three | `.ux-tabs`, `.ux-seg`; `.ux-overflow` around tabs that may not fit |
| A list of cases with the open one beside it | `.table.case-list`, `partials/beside.html`, `list-page.js` |
| Ticked rows and what to do with them | `.pick`, `.list-foot.picked` |
| A search, filters | `form.page-find` ("/" goes to it), `.filter-bar`, `details.fb-more`, `.list-chips` |
| Figures in a line | `dl.fig-line`; a bar beside a number: `partials/bar_of.html` |
| Facts of one thing | `dl.facts`, with `.at-end` for numbers |
| Who a page is about | `.whom`, `.avatar`, `.line-of` |
| A part that folds | `details.side-sec.fold` |
| A conversation, a history | `ol.talk`, `ol.history` |
| A state | `.pill-status` with `data-tone` |
| A field with its help and its error | `.ux-field`, `partials/fbk_field.html` |
| The name of a field with its information sign | `.ux-field-named` |
| A password with the button that shows it | `.ux-secret` |
| A file, chosen or dropped | `.file-box` with `file-box.js`; the page listens to `change` of its field |
| A large choice, a switch | `.ux-choice`, `.sw` |
| A menu, a dialog | `.ux-menu`, `.ux-dialog`; `ux-controls.js` gives them their keys |
| A table to sort | `data-sort` on the heads; only the column it is sorted by shows its arrow |
| A table on a phone | `.table.mobile-cards` with `data-label` |
| A week of classes | `partials/week.html` and `week_files.html`, the only drawing of a student's week |
| The map of a study plan | `partials/plan_legend.html`, `prereq-graph.js` |
| A page before sign-in | `gate.html` |
| A sign | `{% icon "name" %}` in a template, `uiIcon("name")` in a script |
| A name that is written in capitals | `|course_name`, `|person_name`; `courseDisplayName` in a script |
| A day | `|said_day`, `|said_moment`; the year is said only when it is another one |
| The days and the hour of a class | `PlanWeek.time(days, hour)` |
| A number of a thousand or more | `|figure`, `toLocaleString('en-US')` in a script: 3,971 |
| A word wider than its card | `partLongWords(names)`: only such a word is parted |
| Words begun and not sent | `leaveBegun(name, rows)` and `takeBegun(name)`: this tab, half an hour, gone at the next sign-in, and never over a record that changed meanwhile |

Look at a finished page before you begin one: `staff_timetable_requests.html` for a list,
`staff_timetable_feedback_case.html` for a case, `student_courses.html` for a page of a student.

## How to write it

- What belongs to one page goes into its own `static/css/page-….css`. A shared part is never changed
  from there: give it a second class that says the difference.
- Use directions that turn with the language: `margin-inline-start`, `inset-inline-end`,
  `text-align: start`.
- Write no `style="…"`, no colour, no size of text in px, no `uppercase`.
- Raise the `?v=` of a file that you change.
- Words come in both languages, side by side in the template. Keep them short and plain.
- A name too long for its place is cut at its end. In a page of the other language that needs a box
  with the name's own direction: put the `overflow: hidden` and the three dots on a `<bdi>` or on
  something with `dir="auto"`, or the name loses its beginning. For a list (`<select>`) see `nameDir`
  in `timetable-said.js`.
- Comments say what the code cannot show.

## What watches over it

| Test or script | What it catches |
|---|---|
| `scripts/check_css_collisions.py` | a rule that a heavier one of another sheet beats in secret |
| `tests/test_design_type_scale.py` | a size of text or a corner that is not one of the names |
| `tests/test_design_contrast_lint.py`, `tests/test_design_contrast_browser.py` | text that is hard to read, in light or dark |
| `tests/test_design_system_tokens.py` | a state without its word, a name of a colour that is missing |
| `tests/test_plan_week_guard.py` | a second drawing of the week |
| `tests/test_on_paper_browser.py` | a page that prints only its first sheet |
| `LAYOUT`, `SMALL_TARGETS`, `UNREADABLE` in `tests/test_timetable_request_browser.py` | text that is cut or covered, a button too small for a finger, pale text; use them in the test of a new page |
