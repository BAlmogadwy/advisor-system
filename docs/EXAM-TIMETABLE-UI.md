# Exam timetable UI

How `/exam-timetable/` works on screen, what its tests and its script rely on, and which
decisions hold. How every page looks is in [DESIGN-GUIDE.md](DESIGN-GUIDE.md); this is about
this page only.

It was built in eight stages in December 2026 (section 3) and took the look of all pages in
January 2027. That changed where things stand, not what they do.

## 1. Principles

1. **One page, one address.** The setup, the board and the conflict matrix are views of it. One
   is shown at a time.
2. **The app's design system first.** Buttons, menus, tabs, panes, notes and dialogs come from
   `static/css/global.css` and the shared `ux-*` parts. `page-exam-timetable.css` holds the
   layout and what only this page has, never a second look for a shared control.
3. **One filled button a view**: Build in the setup, Save changes over the board. A dialog has
   its own.
4. **The screen never writes the data.** What a screen shows (a course name in title case, a
   colour, a day in words) is for display only. Requests, saved runs, pins, links and exports
   keep the stored values.
5. **Both themes, both languages, every width**: light and dark, English and Arabic (right to
   left), from a wide window down to a phone of 320 px.
6. **Saved online timetables are department work** (owner, 2026-09-27). No review ever builds,
   checks, saves, moves, pins, copies or deletes one. Live checks are read-only.

## 2. What must not change

The tests and the page script find things by these hooks. Keep them, with the same meaning.

| Hook | What it is |
|---|---|
| `main[data-view]`, `main[data-run]` | the view on show (`setup`, `board`, `matrix`), and whether a timetable is `open` or `none`; `showExamView()` sets both |
| `[data-day][data-period]` | a period of a day: a cell of the board, a section of the phone's agenda |
| `[data-board-row]` | a row of the board: the day, `W{n}\|{period}` in a week, or `OVERFLOW` |
| `th[data-board-day]` | a day's head |
| `.et-course[data-course]` | an exam's card |
| `.et-open[data-exam-details]` | the one button of a card: it opens the side panel |
| `.et-course.et-moved`, `.et-pinned`, `.et-inspected` | moved since the save; its time is fixed; open in the panel |
| `[data-lock-day]`, `[data-lock-period]`, `[data-lock-column]` | the locks of a day, of a period, and of a period on every day |
| `.et-link-group[data-link-group]` | linked exams in one frame |
| `.et-unplaced` | exams the build found no time for |
| `[data-health]`, `[data-health-value]`, `[data-health-change]`, `[data-health-said]` | a figure, its number, its change, and its words for a screen reader |
| `[data-open-drill]`, `[data-drill]` | what opens the cases behind a figure |
| `[data-setup-step]`, `[data-step-state]` | a part of the setup, and how it stands |
| `[data-inspector-option]`, `[data-inspector-peer]` | a time and a course in the side panel |
| `[data-agenda-day]`, `[data-agenda-panel]` | a day's tab on a phone, and its day |
| `[data-menu-reason]` | why a menu choice waits, under its name |
| every element id | `saveLoadedBtn`, `kpiDrill`, `schedGrid`, `exportXlsx`, `examStudentDataBtn`, … |

Behaviour that stays exactly as it is:

- Day labels (`W1-Sun`, …) come from `generateDayLabels` and `examDayIdentity`.
- **Save changes** overwrites the opened saved timetable, guarded by its revision.
- A manual move is never refused for a clash: it is saved and shown.
- A lock freezes time only.
- Requests and their payloads, saved runs and every export (Excel, department files, student
  data) are unchanged by any display rule.

## 3. Stages

| # | Stage | Where |
|---|---|---|
| 1 | Shared buttons; course names in title case | #327 |
| 2 | The board as weeks | #328 |
| 3 | The latest check's figures and the overview of the periods | #330 |
| 4 | The header's menus and the unsaved changes | #331 |
| 5 | The side panel of an exam | #333 |
| 6 | The setup in parts, with what a Build would make | #334 |
| 7 | One day at a time on a phone | #335 |
| 8 | Dead rules out | the pull request after #335 |
| 9 | The look of all pages: one bar, lines instead of boxes, a card of one line | January 2027 |

