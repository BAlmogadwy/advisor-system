# Exam timetable UI — design record

Owner direction (2026-12-05): a "premium 2027" design for the exam timetable
screen (`/exam-timetable/`), first as a design canvas, then built in eight
stages. The owner accepted the plan's defaults and asked for stage 1.

- Design canvas (private to the owner): https://claude.ai/artifact/BURkd6XBHZGY7hGJqUGWbE
  — five boards: desktop board (light and dark), Setup, phone day agenda
  (light and dark). The canvas is the visual spec; this record is the contract
  each stage is built and reviewed against.

## 1. Principles

1. **Built in place.** The same page, address, element ids and test hooks.
   There is no switch between an old and a new page.
2. **The app's design system first.** Buttons, menus, segmented controls,
   panes and dialogs come from `static/css/global.css` and the shared `ux-*`
   components. `page-exam-timetable.css` holds layout and exam-only components,
   never a second skin for a shared control.
3. **One filled button per view**: the view's main action. Everything else is
   outline, export or quiet.
4. **The screen never writes the data.** What a screen shows (a course name in
   title case, a colour, a short label) is computed for display only. Requests,
   saved runs, pins, links and exports keep the stored values.
5. **Both themes, both languages, every width.** Each stage is checked in
   light and dark, English and Arabic (right to left), at 1440, 1152 and 390
   pixels wide.
6. **Saved online timetables are department work** (owner, 2026-09-27). No
   review ever builds, checks, saves, moves, pins, copies or deletes one; live
   checks are read-only.

## 2. What must not change

The tests and the page script find the board by these hooks. Every stage keeps
them, with the same meaning:

| Hook | What it is |
|---|---|
| `td[data-day][data-period]` | a board cell (one day, one period) |
| `.et-course[data-course]` | an exam card on the board |
| `[data-exam-pin]`, `[data-exam-move]`, `[data-exam-related]` | a card's Pin, Move and shared-students actions |
| `[data-lock-day]`, `[data-lock-period]`, `[data-lock-column]` | the lock buttons of a cell, a day and a period column |
| `.et-link-group[data-link-group]` | linked exams drawn together in one cell |
| every element id | `saveLoadedBtn`, `kpiDrill`, `schedGrid`, `exportXlsx`, `examStudentDataBtn`, … |

At 600 px or less the board is drawn as a day agenda (stage 7, section 13),
where three of these take another form. A period section,
`.et-agenda-period[data-day][data-period]`, stands for the cell. A card's Pin
and Move are in the side panel (`#examInspectorPin`, `#examInspectorMove`).
There is no column lock. The script finds a cell by `[data-day][data-period]`
and a row by `[data-board-row]`, which both layouts carry.

Behaviour that stays exactly as it is:

- Day labels (`W1-Sun`, …) come from `generateDayLabels` / `examDayIdentity`.
- **Save changes** overwrites the opened saved timetable, guarded by its
  revision.
- A manual move is never refused for a clash: it is saved and shown.
- A lock freezes time only.
- Requests and their payloads, saved runs and every export (Excel, department
  files, student data) are unchanged by any display rule.

## 3. Stages

One pull request per stage, in this order.

| # | Stage | What it does | Status |
|---|---|---|---|
| 1 | Foundations | Shared buttons replace the page's own button skin; course names shown in title case; this record | #327 |
| 2 | Week board | The board as week grids (Sunday to Thursday columns) for a run of more than five week days; quiet card actions and locks; whole names on cards; a dot on a moved exam | #328 |
| 3 | Health strip and period overview | One strip takes in the status band; a heat overview of every period; each day's invigilators in its head; cells open the existing drills (the quick metrics and the folded full summary stay: section 9) | #330 |
| 4 | Header and unsaved-changes bar | Header menus; the saved timetables in the title switcher; the one filled button in the unsaved-changes bar | #331 |
| 5 | Exam side panel | Clicking an exam opens a docked panel with its other times, shared students and rooms | #333 |
| 6 | Setup in steps | The new-timetable form as steps with a live build summary; field ids kept | #334 |
| 7 | Phone day agenda | One exam day at a time on a phone; one layout in the page at a time | #335 |
| 8 | Final sweep | Dead CSS out; computed-style proof that the other pages are unchanged | **this PR** |

## 4. Decisions

Accepted by the owner with the plan (2026-12-05):

- Built in place, with no on/off switch.
- Clicking an exam opens the side panel (stage 5); **Move…** keeps its dialog.
- Course names in title case, on screen only.
- The app's shared buttons everywhere on the exam screens.

Made while building stage 1:

- **No new colours in stage 1.** The page already has a six-band size ramp
  (`exam-review.js`: 1–30, 31–60, 61–100, 101–150, 151–200, 201+ students, plus
  zero and unknown). New card colours arrive with the stage 2 cards and heat
  colours with the stage 3 overview, so no unused colours ship early.
- **The focus ring was already teal** (`--et-focus: var(--teal)`). Stage 1
  removes only the page's override for buttons, so a focused button shows the
  app's own ring, as on every other page.
- **The Student lists page counts as an exam screen.** It shares the exam
  stylesheet, the roster drawer and the student-data dialog, so the same course
  reads the same way one click apart.

Accepted by the owner for stage 2 (2026-12-05):

- Week grids only for a run of more than five days whose labels are all week
  days (`W{n}-{Sun..Thu}`); any other run keeps the table of day rows.
- A card's Pin and Move and the lock toggles stay quiet until hover or focus,
  and are always shown on a touch screen; the "Locked" badge shows only where
  something is locked.
- The period lock sits in every week.
- One "Not placed" strip after the last week; no new colour modes.

Made while building stage 2:

- **A day's head counts seats, not students**: one seat for each student in
  each exam that day, which is what the day's rooms must hold.
- **Dragging between weeks needs no code.** Chromium scrolls the page
  (`#main-content`) while a dragged card is held near its edge, so a card
  dragged from week 1 reaches week 3.
- **Quiet controls and the moved dot belong to the board**, so the table of
  day rows has them too: the same cards behave the same in either layout.

Made while building stage 3: see section 9.

Made while building stage 4: see section 10.

Made while building stage 5: see section 11.

Made while building stage 6: see section 12.

Made while building stage 7: see section 13.

## 5. Course names on screen

The registrar's catalogue writes names in capitals ("PROGRAMMING II").
`courseDisplayName()` in `static/js/shared-utils.js` returns the name a screen
shows ("Programming II"):

- Only a name whose letters are **all capitals** changes. A name with any
  lower-case letter was typed by a person and stays as written. Arabic has no
  capitals and stays as written.
- Whitespace is tidied in every name (the catalogue holds tabs and double
  spaces).
- Kept in capitals: Roman numerals I to XII, a short list of acronyms
  (`COURSE_NAME_CAPITALS`: the catalogue's own, such as AI, IT and SQL, and
  common computing ones that are never English words, such as HTML and TCP/IP)
  and any word with a digit (QZ101, 3D). An acronym missing from the list shows
  in title case ("Html"); the fix is one word in the list, with a test case.
- Small words (a, and, of, the, …) are lower case, unless they open the name,
  end it, or follow a colon, an opening bracket or a dash between words.
- Everything between words (spaces, hyphens, "&", brackets, full stops) is kept.
  Only letter case and spacing ever change.

