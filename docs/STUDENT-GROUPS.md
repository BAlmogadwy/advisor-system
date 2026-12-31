# Student groups in the programme Excel, on the workspace's boards and in split view

Owner request, 2026-12-22: the groups in the exported timetable must be the groups
the department itself works with ("AI Level 9-1", "AI Level 9-2", ...), not
sections packed together by time. The same day, once the Excel had them: the
workspace should show the same groups, so that each one's full week is easy to see
while the timetable is being built.

## The rule

The owner's example: 85 regular students in the term; one course has at most 20
students a section, the smallest of the term; the others have 25 or 50. 85 / 20
gives 5 groups.

- **How many groups.** The level's regular students divided by the smallest
  section limit of its courses, rounded up.
- **What a group is.** One week: one section of every course of the level. A larger
  course has fewer sections, so several groups share one.
- **What a group is not.** The seated students. A group shows what the regular
  students *need* from the sections. The seating is never read, so a group can use
  a section in which none of the programme's students sits today.

"Regular" is the owner's definition of 2026-12-15 (`timetable_regular_students`,
see `REGULAR-FIRST-SEATING.md`).

## The details

Settled while matching the rule to the department's own 1448 Term 2 sheets:

- **Programmes that share the smallest course are counted on it together.** 57 AI2
  and 43 DS2 students on CS112's 27 seats a section are 100 / 27 = 4 groups, two
  each. Counted alone they would be 3 and 2.
- **A tenth over a limit is accepted** (`SPREAD`) in a section, and in the groups of a
  programme on a course it shares: those 57 AI2 students are groups of 28 and 29 on a
  limit of 27. A programme alone on a course has its students / limit rounded up.
- **A course's limit** is the one most of its sections have, from the per-section
  cap, then the course's number, then 40. One section in a small room does not make
  the course small.
- **A course not placed yet counts too**, with its own limit. The groups are what the
  students need, so their number does not change while the sections are being placed.
- **Electives stand for each other.** When half of a level takes DS482 and half
  DS484, half of its groups hold each. A level with an elective slot can hold any of
  the programme's electives, whichever slot the mapping gave the course. An elective
  few of them take may be in no group, and a box never shows more takers of one than
  its group has students. Electives are counted programme by programme.
- **A level with a few regular students** still has one group. A level with none has
  no groups.