## 4. Decisions

Of the owner (2026-12-05), and still so:

- Built in place, with no switch between an old and a new page.
- Clicking an exam opens its side panel. **Move…** keeps its dialog.
- Course names in title case, on screen only.
- The app's shared buttons everywhere on the exam screens.
- Weeks only for a run of more than five days whose labels are all week days. Any other run
  keeps a row for each day.
- The invigilators of the latest check are on the screen: the run's total in the line of
  figures, each day's in its head. The other times of an exam are not ranked by them
  (2026-11-16).

Of stage 9:

- **A card is one line**: the code, the marks of what holds the exam, and one number. The name
  is in the side panel, on a phone in the card, and in the card's own name for a screen reader.
  So fifteen days of a real timetable fit one window.
- **Pin, Move and the student list are in the side panel**, not on the card. A double-click
  still pins and a card is still dragged.
- **Save changes stands beside the timetable's name**, not at the board's foot, and what is
  not saved yet opens beside it.
- **Setup is a view**, so a saved timetable's setup is one tab away and never pushes the board
  down.
- **Pink is for a clash only.** The colours of sizes, terms and shared students never use it.

## 5. Course names on screen

The registrar's catalogue writes names in capitals ("PROGRAMMING II").
`courseDisplayName()` in `static/js/shared-utils.js` returns the name a screen
shows ("Programming II"). `course_name()` in Python says the same:

- Only a name whose letters are **all capitals** changes. A name with any
  lower-case letter was typed by a person and stays as written. Arabic has no
  capitals and stays as written.
- Whitespace is tidied in every name (the catalogue holds tabs and double
  spaces), also inside a bracket.
- Kept in capitals: Roman numerals I to XII, a short list of acronyms
  (`COURSE_NAME_CAPITALS`: the catalogue's own, such as AI, IT and SQL, and
  common computing ones that are never English words, such as HTML and TCP/IP)
  and any word with a digit (QZ101, 3D). An acronym missing from the list shows
  in title case ("Html"); the fix is one word in the list, with a test case.
- Small words (a, and, of, the, …) are lower case, unless they open the name,
  end it, or follow a colon, an opening bracket or a dash between words.
- Everything between words (hyphens, "&", brackets, full stops) is kept.

Where it is used: the cards' names, the cases behind a figure, the course list, Add courses,
the pickers of fixed times and links, the list of unsaved changes, the Move dialog's title, the
side panel, the roster drawer, the student-data dialog's course list and the Student lists page.

Where it is never used: `data-course-name`, search text, build, check and save
requests, saved runs, pins and links as stored, and every export.

Tests: `tests/frontend/course-display-name.test.cjs` (the rules, on the
registrar's own names) and the exam suites (shown names on screen, stored names
in requests).

## 6. Buttons

- Every `.btn` is the app's button, with its sizes, edges, focus ring and off state.
- The page's own small buttons are the locks, a card's button, the marks of a picker and the
  days of the overview. Each has its rule in the page's sheet and 44 px on a phone.
- **Exports** are choices of the Export menu; `tests/test_export_buttons.py` guards the buttons
  that wear `btn-export` on these screens.
- **What waits says why.** See section 10.

## 7. The board

**The weeks.** A run of more than five days whose labels are all the setup's week days
(`W1-Sun` … `W3-Thu`) is drawn one table a week: days across, Sunday to Thursday (right to left
in Arabic), periods down. Any other run has a row for each day and its periods across.
`examBoardWeeks()` decides; `#schedGrid.et-board-weeks` marks the weeks.

- A week's first line: "Week N", then each day with its number of exams, its seats and, beside
  the sign of a person, its invigilators at the latest check. No word of it is cut. In narrow
  columns the invigilators leave all the days together (`updateExamGridGeometry()`), then the
  seats. The head's title has the whole line. A row of a day has them under the day's name.
- A weekday outside the run is a quiet empty column without `data-day`, so it takes no drop.
- The weeks share the window's height. Where that is not enough the board scrolls by itself and
  the days of the week on show stay at its top. In a window too narrow or too low for that, the
  page scrolls and the days stay under the bar.
- Exams without a time wait in one line under the weeks, always in view.