Where it is used: the board cards and their action labels, the drills, the
course list, Add courses, the pins and links editors, the course picker, the
change review, Find, the Move dialog's title, the roster drawer, the
student-data dialog's course list and the Student lists page.

Where it is never used: `data-course-name`, search text, build, check and save
requests, saved runs, pins and links as stored, and every export.

Tests: `tests/frontend/course-display-name.test.cjs` (the rules, on the
registrar's own names) and the exam suites (shown names on screen, stored names
in requests).

## 6. Buttons

- The page's own button skin (white face, navy edge, its own disabled grey and
  focus outline) is gone. Every `.btn` on the exam screens is the app's button:
  its size ladder (38 px, `.btn-sm` 32 px; 44 and 40 px on touch), fills,
  outline rings, focus ring and disabled state.
- What the page still sets is layout and a few component sizes: the period
  row's remove button keeps the field height beside its fields; the conflict
  matrix zoom buttons (now shared small outline buttons) keep 36 px squares
  that widen for a longer label, such as the Arabic "Fit"; dense toolbars keep
  their compact tier.
- The period row's remove button is a quiet × with no edge that turns red
  under the pointer, like the ghost icon buttons on the canvas. Its own rule
  always asked for that; the old skin drew a box around it instead.
- **Export controls** wear `btn btn-export` (guarded by
  `tests/test_export_buttons.py`): Export Excel, Department files, Student data
  and the roster drawer's Download. Three stay filled, each its screen's or
  dialog's single main action: the Student lists page's Export to Excel and the
  Download of the student-data and department-files dialogs.
- **Waiting controls** (`aria-disabled`, still focusable so their reason can be
  read): Student data looks like the disabled exports beside it. The
  student-data dialog's Download, the roster drawer's Download and the Student
  lists page's Export to Excel keep their waiting fill, with an edge while they
  have no focus (focus draws its ring in the same `box-shadow`).

## 7. The week board (stage 2)

**When it is drawn.** A run of more than five days whose labels are all the
setup form's week days (`W1-Sun` … `W3-Thu`) is drawn one table per week: days
across, Sunday to Thursday (right to left in Arabic), and periods down.
Any other run keeps the table of day rows: five days or fewer (one week needs no
week grid) and saved runs with other labels (`Day 6`, `W2-Fri`).
`examBoardWeeks()` decides; `#schedGrid.et-board-weeks` marks the week layout.

**What a week shows.**

- The head: "Week N" in the corner, then each day's name, its place in the
  timetable ("Day 7", counted through the whole run, not the week), its day
  lock and "2 exams · 71 seats". A day with an exam of unknown size shows its
  exam count only; an empty day says "No exams".
- One row per period, its start time over its end time.
- A weekday outside the run (before its first day or after its last) is a
  muted "Not an exam day" column. Its cells have no `data-day`, so they take
  no drop.
- Exams the build found no time for wait in one "Not placed" strip after the
  last week. The table of day rows keeps its OVERFLOW row.
- A card shows its whole display name, cut with an ellipsis where the cell
  ends; the stored name stays in the card's data. A card whose exam the draft
  has placed elsewhere than the saved run carries a dot after its code, and
  its name adds "moved since the last save".
- Locks: a day's lock in its head, a period's lock in its head in every week
  (one lock: pressing any copy locks the period on every day, and focus stays
  on the copy pressed), a cell's lock in the cell.

**Quiet controls** (both layouts). A card's Pin and Move, and every lock that
is off, are hidden until the pointer is over their card, cell or head or focus
is inside it (`@media (hover: hover) and (pointer: fine)`). A touch screen
always shows them, and a lock that is on always shows. In the Students card
view, a card's shared-students button stays shown: it is that view's control.
The moved dot also shows in both layouts. A new board (built, opened or saved)
is its own baseline, so a saved move loses its dot.

**Widths.** The period column is 88 px and stays put when the board scrolls
sideways. A day column is never narrower than a card's code beside its Pin and
Move: 148 px; 180 px on a touch screen (40 px buttons). Where five such
columns do not fit, the board scrolls sideways, never the page
(`--exam-week-day-min-width`). Since stage 5 a mouse's floor is 124 px: the
buttons float over the card's corner (section 11). Until stage 7 a window of
600 px or less had a floor of its own, 172 px (36 px buttons); since then it
shows the day agenda instead of the board (section 13), and stage 8 took that
floor out.

**Hooks added**, kept from here on like those in section 2:

| Hook | What it is |
|---|---|
| `table.et-week-grid[data-week]` | one week's table |
| `tr[data-board-row]` | a board row's key: the day (day rows), `W{n}\|{period}` (week grids) or `OVERFLOW` |
| `[data-lock-column][data-lock-week]` | a period lock's copy in one week |
| `.et-no-day` | a weekday outside the run, with no `data-day` |
| `.et-unplaced` | the Not placed strip |
| `.et-course.et-moved` | a card whose exam has moved since the saved run |

When the board is redrawn, the view is held in place by a row's
`data-board-row`, since every week repeats the period headings.

**Moved to later stages.** Each day's invigilators in its head go to stage 3,
with the period overview. Two-line cards (the code and the student count, then
the name) go to stage 5, with the side panel. The canvas's "Colour by" control
goes to stage 4 (the toolbar); until then the Card view select (size, term,
students) colours the week cards as it colours the day rows. A cell's lock
keeps its place at the top of the cell, an empty band while it is quiet.