On live scenario 71 (the women's Term 2 timetable, read only) this gives the 20
groups of the registrar's list, level by level, and one group for each of five
old-plan levels with one to five regular students left. The largest of those, DS
Term 6, has a block of its own in the hand-made sheets too.

## Which sections go together

All the groups of a timetable are chosen at once, because programmes share
sections (`timetable_student_groups.choose_weeks`, exact, OR-Tools CP-SAT). The
goals, each kept while the next is solved:

1. no section gets more students than it holds;
2. no group has two classes at the same time;
3. a section marked mainly for a programme goes to that programme's groups;
4. every section is used, if it can be;
5. the least waiting between classes, then the fewest days. Online classes do not
   count as waiting.

One worker, a fixed seed and a work budget: the same timetable gives the same
groups. On 17 live timetables every goal was proven best, and the planning took
0.05 to 1.4 seconds.

A timetable with more than 3,000 possible weeks in all its levels is too large for that budget.
Of the 77 online on 31 December 2026 that is one, with eight programmes, 30 levels and 39,000
weeks; the others, of one department each, have at most 2,100. There **the groups exchange their
weeks** (`_by_exchange`):

1. One group after another takes the week that is best for the same goals in the same order,
   around the students of the groups before it.
2. Two thousand times, a few groups give their weeks back and take the best ones again. When the
   whole gets better they keep them; a gain in the fifth goal alone has to be an hour or more (a
   day counts as a minute), so that moving one class changes few groups. Mostly they are a group
   in trouble (two classes at one time, or a section that is too full) and some that take one of
   its courses.

There is no clock and the draws are fixed, so here too the same timetable gives the same groups.
Measured on twelve large timetables (eight to twelve programmes, 33,000 to 167,000 weeks): 11 of
their 738 groups have two classes at one time, where one group after another had left 60. The
planning takes one to four seconds, where the solver first used four to ten to find nothing.

A level with more than 20,000 possible weeks first drops the sections that clash most. The
largest level in a timetable of one department has under 500, in one of eight programmes 5,000
to 37,000.

## What the Excel shows

`timetable_per_plan_export` writes one file per programme and
`timetable_group_sheet` draws its term sheets, in the layout of the hand-made
ones (a term has a sheet only when it has a placed section to draw):

- the first line says how many groups there are and for how many regular students;
  the second names the course that set the number, or says that the electives did
  together;
- each group is a week, with a box beside it: course, section, number of students
  and the other groups that share the section. A course with no placed section is a
  red "not placed" row, with the students who need it;
- a column is one period of the day, chosen from the timetable's own times (ADR-026).
  A class is in the one it shares most minutes with, and prints its own time in red
  when it is not the column's. One that a user started a few minutes off its slot
  stays in the column of that slot (ADR-023);
- a class that takes more than half of two columns, as a three-hour English lecture
  does, is one cell across them, unless a class it does not meet is in one. Every
  class in that cell prints its own time;
- a class that fits no period, as an evening one does, has a column of its own, on
  the sheets that show such a class;
- a class on a day the week has no row for is listed in red under it, with its day,
  time and room;
- two classes at the same time are pink and named in red under the week. If one
  appears, no choice of sections avoids it without overfilling one (in a timetable
  too large for the solver: the groups found none);
- "(on T8)" marks a section that sits on another term's board;
- sections that seat some of the programme's students but are in none of its
  groups follow under "Other sections", each cell counting those students.

A search hides courses or sections. It never moves a group.

Every other grid of the two Excel exports (the boards, Rooms, Instructors, and the
sheets that pack by time) has columns of the same kind and shows a class the same way.

A timetable that stores no student demand has no groups to count: its sheets pack
the sections by time, as before 2026-12-22. So do the sheets of a timetable whose
groups cannot be planned (an error in the log); the export itself never fails for
it.

## What the workspace shows

The Timetable Workspace opens a board as its student groups (Group by: Student
groups, Programme or Section number; the browser keeps the choice, one for this page
and split view). Each group is one table, with lectures, English and labs together and
the list of its courses beside it: the Excel's sheet, live.

- **Which board shows a level.** The board of its term for its programme. A class
  the group takes from another board is drawn dashed ("on Term 8") and is changed on
  its own board; Selection has a button that opens it there.
- **The same class in several groups** is one class: selecting, moving or locking it
  in one group does so in all of them.
- **A drop means what the column shows.** A lecture takes the column's time, a lab
  the lab time drawn in that column. The evening windows are for online classes, so
  only a class already in one is given them, and the Move dialog asks which. English
  opens its patterns, as everywhere.
- **"Change time"** (T, or its button in Selection) starts a class a few minutes off its
  slot. It stays in its column and prints its time; dropped where it stands, it keeps it.
- **The groups stay while the user works.** After an edit the page reads them again
  and only says how many would change; Refresh takes them. They change at once when
  the shown ones cannot hold the sections any more (one gained or lost its times).
  One read runs at a time: edits made during it are read together when it ends.
- **Other sections** follow the groups: those of the board that are in none.
- **No groups** (no student demand stored, no regular students on the board, or an
  error, which is logged): the board shows its programme lanes and says why.

`/ops/tw/scenarios/<id>/student-groups/` answers for every board at once
(`timetable_board_groups`). Choosing the weeks is nearly all the work, up to four
seconds on the largest timetable, so a plan is kept in memory unless the solver ran
out of time: most edits change neither a time nor a student, and the next read takes
milliseconds.

`static/js/timetable-group-week.js` places the classes. Its columns are the timetable's
lecture slots, not the Excel's periods, for a drop takes its time from its column: a class
is in the one it shares most minutes with, else in the nearest. A three-hour English
class covers every column it meets in. The clashes are the Excel's, and
`test_timetable_group_week.py` runs both on the same random cases.

## What split view shows

A pane shows its board's groups one at a time: a tab for each, with its students and
a dot when two of its classes meet at the same time. When the groups are chosen, how
they stay while the user works, and what a board without any shows are as on the
workspace.

- **The week lies the other way.** Its rows are the lecture times and its columns the
  days, as in the page's other views. An English class covers every row it meets in.
- **Above the week** are the classes at the same time, the courses not placed yet, and
  a class at a time the table has no row for.
- **Pointing at a class** in a panel (an issue, a fix, a course) opens a group that has
  it.
- **A drop** takes the time of the row under the pointer, and a lab the lab time drawn
  in that row, the suggested one first. The table of lab times stays under the week,
  folded until it is needed (block mode, or a suggestion only it can show). It holds
  the labs at those times; a lab at another time is in the week alone.
- **A planned section** dropped on a week shows its possible places to choose from: a
  row does not say how long its class is.
- **By programme or by section number** a pane has a table for each kind of class:
  lectures, English and labs. Classes at the same time stand one under the other in
  their cell, as in a week. Each is selected, dragged, opened and locked like any other;
  the cell has one block button and is one place to drop on.
- **Every class of the tab is drawn** in each of the three views, or named above the
  tables when none of them has a cell for it.

## What does not use the groups

The programme Excel, the workspace's boards and split view only show them. Generate,
Optimise, Repair, the seating and the lens do not read them, and
`test_only_the_excel_and_the_boards_read_the_groups` keeps it so. The programme lanes
and the Excel with all boards in one file still pack by time, and a group or lane set
by hand is the lanes' own.

## Tests

- `tests/test_timetable_student_groups.py`: the count, what a group holds, the order
  of the goals, and what is read of a scenario.
- `tests/test_per_plan_export_student_groups.py`: the exported sheets.
- `tests/test_timetable_excel_times.py`: both exports read back from the finished
  sheets and compared with the database, class by class: day, time and room.
- `tests/test_timetable_board_groups.py`: which board shows a level, the meetings of
  other boards, the endpoint and the plans kept in memory.
- `tests/test_timetable_export_periods.py`: the columns of the Excel's weeks, also on
  made-up lists of times.
- `tests/test_timetable_group_week.py`: the page's drawing rules against the same rules
  in Python, and its clashes against the Excel's.
- `tests/frontend/timetable-student-groups.test.cjs`: the workspace with its groups.
- `tests/frontend/timetable-split-groups.test.cjs`: split view with its groups.
- `tests/frontend/timetable-split-cells.test.cjs`,
  `tests/test_timetable_split_cells_browser.py`: split view's cells of several classes,
  and that no class is left out in any of the three views.
- `tests/test_timetable_workspace_groups_browser.py`,
  `tests/test_timetable_split_groups_browser.py`: the two pages in a real browser.
- `tests/fixtures/per_plan_export_digests.json` holds the sheets that pack by time,
  recorded again on 2026-12-31 for the columns of ADR-026.