**A card** is 22 px high, 36 px for a finger. Its period decides how many stand side by side,
one to four (a container query on the cell). It says the code, its marks (fixed, linked, in a
locked period, online, no section recorded), and its students. While the cards are coloured by
shared students or by term, that number stands for the students. Where a narrow card has no room
for the number, the number drops out whole; it is never cut.

- A dot before the code: the exam has moved since the save.
- Linked exams stand in one frame with the link's sign, whose label names them.
- A pink ring with a warning sign: students have two exams at this time. Orange: it shares
  students with the exam that is open. A green period: the open exam could go there without a
  clash. The key of the last two stands in the line of tools while an exam is open.

**Pointer and keyboard.** A click opens the side panel, after the wait that tells it from a
double-click. A double-click fixes the exam's time or frees it. A card is dragged to another
period; while it is, the periods that would refuse it say so. The card has one button over it,
for the keyboard. What is refused (a locked period, a fixed exam) is said at the board's foot,
wherever on the board it happened.

**Locks.** A lock of a day is in its head, a lock of a period in its cell, and a lock of a
period on every day beside its time. One that is off shows when the pointer is on the ground of
its cell or the keyboard is on it, and faintly all the time for a finger. What is locked is
hatched, and framed in high contrast.

**The line of tools** over the board: Find ("/"), Colour by (size, study term, shared students,
none) with its key, whether the figures are those of the board as it stands, Check changes, and
behind "⋯" the switch that checks every change by itself and the help.

**The line under it** counts what holds exams where they are: fixed times, links and locks, each
with what needs review. It is there only while there is something.

**Redrawing.** The view is held in place by a row's `data-board-row`. `observeExamGrid()` watches
the sizes of what sticks, so what the keyboard brings into view stops clear of it.

**Tests.** `tests/frontend/exam-week-board.test.cjs`, `exam-locks.test.cjs`, `exam-linked.test.cjs`
and `exam-review.test.cjs` (jsdom), and the `_browser.py` suite of each in Chromium.

## 8. Checks for every change

- The exam suites in jsdom, in English and Arabic: exam-timetable, exam-review,
  exam-student-export, exam-linked, exam-locks, exam-add-courses, exam-week-board,
  exam-health-strip, exam-header-tray, exam-inspector, exam-setup, exam-agenda, exam-rosters and
  exam-roster-drawer. exam-timetable alone needs 3.4 GB of memory.
- The browser suites: `tests/test_exam_*_browser.py`. `test_exam_page_browser.py` lays out every
  view at every width. They share `tests/exam_page_browser_case.py`, which makes the saved run
  and opens the page.
- The guards: export buttons, HTML sinks, sizes of type, contrast, heavier rules of another
  sheet, comments in templates.
- Pictures of the page against a copy of the local database, never an online timetable, in both
  languages and both themes.
- Every new test is tried by breaking the code and watching it fail.

## 9. The figures and the periods

**The figures** (`#examHealthStrip`) stand in the line of the views: courses, clashes, students
over the daily limit, students with two or more exams a day, seats used, invigilators and room
problems, all of the latest check.

- A figure with cases behind it is a button. It opens them between the notes and the board
  (`#kpiDrill`); closing them gives the keyboard back to what opened them.
- A change since the saved run stands after the number: "−2" in the colour of better, "+7" in
  the colour of worse, seats and invigilators in grey. In words for a screen reader.
- Where the line is too narrow, whole figures leave it (`fitHealthStrip()`): courses first, then
  invigilators, then seats. Room problems, while there are any, never leave, and the status is
  never cut short. On a tablet and a phone the figures have a line that a finger moves sideways.
- While changes wait for a check, the figures are quiet and read "Last checked, changes
  pending".
- What a saved run never measured is a dash, read as "Not calculated". A run built without rooms
  has no seats and no room problems to count, and no invigilators anywhere.

**All figures** (`#examSummaryDetails`) is behind the timetable's status at the line's end: the
status with its flags, every figure of the check, and the overview of the periods. Here are the
seats behind the percentage, the invigilators of the men's and of the women's rooms, and the most
that one day needs.

**The overview** (`#examPeriodOverview`) shows how full every period is. A day is a button with a
bar for each of its periods, in the order of the board.