**Tests.** `tests/frontend/exam-week-board.test.cjs` (jsdom, English and
Arabic): what each week draws, the layout rule, drops, the three kinds of lock,
Find, the moved dot through Undo and Save. `tests/test_exam_week_board_browser.py`
(Chromium at 1440, 1152, 768 and 601 px, the board's narrowest since stage 7;
light and dark, English and Arabic, in the design's font and in Verdana, as
CI's Linux fonts render): the weeks line up, nothing spills, the column floor,
a day line too long for its column
breaks at its dot, quiet controls with and without touch, a drag from week 1
to week 3, and the redraw holding the view.

## 8. Checks for every stage

- The exam jsdom suites in English and Arabic: exam-timetable, exam-review,
  exam-student-export, exam-linked, exam-locks, exam-add-courses,
  exam-week-board, exam-health-strip, exam-header-tray, exam-inspector,
  exam-setup, exam-agenda, exam-rosters and exam-roster-drawer.
- The browser tests: `tests/test_exam_*_browser.py`.
- The guards: export buttons, HTML sinks, type scale, contrast lint, CSS
  collisions, design-system buttons.
- Screenshots of the exam page and the Student lists page against a seeded copy
  of the local database (never an online timetable), at 1440, 1152 and 390
  wide, light and dark, English and Arabic.
- Every new test is mutation-tested: break the code and watch it fail.
- One reviewer on the diff; the full suite locally before pushing.

## 9. The health strip and the period overview (stage 3)

**The health strip** (`#examHealthStrip`) is the latest check in one band
above the board: the run's status, then seven figures.

| Cell | Figure | Note | Opens |
|---|---|---|---|
| Status | the run's status (the old status band) | its flags as quiet text, "a · b" | — |
| Clashes | two exams at the same time | — | the clashes |
| Over daily limit | students over the day's limit | "limit 2 exams a day" | the overloads |
| 2+ exams a day | students with two or more exams on one day | "students"; after a Check that changed it, "students · saved 531" | the same-day pairs |
| Busiest student day | the most exams one student sits on a day | the most credit hours on a day | the heavy days |
| Seats used | the rooms' seats used, in % | "1,526 of 1,660 seats" | — |
| Room problems | groups without a room, plus rooms booked twice | a link for each kind | its kind's details |
| Invigilators | the run's invigilators | the busiest day's count | — |

- A figure shows its change since the saved run by the full summary's own rule
  (`metricComparison`): "−2" in the colour of better, "+7" in the colour of
  worse; seats (in percentage points) and invigilators in grey, neither
  better nor worse, as the summary's rooms used.
  The change is shown, not read: the cell says the comparison in words.
- Changes not yet checked: the figures are the last check's. The strip takes a
  warning edge and its figures a dashed underline, and each figure is read as
  "Last checked — changes pending".
- A figure a saved run never measured is a dash, read as "Not calculated". A
  run built without rooms has no seats, room problems or invigilators to
  count: dashes, "rooms not assigned", and no room details offered. The run's
  own `assign_rooms` decides, so a run that asked for rooms and found no seats
  still counts its groups without a room.
- While the builder is busy, the strip offers no details, as the quick
  metrics do.

**Folding.** The strip folds by its own width (a container query on
`.et-glance`), not the window's, since the side panel takes room at any window
size: one row of eight above 74 em, four columns with the Status cell on a row
of its own above 40 em, and two columns below that. The widths are in em, so
Arabic, set two pixels larger, folds sooner: below 1,036 and 560 px in English,
1,184 and 640 px in Arabic.

**The period overview** (`#examPeriodOverview`) shows every period of the run
at a glance. A day is a button: its name, one bar for each period, and its
number in the run. The days sit in their weeks as the board draws them (Sunday
to Thursday; a weekday outside the run is a muted space), or in one row for a
run of day rows; a saved run's own label ("Day 6") stands alone.

- A bar's shade counts the period's seats, as the day heads do: six steps of
  one blue, from 1, 150, 300, 450, 600 and 800 seats. A period without exams
  is a dashed outline; one with an exam of unknown size is hatched and read as
  "seats not known". Light runs from `#cfe3f3` to `#154676`; dark runs the
  other way, from `#26405a` to `#b0d2ee`, more seats lighter. Each shade is at
  least 1.3 times the light of the next (the browser test measures it).
- The key names the busiest and the quietest period by seats. A period of
  unknown seats is in neither; when one period has exams, it is named once.
- Each day's name reads its periods in words ("Sun 1: 08:00-10:00: 2 exams,
  301 seats; …"), and each bar's title says its period.
- Selecting a day takes the board to its head: below the sticky toolbar and,
  across the week grids, clear of the period column. Focus moves to the head,
  which is outlined for a moment.

**Each day's invigilators** (moved here from stage 2): the rooms' count for
the day at the latest check, after the day's facts in a week head ("2 exams ·
301 seats · 54") and under the day in the day rows. A day with no count (no
exams at the last check, or a run without rooms) shows none. While changes
wait for a Check, the counts take the strip's dashed underline
(`#schedGrid[data-figures-stale]`).

**Made while building stage 3.**

- **The strip takes in the status band** as its first cell. `#kStatusBanner`,
  `#kStatusLabel`, `#kStatusPrimary` and `#kStatusFlags` keep their ids; the
  flags become quiet text.
- **The quick metrics stay, in the editing bar.** They are the figures in view
  while the board is scrolled and the strip is not. Stage 4 rebuilds that bar
  and decides them. The strip opens the same details.
- **The full summary stays, folded.** It keeps what the strip leaves out
  (courses, students, slots used, thin courses, rooms used). The strip is what
  one reads first.
- **Closing the details returns focus to the control that opened them**: a
  strip cell, a quick metric or a summary card, found again if it was redrawn.
  If that control is out of sight, focus goes to the first control in sight
  that opens the same details.
- **Heat by seats, not exams**: the seats a period's rooms must hold, the same
  count as the day heads.

**Hooks added**, kept from here on like those in section 2:

| Hook | What it is |
|---|---|
| `#examHealthStrip [data-health]` | a strip cell: `status`, `clashes`, `over-limit`, `multi-day`, `busiest`, `seats`, `rooms` or `invigilators` |
| `[data-health-value]`, `[data-health-change]`, `[data-health-note]`, `[data-health-said]` | a cell's figure, its change, its note, and its words for a screen reader |
| `[data-health-links]` | the room problems' two links |
| `#examPeriodOverview`, `[data-overview-day]` | the overview, and a day's button in it |
| `.et-heat[data-heat]` | a period's bar: `0` (no exams) to `6`, or `unknown` |
| `th[data-board-day]` | a day's head on the board: its column head (week grids) or row head (day rows) |
| `.et-day-invigilators` | a day head's invigilator count |
| `#schedGrid[data-figures-stale]` | the board's figures are the last check's |

**Tests.** `tests/frontend/exam-health-strip.test.cjs` (jsdom, English and
Arabic): what each cell shows and says before and after a Check, unchecked
changes, runs with and without rooms, the Status cell, the busy builder, where
focus returns, the overview's shades, weeks and labels, busiest and quietest,
following a move, selecting a day, and the day heads' invigilators.
`tests/test_exam_health_strip_browser.py` (Chromium at 1440, 1152, 768, 601
and 390 px; light, dark, and Verdana as CI's Linux fonts render; English and
Arabic): the strip folds by its width and nothing spills, no day name is cut,
the shades step apart in both themes, and a selected day's head comes into
view below the toolbar and clear of the period column. Since stage 7, 390 px
is the day agenda: there a day's tab brings its head in below the strip.

## 10. The run header and the unsaved-changes tray (stage 4)

**The run header** (`#examRunHeader`), under the view tabs, says which
timetable is on the board and holds what can be done with it as a whole.

- **Its name** (`#examRunTitle`): the name in the setup as it is typed, else
  the saved name; with none open, "New timetable".
- **Its figures** (`#examRunSummary`): "172 courses · 3,929 students · Saved
  2026-09-29 07:27", the counts in Arabic's own forms and the date and time
  isolated left to right; with none open, "Set up a new timetable below, or
  open a saved one."
- **Its term** (`#examRunTerm`): one line, shown only when another term is
  running: "Exam timetable of term 1448/1. The running term is 1448/2."
  Nothing is taken away from such a timetable. It is checked, changed, saved
  and exported with the students of its own term; a new timetable is for the
  running one. The server sends both terms with every timetable. The Excel
  printout (each printed page, and QA Summary) and the Department files name
  its term whichever is running.
- **The saved timetables** (`#examHistoryDetails`): the old list, its ids
  kept, behind a quiet button with their count ("Saved timetables 1,234"). The
  list drops under the header as a popover. Each row says when the timetable
  was saved and its term. Escape closes it and hands the
  keyboard back to its button; a click or focus elsewhere closes it, and so
  does opening a timetable from it. A dialog it opens (Copy, Delete) keeps it
  open underneath.
