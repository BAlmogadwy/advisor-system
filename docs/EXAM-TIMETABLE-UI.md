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
7. **The MRI page is out of bounds** (owner, 2026-10-23). Nothing here touches
   it, its script, the classic inspector's MRI tab, `.twm-kicker` or
   `.tw-mri-kicker`.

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
| 1 | Foundations | Shared buttons replace the page's own button skin; course names shown in title case; this record | **this PR** |
| 2 | Week board | The board as week grids (Sunday to Thursday columns) from `examDayIdentity`; new exam cards carrying the size colours | planned |
| 3 | Health strip and period overview | One strip replaces the status band, quick metrics and summary; a heat overview of every period; cells open the existing drills | planned |
| 4 | Header and unsaved-changes bar | Header menus; the saved timetables in the title switcher; the one filled button in the unsaved-changes bar | planned |
| 5 | Exam side panel | Clicking an exam opens a docked panel with its other times, shared students and rooms | planned |
| 6 | Setup in steps | The new-timetable form as steps with a live build summary; field ids kept | planned |
| 7 | Phone day agenda | One exam day at a time on a phone; one layout in the page at a time | planned |
| 8 | Final sweep | Dead CSS out; computed-style proof that the other pages are unchanged | planned |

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

## 7. Checks for every stage

- The exam jsdom suites in English and Arabic: exam-timetable, exam-review,
  exam-student-export, exam-linked, exam-locks, exam-add-courses, exam-rosters
  and exam-roster-drawer.
- The browser tests: `tests/test_exam_*_browser.py`.
- The guards: export buttons, HTML sinks, type scale, contrast lint, CSS
  collisions, design-system buttons.
- Screenshots of the exam page and the Student lists page against a seeded copy
  of the local database (never an online timetable), at 1440, 1152 and 390
  wide, light and dark, English and Arabic.
- Every new test is mutation-tested: break the code and watch it fail.
- One reviewer on the diff; the full suite locally before pushing.