- A bar's shade counts the period's seats, one seat for each student in each exam, in six steps
  of one blue: from 1, 150, 300, 450, 600 and 800. A period without exams is an outline; one with
  an exam of unknown size is hatched and read as "seats not known".
- The line under it names the busiest and the quietest period.
- Choosing a day brings its head into view on the board and gives it the keyboard.

**Tests.** `tests/frontend/exam-health-strip.test.cjs` and
`tests/test_exam_health_strip_browser.py`.

## 10. The bar

With a timetable open, the bar has its name, the saved timetables behind a chevron, and at its
end what can be done with it as a whole.

- **The name** (`#examRunTitle`) is the one in the setup as it is typed, else the saved one.
  With none open it is "New timetable".
- **The saved timetables** (`#examHistoryDetails`): the open one's facts, the list with a day in
  words ("1 January 19:14", the year only when it is another one) and a way to a new timetable.
  The raw time stays in `<time datetime>`. The server says the words (`when_saved()` in
  `core/services/exam_run_store.py`). A dialog the list opens (Copy, Delete) keeps it open
  underneath.
- **Its term** (`#examRunTerm`) is named only when another term is running, with both terms.
  Nothing is taken away from such a timetable: it is checked, changed, saved and exported with
  the students of its own term. A new timetable is for the running one.
- **What is not saved** (`#examChangesTray`): "3 unsaved changes" beside Save changes. It opens
  the saved and the checked figures, each change with where the exam was and is, and Discard
  changes, which asks first. A change with nothing to list (a name, a setting) reads "Unsaved
  changes".
- **Undo and Redo**, also Ctrl+Z and Ctrl+Y.
- **Add courses…**, **Improve** (Fix with fewest moves, Optimize current timetable) and
  **Export** (Excel, Department files, Student data). Each of the first three saves a new
  timetable. Improve is there only for a run with exams on its board.

**It folds by its own width** (`et-bar`), since the menu beside it may be wide or narrow. First
the two terms go under the name, then the page's own name goes, and at 820 px the bar has two
lines: the name with Save, and under them the rest. A bar of two lines scrolls away with the
page, and the days of the week stay.

**A choice that waits says why.** An export that cannot run yet stays in its menu and says why
under its name, in the warning colour. Excel and Student data wait with `aria-disabled`: the
keyboard reaches them, and a screen reader reads the reason as their description. Chosen, they do
nothing and the menu stays open. Department files is switched off outright, so the keyboard passes
it. The Excel item keeps `tabindex="-1"`: a link that waits has no address, and without one it
could not take focus.

**Focus after a menu choice.** The menu closes on a choice, so whatever the choice starts hands
focus back to the menu's button: Department files and Student data when their dialogs close, an
Improve choice when it ends.

**The small panels** (`details.et-pop`) close on a press or a focus elsewhere and on Escape, which
gives the keyboard back to their button. Each is as tall as the window has room for under it
(`--et-pop-room`) and scrolls by itself.

**A template comment stays on its line.** Django prints a `{# #}` comment that runs past its line
as page text. `tests/test_template_comments.py` fails on one in any template.

**Tests.** `tests/frontend/exam-header-tray.test.cjs` and
`tests/test_exam_header_tray_browser.py`.

## 11. The side panel

**Opening it.** A click on a card opens the panel (`#examInspector`) for its exam. Close and
Escape close it and give the keyboard back to the card's button, or to the board when the card is
gone. It closes by itself when its exam leaves the board. While a request runs it waits with the
rest of the editor (inert, `aria-busy`) and asks for no times until the builder is done.

**Where it stands.** From 1,025 px it is beside the board, 296 px wide, and scrolls by itself
under its own head. In a lower window the page scrolls and the panel stays in the window. Narrower, it lies
over the board's end at the window's height, 340 px wide, and over the whole window at 600 px and
less (`body.et-inspector-covers`; the back-to-top button steps aside).

**What it shows.**