- **Its actions** (`#examRunActions`, only while a timetable is open): Add
  courses… (editors), the Improve menu (Fix with fewest moves, Optimize current
  timetable; only for a run with exams on its board) and the Export menu
  (Excel, Department files, Student data).

**A choice that waits says why.** An export that cannot run yet stays in its
menu and says why under its name, in the warning colour. Its name is muted and
the item keeps full strength, so the reason reads at 4.5:1. Excel and Student
data wait with `aria-disabled`: the keyboard reaches them, and a screen reader
reads the reason as their description. Chosen, they do nothing and the menu
stays open (Excel, as before, also says why on the status line and points to
Save). Department files stays disabled outright, so the keyboard passes it,
with the same reason under its name. The shared menus now follow this rule
(`ux-controls.js`, as in WAI-ARIA's menu pattern): an `aria-disabled` item can
take focus and never acts, and an item the page hides is passed over. No other
page has aria-disabled menu items. The Excel item keeps
`tabindex="-1"`: a link that waits has no address, and without one it could
not take focus.

**Focus after a menu choice.** The menu closes on a choice, so whatever the
choice starts hands focus back to the menu's button: Department files and
Student data when their dialogs close, and an Improve choice when it ends.

**The unsaved-changes tray** (`#examChangesTray`) is shown at the foot of the
board while the board differs from its saved run. The foot
(`#examBoardFoot`) also holds a refused action's message, above the tray.

- Its title counts the changes in words ("3 unsaved changes", Arabic in its
  own forms). A change with nothing to list on the board, such as a new name
  or a setting, reads "Unsaved changes". Under the title is the breakdown
  ("3 moved · 0 pin changes").
- It holds the quick metrics, the figures in view while editing (stage 3 left
  them to this stage).
- Its buttons:
  - **Review changes** opens the list of changes and moves the keyboard there.
  - **Discard** opens the saved timetable again, after asking.
  - **Save Changes** is the page's one filled button.
- **It is sticky, not fixed.** It stays at the window's foot while the board
  continues below, and stops under the board's end, so it never hides the last
  row. It rides above the band of the page's back-to-top button (fixed in
  the window's corner), at every width: the tray spans the board, so from
  1,200 px to about 1,850 px the button sat on it, beside Save.
- **Room is kept for it while it shows.** `<main>`, the page's scroller, takes
  `scroll-padding-block-end` from `--et-foot-block`: the foot's height, its
  gap from the window's edge and 8 px of air, which the script measures. What
  scrolls into view, the keyboard's focus or a found course, stops clear of
  the tray (WCAG 2.4.11).
- If it goes while it has the keyboard (Ctrl+Z from it), the keyboard goes to
  the board's heading.
- While a request runs, the header's actions and the tray wait with the rest
  of the editor (inert, `aria-busy`).

**Colour by** (the board's card colours) is a segmented radio group
(`#examReviewMode`, `name="examReviewMode"`) instead of a select;
`exam-review.js` reads the checked radio.

**Made while building stage 4.**

- **Undo, Redo and Live update stay in the sticky toolbar**, not in the header
  as on the canvas, because they are used while the board is scrolled. The
  toolbar is now short enough to stick in a short window, under its own rule
  (at most a quarter of the window's height).
- **Setup stays where it is** until stage 6 (setup in steps). There is no
  Setup button in the header yet.
- **Add courses is a button of its own**, not an Improve choice: it adds to the
  timetable rather than improving it.
- **The quick metrics are in the tray only.** While nothing is unsaved, the
  health strip shows the same figures.
- **Save keeps its label**, "Save Changes", which the tests and the help text
  name.
- **A template comment stays on its line.** Django prints a `{# #}` comment
  that runs past its line as page text; two did so here before review.
  `tests/test_template_comments.py` fails on one in any template. Two older
  ones, on the graduation pages, are listed as known until their own fix.

**Hooks added**, kept from here on like those in section 2:

| Hook | What it is |
|---|---|
| `#examRunHeader`, `#examRunTitle`, `#examRunSummary` | the run header, the timetable's name and its figures |
| `#examRunTerm` | the timetable's term and the running one, when they are not the same |
| `#examSavedCount` | the saved timetables' count on their button |
| `#examRunActions` | the header's actions (hidden with no timetable open) |
| `#examImproveAnchor`, `#examImproveBtn`, `#examImproveMenu` | the Improve menu |
| `#examExportAnchor`, `#examExportBtn`, `#examExportMenu` | the Export menu |
| `[data-menu-reason]` | why a waiting menu choice waits, under its name |
| `#examBoardFoot` | the board's foot: a refused action's message and the tray |
| `#examChangesTray`, `#examTrayTitle` | the unsaved-changes tray and its title |
| `#examReviewChangesBtn`, `#examDiscardBtn` | Review changes and Discard |
| `input[name="examReviewMode"]` | a Colour by choice |

**Tests.**

- `tests/frontend/exam-header-tray.test.cjs` runs in jsdom in English and
  Arabic, with the shared menus loaded and focus kept as a browser keeps it.
  It covers:
  - the header with and without a timetable open, its counts (one, and
    Arabic's dual), its term while another one is running, the saved count,
    renaming, and no Improve menu when no exam is on the board;
  - the switcher's ways to close;
  - the Export menu's waiting choices: reached, said, and doing nothing, and a
    hidden one passed over;
  - focus after an Improve choice;
  - the tray: its counts, Review changes, Discard, the tray leaving under the
    keyboard, and the busy state.
- `tests/frontend/exam-review.test.cjs` checks Colour by as a radio group, and
  that Clear hands the keyboard back to its checked radio.
- `tests/test_exam_header_tray_browser.py` runs in Chromium at 1440, 1152, 768
  and 390 px, in light, dark and Verdana, in English and Arabic. It checks
  that:
  - the header keeps its parts apart and folds;
  - the menus and the switcher open in the window and answer the keyboard;
  - the tray sticks, stops above the board's end and holds the one filled
    button;
  - what scrolls into view stops clear of the tray;
  - what waits reads at 4.5:1.

## 11. The exam side panel (stage 5)

**Opening it.** A click on a card opens the side panel (`#examInspector`) for
its exam, after the wait that tells a click from a double-click (a double-click
still pins). With a mouse, a card also has a Details button beside Pin and
Move: it opens the panel at once, and pressed again for the same exam it closes
it. Its `aria-expanded` follows the panel, and the card on show is outlined
(`.et-inspected`). Close and Escape inside the panel close it and give the
keyboard back to the card's Details button. On a touch screen, which draws no
Details button, the keyboard goes to the card; when the card is gone, to the
board. When the board is drawn again under a Details button, the keyboard
stays on that card's button. The panel closes by itself when its exam leaves
the board: another run opened, a new build, its course unticked. While a
request runs it waits with the rest of the editor (inert, `aria-busy`), and it
asks for no times until the builder is done.

**Where it sits.** The schedule workspace (`#examScheduleWorkspace`) is a size
container. Where it holds the board's narrowest week (the 88 px period column
and five 124 px days), the panel's 300 px and 16 px between, that is 1,024 px
(a 1,366 px window with the sidebar open), the panel docks beside the board
(`.et-schedule-layout.et-has-inspector`, two columns). It sticks 12 px below
the window's top, its foot clear of the back-to-top button's band, as the tray
is. Narrower, it lies over the board's end at the window's full height, 360 px
wide (the whole window at 600 px and less), and covers the last days until it
closes. Lying there:

- the board's foot keeps the unsaved-changes tray clear of it, so Save stays in
  view;
- the page's back-to-top button steps aside (`body.et-inspector-covers`). The
  button is fixed above the whole page, and the page's own layers sit under it.

**What it shows.**

- **The exam**: code and name, term and programmes, and its day and period
  (isolated left to right), or "Not placed" for an exam in the Overflow slot.
  Chips say what holds it: moved since the save, pinned, linked, in a locked
  cell.
- **Its actions**:
  - **Move…** opens the Move dialog, and closing the dialog gives the keyboard
    back to Move.
  - **Pin** works as the card's does (`aria-pressed`).
  - **Student list**, with its count, shows when the saved run has the exam's
    list.

  An action that cannot be taken stays reachable and says why (`aria-disabled`,
  with the reason as its description): Move for a pinned exam, Move and Pin in
  a locked cell, and Pin for an exam that is not placed.
- **The facts**:
  - students, with women and men when the sections' genders add up to the
    count;
  - seats used, as a share of the rooms' capacity;
  - rooms, and their buildings;
  - sections: all recorded, or how many are not.

  A figure the run never measured is a dash for the eye, with its reason for a
  screen reader.
- **Shares students with**: how many selected exams share its students, and
  how many of them sit at the same time or on the same day. Then the top five
  by shared students, with Show all for the rest.
  - Each row gives the exam's code, name, time and count, with a bar scaled to
    the largest.
  - Same time is in the danger colour, same day in the warning colour.
  - A row opens that exam in the panel.
  - **Show on the board** colours the board by this exam's shared students.
  - Without measured shared students it says so and lists nothing.
  - The counts are the last check's enrolments, which a move does not change;
    same time and same day follow the board as it is.
- **Other times**: the times the Move dialog ranks, from the same request.
  - Better and unchanged come first; the worse ones are folded ("Times that
    make the timetable worse (43)"), open when nothing is as good.
  - Choosing one moves the exam there as a drag would, in one Undo step, and
    the keyboard goes to its new time.
  - The ranking is asked for when the panel opens. After a board change it is
    asked for again 400 ms after the last change, so several edits in that wait
    send one request. An answer for an older board or another exam is dropped.
    A panel drawn again for the same board asks nothing more.
  - A pinned exam, a locked cell and a run whose course source needs review ask
    for nothing and say why.
  - The request is the Move dialog's, built quietly. When the setup cannot give
    it (a threshold out of range, a pin or link that needs review, a lock
    outside the timetable), the panel says why and the setup is left as it is:
    no status line, no section opened, no field focused, no editor drawn again
    under the keyboard. Move… still says it at the setup.
  - A failed request is not tried again by itself: the next board change, or
    opening the panel again, asks again.
- **Rooms**: each room with its sections, and its students of its seats.
  - With none, it says why: not placed; built without rooms; or no room yet,
    since the next check assigns one.
  - After board changes that are not checked, it shows the rooms from the last
    check, and says so.

**The Move dialog reuses the panel's ranking.** Opened for the exam the panel
holds, on the same board, the dialog lists the panel's times without a second
request.

**Made while building stage 5.**

- **Cards keep three lines**: code, name, then the count. The canvas had two
  (the code and the count, then the name). The count is the student-list link
  (the roster drawer), and with the panel docked a day column narrows to
  124 px, where the code and "615 students" do not fit on one line. This ends
  the deferral in section 7.
- **A card's buttons float with a mouse.** With a fine pointer they lie over
  the card's top corner while they show (hover or focus) instead of keeping a
  column of their own. So above 600 px the day columns' floor drops from 148 px
  to 124 px, which is what lets the panel dock at 1,366 px. On a touch screen
  the buttons keep their place and Details is not drawn: a tap on the card
  opens the panel.
- **Details is drawn in CSS.** Its icon is a mask on the button's `::before`,
  mirrored in Arabic, so the card's markup gains no HTML sink.
- **A narrow day head wraps.** The day's name and "Day 4" share a box
  (`.et-week-day-name`), so in a 124 px column, and in Arabic's longer words,
  "Day 4" drops under the name: the day's lock stays in its column, and no
  text runs under it.
- **One ranking, two views.** The panel and the Move dialog share the request
  (`requestMoveOptions()`) and the ranking (`rankedMoveOptions()`), so they
  cannot disagree.
- **The Student list button uses the drawer's own count**
  (`ExamRosterDrawer.rosterFor()`), and closing the drawer gives the keyboard
  back to the button that opened it.
- **Shared students come from Colour by's own model**
  (`examReview.snapshot()`), so the panel counts what the board colours.
- **The Students view's button moves down with a mouse.** Its shared-students
  button sat beside the name, where the floating buttons lie. With a fine
  pointer it sits beside the student count, at the card's end, and the name
  takes the card's width as in the other views.

**Hooks added**, kept from here on like those in section 2:

| Hook | What it is |
|---|---|
| `#examInspector` | the side panel (`hidden` while closed) |
| `.et-schedule-layout`, `.et-has-inspector` | the board and the panel side by side; the class is set while the panel shows |
| `.et-schedule-main` | the board's column |
| `[data-exam-details]` | a card's Details button |
| `.et-course.et-inspected` | the card the panel shows |
| `#examInspectorTitle`, `#examInspectorCode`, `#examInspectorName`, `#examInspectorMeta`, `#examInspectorWhen`, `#examInspectorState` | the panel's header |
| `#examInspectorMove`, `#examInspectorPin`, `#examInspectorRoster`, `#examInspectorActionNote` | its actions, and why one cannot be taken |
| `#examInspectorStudents`, `#examInspectorSeats`, `#examInspectorRoomCount`, `#examInspectorSections` | its facts |
| `#examInspectorShared`, `#examInspectorSharedMore`, `#examInspectorSharedBoard` | shared students, Show all, and Show on the board |
| `#examInspectorTimes`, `#examInspectorWorse`, `[data-inspector-option]` | other times, and the worse ones |
| `#examInspectorRoomList` | its rooms |
| `body.et-inspector-covers` | set while the panel lies over the board |
| `.et-week-day-name` | a day head's name and its place in the run |

**Tests.**

- `tests/frontend/exam-inspector.test.cjs` runs in jsdom in English and Arabic.
  It covers:
  - opening and closing, and focus;
  - the header and the chips;
  - the actions and their refusals;
  - the ranking: its request and answer, choosing a time, asking again after
    the wait, and dropping a stale answer;
  - a setup the request cannot be built from, said in the panel with the
    setup left as it is;
  - the dialog's reuse of the ranking, for the board it was ranked for only;
  - shared students, the facts, the rooms and the Student list button;
  - the busy state, and no request until the builder is done.
- `exam-timetable`, `exam-locks` and `exam-roster-drawer` follow the card click
  to the panel, Move to its own button, and the card's new button.
- `tests/test_exam_inspector_browser.py` runs in Chromium at 1440, 1366, 1152,
  768 and 390 px, in light, dark and Verdana, in English and Arabic. It checks
  that:
  - the panel docks, or lies over the board, by the workspace's width;
  - docked, nothing scrolls sideways and the panel sticks clear of the
    back-to-top band;
  - lying over the board, the tray and the back-to-top button stay clear of
    it;
  - the panel follows a resize;
  - on a phone (the day agenda since stage 7) a tap opens it as a sheet, and
    closing gives the keyboard to the card's Details button;
  - with a mouse, the Students view's button sits beside the count, clear of
    the floating buttons;
  - focus and Escape work;
  - its text reads at 4.5:1.
- `tests/test_exam_week_board_browser.py` checks the 124 px floor with a mouse
  above 600 px.

## 12. The setup in steps (stage 6)

**The steps.** The form for a new timetable is seven steps. Each step is a
section with a number and a heading:

1. Calendar (`#examConfigSection`).
2. Students (`#examScopeSection`). A sentence above Load Courses names the
   term the courses are of (`#examCoursesTerm`): the running one for a new
   timetable, its own for a saved one that is open, and a dash for one that
   does not say its term.
3. Courses (`#examCoursesSection`).
4. Fixed exam times (`#examPinEditor`).
5. Linked exams (`#examLinkEditor`).
6. Advanced (`#examOptionsSection`). This was a folded box; it is now open,
   like the other steps.
7. Locked days and periods (`#examLockEditor`). It shows only while a saved
   timetable is open, so it moved last, after the steps a new timetable needs.
   A new timetable takes over the locks of the saved one it is started from,
   but not from one of another term: the status line says that they stay with it.

CSS counters draw the numbers, so a hidden step takes no number and the steps
on show count 01, 02, … without a gap. Fixed exam times and Linked exams show
once courses are loaded. Every field keeps its id.

**The rail** (`#examSetupRail`) lists the steps on show. Each one links to its
section and says how it stands:

| State | Mark | When |
|---|---|---|
| done | a tick | the step is complete |
| needs attention | a mark and a red border | a Build would refuse it |
| a count | a pill | the step has entries, such as 171 selected courses |
| to do | a ring | the step is not started |
| optional | nothing | a Build needs nothing from the step |

A screen reader hears the same: "Courses, 171 selected", "Calendar, needs
attention".

How each step stands:

- **Calendar** needs attention when its fields would refuse a Build. It is done
  once the timetable is named, and to do before.
- **Students** is done once courses are loaded. It needs attention when the
  programs or student groups chosen would be refused.
- **Courses** gives the number selected. It needs attention when none is
  selected.
- **Fixed exam times**, **Linked exams** and **Locked days and periods** each
  need attention when an entry needs review. Otherwise each gives its count,
  or is optional when it has none.
- **Advanced** needs attention when the enrolment threshold is out of range.
  Otherwise it is optional.

A click on a step:

- scrolls its section to the top of the window, smoothly unless the reader
  asks for reduced motion;
- puts the keyboard on the section's heading;
- marks the step as the current one (`aria-current="step"`) for a second.

Scrolling marks the step being read. That is the last step whose section has
passed a line 160 px below the top of the window, or 30% of the window's
height when that is less. The last steps can never reach that line. So over
the page's last screen of scrolling, the line slides down to the bottom of the
window. Each of the last steps gets its turn, and at the end the last step in
view is current.

**The build summary** (`#examBuildPanel`) sits beside the form and holds Build.
It shows what a Build would make from the form as it stands.

- **Its state** (`data-state`):

  | `data-state` | The summary says |
  |---|---|
  | `load` | "Load courses to continue" |
  | `choose` | "Select at least one course" |
  | `check` | "Check the setup before building" |
  | `name` | "Name the timetable to build it" |
  | `ready` | "Ready to build", with "All set" |
  | `saved` | "A saved timetable is open", with the note on how a saved timetable changes |

- **The first thing Build would refuse**, in Build's own words. The summary
  runs Build's own checks, quietly and in Build's order: the programs and
  groups, the calendar fields, fixed exam times, linked exams, the threshold,
  then the locks.
  - The summary and Build cannot disagree: `firstBuildProblem()` calls the
    readers Build calls, and `buildLocksProblem()` is shared with
    `validatedBuildLocks()`.
  - A missing name is not a refusal here. It is the next step.
- **A calendar**: a small box for each exam day and a bar for each period in
  it.
  - When the days are week days (`W{n}-{Day}`), the boxes sit in week rows
    under Sun to Thu, and days outside the run are left blank. Otherwise the
    days run in one row.
  - Fixed exam times and locked periods are marked, with a key.
  - The line below reads, for example, "5 days × 3 periods = 15 exam periods".
    The calendar is an image (`role="img"`) whose label says it in words:
    the exam days, the weeks they span (when they sit in weeks), the periods a
    day, and how many periods are fixed or locked.
- **Four figures**:
  - Courses: the courses selected.
  - Seats: the sum of their enrolments.
  - Exams a period: the selected exams, with linked exams counted once, over
    the exam periods.
  - Daily target: per student.
- **What holds the timetable**:
  - Fixed exam times.
  - Linked exams.
  - Locked: shown only when something is locked.
  - Programs: "All 12", or "3 of 12".
  - Student groups.
  - Shuffle.
- **Build** (`#buildBtn`), full width, and a line under it: "Build saves a new
  timetable. No saved timetable changes." The line is hidden while a saved
  timetable is open.

The status line a screen reader hears (`#examBuildSummary`) is unchanged.

The rail and the summary are drawn again once after any change: one microtask
takes all the changes made together. A figure is rewritten only when its value
changes.

**Show** is a segmented control (`#courseVisibility`, a radiogroup labelled
"Show") instead of a select. Its choices are All, Selected, Not selected and
Online, each with its count of the loaded courses. The counts follow the
ticks; a search narrows the list, not the counts.

**Periods are chips**: the period's number, its start and its end, and remove.
A time field is as wide as "HH:MM" in its own font. With a touch screen the
fields and the remove button are 44 px. On a phone the periods stay one row
each, across the width.

**Where it sits.** The setup is a size container (`et-setup`), so the sidebar
changes the layout as the window does.

| Setup width | Window (sidebar open) | Layout |
|---|---|---|
| 1,088 px and wider | 1,440 px (1,107 px setup) | three columns: the rail (184 px), the form and the summary (288 px). The rail and the summary stick 12 px below the top of the window, the summary clear of the back-to-top button's band |
| 904 px and wider | 1,366 px (1,033 px setup) | two columns: the form, and the summary (280 px) sticking. The rail runs across the form's top |
| narrower | 1,152 px (863 px setup) | one column: the rail across the top, scrolling sideways when it does not fit, and the summary after the form. From 640 px the summary puts its calendar beside its numbers |

The form is a container too (`et-setup-form`):

- from 760 px it shows the programs in six columns;
- under 700 px, and above phone widths, the fields and the course rows are
  compact.

**Made while building stage 6.**

- **A missing name is the next step, not a problem.** Checked as a refusal, it
  opened the setup with a red message before anything was typed. Instead the
  state says "Name the timetable to build it", and Calendar stays to do.
- **Build stays enabled.** When the setup is not ready, Build says why and
  takes the keyboard to the field, as before. The summary says the same thing
  beforehand.
- **The hint says what is always true.** The plan's hint said a build runs in
  the background and can be stopped. That holds only while background jobs are
  on (`EXAM_JOBS_ENABLED`). What always holds is that a Build saves a new run
  and changes no saved one.
- **Advanced is open.** Its fields fit in one row, and a folded box hid the
  shuffle that the summary reports.
- **Time fields are sized by their own font**: `6ch` for a time's digits, or
  `3.7em` for the letters of "HH:MM", whichever is wider. Arabic sets a larger
  type, and the fixed 66 px cut the last digit off. Where Inter is missing, Noto
  Kufi Arabic and Segoe UI draw H and M wide beside the 0, so `6ch` alone cut
  the placeholder's last M.
- **Figure values share a line.** When an Arabic label wraps, each value still
  sits at the foot of its tile.
- **Programs and Student groups have a row each.** "All 12 · Female, Male"
  wrapped in the 288 px summary.

**Hooks added**, kept from here on like those in section 2:

| Hook | What it is |
|---|---|
| `#examSetupRail`, `[data-setup-step]` | the rail and a step in it; `data-state` is `done`, `problem`, `count`, `todo` or `optional`, and `data-count` gives the count |
| `[data-step-state]` | how a step stands, shown and spoken |
| `#examConfigSection`, `#examScopeSection`, `#examCoursesSection`, `#examOptionsSection` | the steps' sections, with `#examPinEditor`, `#examLinkEditor` and `#examLockEditor` |
| `#examCoursesTerm` | the term the courses in the setup are of |
| `#examBuildPanel` | the build summary; `data-state` is `load`, `choose`, `check`, `name`, `ready` or `saved` |
| `#examBuildState`, `#examBuildPill`, `#examBuildProblem` | the state line, "All set", and the first refusal or the saved note |
| `#examBuildCalendar`, `#examBuildDays` | the calendar and its line |
| `#examBuildCourses`, `#examBuildSeats`, `#examBuildPerPeriod`, `#examBuildTarget` | the figures |
| `#examBuildPins`, `#examBuildLinks`, `#examBuildLocksRow`, `#examBuildLocks`, `#examBuildPrograms`, `#examBuildGroups`, `#examBuildShuffle` | what holds the timetable |
| `#courseVisibility`, `[data-course-show-count]` | Show (a radiogroup) and its counts |

**Tests.**

- `tests/frontend/exam-setup.test.cjs` runs in jsdom in English and Arabic.
  Build never runs: a fake endpoint answers every request. It covers:
  - the rail: the seven steps in order, each linked to its section, and the
    steps a fresh page hides;
  - every state of every step, shown and spoken, in Arabic's words too;
  - the summary's states, a saved timetable open among them;
  - every figure and what holds the timetable, the Locked row included, and
    Programs and Student groups as soon as their chips arrive;
  - the calendar: week rows under Sun to Thu, the days outside the run left
    blank, fixed and locked periods, and its spoken label;
  - Show: a radio group whose counts follow the ticks and ignore the search;
  - a click on a step: the section to the top, the keyboard to its heading,
    the step marked current, and reduced motion;
  - the summary's problem, word for word what Build says, for the calendar, a
    fixed exam time and a lock;
  - that only what changed is drawn again.
- `tests/test_exam_setup_browser.py` runs in Chromium at widths from 1440 down
  to 360 px, in light, dark and Verdana, in English and Arabic. It checks
  that:
  - the setup takes three, two or one columns by its own width, and the
    summary's figures take one or two;
  - the rail and the summary stick 12 px below the window's top, the summary
    clear of the back-to-top band;
  - nothing scrolls sideways, in the design's font or in Verdana;
  - with a mouse, a period's fields hold their times and "HH:MM";
  - by touch, the period fields and the rail's links are 44 px;
  - in a row of figure tiles, every value ends on one line in Arabic;
  - the rail and the summary read at 4.5:1 in light and dark;
  - the rail follows the scroll down to the last step, and a click on a step
    takes the keyboard to its heading.
- Every test was checked by breaking the code: 82 jsdom and 34 Chromium
  mutations, each caught.

## 13. The phone day agenda (stage 7)

**When it is drawn.** At 600 px or less, `#schedGrid` shows one exam day at a
time instead of the board, and `#schedGrid.et-agenda` marks it. 600 px is the
page's phone width: the side panel becomes a sheet there too. A landscape
phone (844 px) keeps the board. `matchMedia('(max-width: 600px)')` decides.
One layout is in the page at a time: crossing 600 px draws the other one from
the run in hand. jsdom has no `matchMedia`, so the jsdom suites see the board
unless a test provides one.

**What it shows.**

- **The days**: a strip of tabs (`.et-agenda-days`, a tab list) that sticks to
  the top of the page while the day scrolls. A tab gives the short weekday,
  the day's number through the run, and one bar for each period, shaded as in
  the period overview. A week's first day sits a little apart. A dot marks a
  day that holds a search match. The strip scrolls sideways (right to left in
  Arabic) and keeps the chosen tab in view.
- **The chosen day**: "Sunday · day 1", "Week 1 of 3", the day lock, and the
  day's exams, seats and invigilators as in the board's day head.
- **Each period**: its times, "2 exams · 621 seats" or "No exams", its lock,
  then its exams as full-width cards in one column.
- **Exams not placed**: the "Not placed" strip after the day.
- The period overview is hidden: the tabs' bars stand in for it.

**A tap opens the panel.** A tap on a card opens the side panel at once (the
board waits 500 ms for a double click). Pin and Move are in the panel. The
agenda has no drag and no double-tap pin. A card keeps only Details: on a
touch screen it is hidden until it has the keyboard's focus, and with a mouse
it shows on hover. Closing the panel gives the keyboard back to that Details
button.

**The day is kept.** The chosen day stays while the same run is open: Undo,
Check and Discard keep it. Another run opens on its first day with exams.
When the agenda is drawn while a card has the keyboard's focus, it opens on
that card's day. Find, the panel's links, the matrix and the Move dialog
switch to the exam's day. Turning the phone keeps the day in view: the
board opens at the agenda's day, and the agenda opens on a day the board
showed: its own day if that was still in the window, else the first one that
was. An observer keeps which cells were in the window, because a change of
width is reported only after the page has flowed again. A card whose Pin or
Move had the keyboard when the phone turned gives it to its Details button.

**The keyboard.** The strip is one tab stop. The arrow keys move to the next
or the previous day (mirrored in Arabic) and wrap round; Home and End go to
the first and the last day. The day follows the focus. What the keyboard
brings into view in the day stops below the strip, not under it (its height
is measured, as `--et-agenda-strip-block`). A window too short to hold a card
between the strip and the tray keeps the card below the strip, and the tray
covers its foot.

**Made while building stage 7.**

- **600 px, the page's phone width.** A landscape phone has room for the
  board.
- **One layout in the page, not two with one hidden.** The hooks then always
  name what is on screen, and nothing is drawn twice.
- **Cards keep Details only.** Pin and Move are in the panel. A touch screen
  has no hover, so a tap on the card is the way in.
- **No column lock.** A period locked in every week belongs to the board; the
  agenda locks a day or one of its periods.
- **Seats, not students**, as in the board's day heads.
- **The chosen tab is marked like the setup's current step**: an accent
  border, tint and ring. The mockup filled it with ink, which hid its period
  bars.
- **The roster link moves to the end of the code row**, so the name takes the
  card's width.
- **The health strip keeps its phone layout.**
- **The tray's figures lose their change line on a phone.** The tray was
  about 212 px high; it is now 178 px. The change is still spoken: it stays in
  each figure's text for a screen reader.
- **The help speaks of a tap**: "Tap an exam to open its details, where Move
  and Pin are." The board's wording (drag, double-click) is hidden on a phone.
- **Seen, fixed in stage 8.** From 768 px the board's toolbar sticks, and a
  card the keyboard brought into view from above could stop under it (the
  margin was 8 px). Stage 8 gives the board the agenda's fix, a margin as tall
  as what sticks (section 14).

**Hooks added**, kept from here on like those in section 2:

| Hook | What it is |
|---|---|
| `#schedGrid.et-agenda` | the board drawn as the day agenda |
| `[data-agenda-day]` | a day's tab; `aria-selected="true"` marks the chosen day |
| `[data-agenda-panel]` | a day's panel; only the chosen one is shown |
| `[data-agenda-hit]` | a tab's search-match dot |
| `.et-agenda-period[data-day][data-period]` | a period of the day, the agenda's board cell; `data-locked` is `true` or `false` |
| `.et-help-board`, `.et-help-agenda` | the help's wording for the board and for the agenda |

**Tests.**

- `tests/frontend/exam-agenda.test.cjs` runs in jsdom in English and Arabic,
  with a `matchMedia` the test turns. It covers:
  - the agenda in place of the board, and the board when the query does not
    match;
  - what the tabs, the day's title, its week line and its periods say, and
    counts of 1, 2, 3 and 11 exams in the right form;
  - every placed exam in one period of one day, and the exam with no time in
    the strip after the days;
  - the tabs by click and by keyboard;
  - the cards: no drag, Details only, the panel at once, and no pin on a
    double click;
  - the day kept through Undo, Check and Discard, and another run opening on
    its first day with exams;
  - Find, the panel's close and the matrix showing the exam's day;
  - the search's marks on the tabs;
  - the period and day locks, and no column lock;
  - turning the phone both ways, the keyboard handed to Details when Pin or
    Move had it, and a move made on the board shown on the agenda.
- `tests/test_exam_agenda_browser.py` runs in Chromium at 390 and 360 px, in
  light, dark and Verdana, in English and Arabic, on a touch screen and with a
  mouse. It checks that:
  - only the strip scrolls sideways, and no card's text spills;
  - the strip sticks and stays on top;
  - touch targets are 44 px;
  - the texts read at 4.5:1;
  - a tap opens the panel at once as a sheet, and closing returns to Details;
  - a move made in the panel shows its new day above the tray;
  - turning the phone keeps the day;
  - a mouse at 560 px shows Details on hover, and no card drags;
  - what the keyboard reaches in the day or among the exams not placed, and a
    card given the focus, stop below the strip, a taller strip too;
  - Find gives the keyboard to an exam of another day;
  - the arrow keys, Home and End step through the tabs, mirrored in Arabic.
- The board's Chromium suites run their board cases at 601 px, its narrowest,
  and meet the agenda at 390 px. There the tray's move goes through the panel,
  the side panel's phone case finds Details only, linked exams and locks are
  measured a day at a time, a refused lock and a refused Move are said in
  view, and a day's tab brings its head in below the strip.
- Every test was checked by breaking the code: 37 jsdom and 38 Chromium
  mutations, each caught.

## 14. The final sweep (stage 8)

**Dead CSS out.** Every class and id that `page-exam-timetable.css` and
`page-exam-rosters.css` name was looked for in the templates, the page
scripts and the Python. Both pages that load the timetable's stylesheet were
searched: the exam timetable and the Student lists (`main.exam-builder-page`).
A rule went when nothing on those pages can match it, and a declaration went
when a later rule of the same selector always overrides it.

- **Bootstrap leftovers**: `.form-text`, `.form-check`, `.form-check-input`
  and `.text-primary`. Other pages have them, but no element of these two.
- **`.et-online-label` and `.et-online-dot`**: the page draws
  `.et-online-badge` only.
- **The four `.et-room-tag.et-calculation-stale` rules**: no page draws room
  tags any more.
- **The board's phone floors**: the 172 px day column, and the 198 px period
  column and its cells, at 600 px and less. Since stage 7 the day agenda is
  drawn there, with no table. The mouse's 124 px floor no longer needs its
  `min-width: 601px`.
- **Overridden**: the job detail's muted colour, the Move dialog title's large
  size and 20 px bottom margin, and its actions' 24 px top margin. Also
  `#matrixPanel`'s background in the first rule, which it shares with the page
  for the tokens: the page's background now has a rule of its own.
- **Kept**: the roster flags (`et-flag--clash`, `--sameday`, `--unrecorded`)
  look unused but are built in `exam-roster.js`, and `[data-placement="above"]`
  is set through `dataset`.
- `check_css_collisions.py` flagged four of these. Its baseline loses them
  (150 entries to 146), and this file has none left.

**The stuck toolbar.** From 768 px the board's toolbar sticks at the window's
top. A card the keyboard brought into view from above could stop under it:
the margin was 8 px. While the toolbar sticks, the board now keeps a margin as
tall as the toolbar (`--exam-toolbar-block`, measured with the board's other
sizes), as the agenda does below its strip. Find's centred exam now centres
in the part of the window below the toolbar.

**The proof that nothing else changed.** Every element's computed style, with
its `::before` and `::after`, was read in Chromium. That was done in English
and Arabic, light and dark, at 1440x900 and 390x844, with reduced motion, on
two servers over one copy of the local database.

- **The other pages.** The timetable workspace, its split view, the MRI view
  and the dashboard, each with the sidebar, were compared before the redesign
  (master at `e91f4f1`) and after it (stages 1 to 8): 32 page views, 0
  changes. In the split view, 16 course cells take one of two colourings
  from one load to the next, in light mode and in dark. That happens on
  master too (two colourings on each side, over four loads in dark mode and
  six in light), so it is not a change.
- **The exam page and the Student lists**, before and after the dead CSS
  went. A saved run of 71 exams was used: the 172-exam run's page has about
  39,000 elements, too many to read whole.
  - Two snapshots before the change match each other exactly.
  - At 1440 px nothing changed.
  - At 390 px the only difference is the two removed variables. `#schedGrid`
    still passed them down to the day agenda, where nothing reads them. With
    their old values put back in the measure, every element matches.
  - Moving the page's background out of the shared rule changed nothing.
- The computed style lists custom properties in no fixed order from one load
  to the next, so each element's properties are sorted before they are
  compared.

**Tests.**

- The header and tray suite (Chromium) gains a case at 1440x640 and 768x720,
  in English and Arabic. A card's button that Shift+Tab goes back to, and a
  card given the focus, each stop at least 6 px below the stuck toolbar, room
  for the focus ring, with nothing over them.
- The jsdom Find case checks the measured room: 140 px for a toolbar that
  sticks, none for one too tall to stick.
- Each was checked by breaking the code, and each of 7 mutations was caught:
  the room never measured, kept when the toolbar does not stick, or measured
  on the toolbar; no margin, or no air; buttons or cards left out.