- **The exam**: code and name, term and programs, its day and period or "Not placed", students
  (women and men when the sections' genders add up), seats used, rooms and sections. A figure the
  run never measured is a dash with its reason for a screen reader. Under them what holds it:
  moved since the save, fixed, linked, in a locked period.
- **Its actions**: Move…, Pin and, when the saved run has it, the student list. One that cannot be
  taken stays reachable and says why (`aria-disabled`, with the reason under the buttons): Move for
  a fixed exam, Move and Pin in a locked period, Pin for an exam without a time.
- **Other times**: those the Move dialog ranks, from the same request.
  - Better and unchanged come first. The worse ones are folded, and open when nothing is as good.
  - What a time changes is said with the number after its words: "Students with 2+ exams in a
    day −4".
  - Choosing one moves the exam there as a drag would, in one Undo step.
  - The ranking is asked for when the panel opens, and again 400 ms after the last change of the
    board. An answer for an older board or another exam is dropped.
  - A fixed exam, a locked period and a run whose course source needs review ask for nothing and
    say why.
  - When the setup cannot give the request (a threshold out of range, a link that needs review),
    the panel says why and the setup is left as it is.
  - A failed request is not tried again by itself.
- **Shares students with**: the courses it shares the most with, each with a bar and its count,
  in pink at the same time and in amber on the same day. A row opens that exam. **Show the numbers
  on the board** colours the board by this exam's shared students. The counts are the last
  check's enrolments; same time and same day follow the board as it is.
- **Rooms**: each room with its sections and its students of its seats. With none, it says why.
  After changes that are not checked, it shows the rooms of the last check and says so.

**One ranking, two views.** The panel and the Move dialog share the request
(`requestMoveOptions()`) and the ranking (`rankedMoveOptions()`), so they cannot disagree. Opened
for the exam the panel holds, on the same board, the dialog asks nothing again. Shared students
come from Colour by's own model (`examReview.snapshot()`), and the student list's count from the
drawer (`ExamRosterDrawer.rosterFor()`).

**Tests.** `tests/frontend/exam-inspector.test.cjs` and
`tests/test_exam_inspector_browser.py`.

## 12. The setup

**The parts.** One form, a line between its parts, each with its name beside what it asks:

1. Calendar (`#examConfigSection`): the name, the start day, the exam days, the daily target and
   the periods.
2. Students (`#examScopeSection`): programs, men and women, the term the courses are of
   (`#examCoursesTerm`), and Load courses.
3. Courses (`#examCoursesSection`): the list with its search and Show (all, selected, not
   selected, online). The tick in its head selects what is shown.
4. Fixed times (`#examPinEditor`).
5. Linked exams (`#examLinkEditor`).
6. Advanced (`#examOptionsSection`): shuffle, and small courses that may clash.
7. Locked (`#examLockEditor`), only while a saved timetable is open. Locks are made on the
   board; here they are listed and taken off. A new timetable takes over the locks of the saved
   one it is started from, but not from one of another term.

Fixed times and Linked exams show once courses are loaded. Every field keeps its id. A
part's `data-state` is `done`, `problem`, `count`, `todo` or `optional`; what a Build would
refuse has a mark beside the part's name.

**What a Build would make** (`#examBuildPanel`) stands beside the form and holds Build. Under
1,025 px it follows the form, and Build stays at the window's foot.

- The calendar: a box a day, a bar a period, with fixed times and locked periods marked. It is an
  image (`role="img"`) whose label says it in words.
- The facts: courses, seats, exams a period, the daily target, fixed times, links, locks,
  programs, students. The name of a fact is the way to its part.
- **The first thing a Build would refuse**, in Build's own words. The panel runs Build's own
  checks, quietly and in Build's order, so the two cannot disagree: `firstBuildProblem()` calls
  the readers Build calls, and `buildLocksProblem()` is shared with `validatedBuildLocks()`. It is
  a link to the field.
- `data-state` is `load`, `choose`, `check`, `name`, `ready` or `saved`. In `saved` the panel says
  how a saved timetable changes, and there is no Build.

**A missing name is the next step, not a problem**, so the setup never opens with a red line.
**Build stays enabled**: when the setup is not ready it says why and takes the keyboard to the
field. Build saves a new timetable and changes no saved one.

**While no timetable is open** there are no views: the bar's end has Student lists and the saved
timetables.

**Who may only read a timetable** is sent from this page to the one that reads it
(`exam_views._read_page_instead`). The Student lists then show them two views, the timetable and
the lists, and not the conflict matrix and the setup.

The panel is drawn again once after any change: one microtask takes all the changes made together.
A figure is rewritten only when its value changes.

**Tests.** `tests/frontend/exam-setup.test.cjs` and `tests/test_exam_setup_browser.py`.

## 13. One day at a time, on a phone

**When.** At 600 px or less `#schedGrid` shows one day instead of the board, and
`#schedGrid.et-agenda` marks it. A phone on its side keeps the board.
`matchMedia('(max-width: 600px)')` decides (`AGENDA_QUERY`). One layout is in the page at a time.
jsdom has no `matchMedia`, so its suites see the board unless a test provides one.

**What it shows.**

- **The days**: a strip of tabs that stays at the window's top while the day scrolls. A tab gives
  the weekday, the day's number through the run and a bar for each period, shaded as in the
  overview. A line parts the weeks. A dot marks a day that holds a search match.
- **The day**: its name, its number and its week, its lock, its exams, seats and invigilators.
- **Each period**: its time, its exams and seats, its lock, then its exams one a line, with their
  names.
- **Exams without a time** follow the day. The line that counts them stays at the window's foot
  until they are reached.

**A tap opens the panel at once**, as a sheet. Move, Pin and the student list are in it. There is
no drag, no double tap, and no lock of a period on every day.

**The day is kept** through Undo, Check, Discard and Save. Another run opens on its first day with
exams. Find, the panel's links, the matrix and the Move dialog go to the exam's day. Turning the
phone keeps the day in view: an observer keeps which cells were in the window, because a change of
width is reported only after the page has flowed again.

**The keyboard.** The strip is one tab stop. The arrow keys go to the next or the previous day
(mirrored in Arabic) and wrap round; Home and End go to the first and the last. What the keyboard
brings into view stops below the strip (`--et-agenda-strip-block`).

**Tests.** `tests/frontend/exam-agenda.test.cjs` and `tests/test_exam_agenda_browser.py`.

## 14. Notes, dialogs, the job card and the matrix

- **A note** (`.page-note`) is one line over the board: a refusal, changes that are not checked, a
  course source or sections to review. What settles it is a button at its end; on a phone the whole
  note is pressed. `noteWayOn()` adds the button to a note the script writes.
- **What Fix, Optimize or Add courses did** (`#examRepairReport`) stands in a box of its own over
  the board until it is closed or the next one comes.
- **The dialogs** (Move, Link, Add courses, Department files, Copy, Delete) are the shared
  `.ux-dialog`: a head with a cross, a body that scrolls, a foot that stays. What a reader needs
  once is behind an information sign.
- **Move** lists the other times, ranked, and has the day and the period under them: any time can
  be chosen, whatever it does. Students who would clash are counted beside it, never refused.
- **Add courses** lists every course of the timetable's programs and students; those already in it
  are marked. What is added is saved as a new timetable with the name in the dialog's foot.
- **The card of a running build** (`#examJobPanel`) floats at the window's corner, beside the panel
  of the setup or of an exam and never over it: what runs, its steps, the time so far, and Stop
  without saving. On a phone it has only the step it is on. Finished, it offers the timetable.
- **The conflict matrix** (`#matrixPanel`) is a view: the courses on both sides and how many
  students sit both, in the blue of the sizes. It zooms, fits the view and fills the screen. A
  number opens the two exams on the board.

## 15. The page's sheet

`page-exam-timetable.css` is in sixteen parts, in the order of the page. Its own colours are
properties at its top: six steps of blue (`--z1` to `--z6`), which the sizes, the periods, the
matrix and the setup's calendar share, and the hatching of what is locked. Study terms take the
shared colours of courses. Nothing else in it is a colour of its own.

What sticks is measured by the script and given to the rules as properties: `--et-foot-block`,
`--et-agenda-strip-block` and `--et-pop-room`.

The Student lists page (`/exam-timetable/rosters/`) has its own sheet, `page-exam-rosters.css`,
which also holds the roster drawer and the student-data dialog that open from this page. This page
loads both sheets, that one last: no class of one may be styled in the other.

On paper the board prints whole, in the light theme and with its colours. The tools, the line of
views and the panel beside the board stay on the screen.
