# Student groups in the programme Excel

Owner request, 2026-12-22: the groups in the exported timetable must be the groups
the department itself works with ("AI Level 9-1", "AI Level 9-2", ...), not
sections packed together by time.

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
0.05 to 1.4 seconds. A level with more than 10,000 possible weeks would first drop
the sections that clash most; the largest measured has under 5,000.

## What the Excel shows

`timetable_per_plan_export` writes one file per programme and
`timetable_group_sheet` draws its term sheets, in the layout of the hand-made
ones. A term has a sheet when at least one of its sections is placed:

- the first line says how many groups there are and for how many regular students;
  the second names the course that set the number, or says that the electives did
  together;
- each group is a week, with a box beside it: course, section, number of students
  and the other groups that share the section. A course with no placed section is a
  red "not placed" row, with the students who need it;
- a class is in the column it shares most minutes with. An evening online class is
  in the last column. A class whose time is not the column's prints its own;
- two classes at the same time are pink and named in red under the week. If one
  appears, no choice of sections avoids it without overfilling one;
- "(on T8)" marks a section that sits on another term's board;
- sections that seat some of the programme's students but are in none of its
  groups follow under "Other sections", each cell counting those students.

A search hides courses or sections. It never moves a group.

A timetable that stores no student demand has no groups to count: its sheets pack
the sections by time, as before 2026-12-22. So do the sheets of a timetable whose
groups cannot be planned (an error in the log); the export itself never fails for
it.

## What does not use the groups

The groups are for this Excel only. Generate, Optimise, Repair, the seating and the
lens do not read them, and `test_only_the_excel_reads_the_groups` keeps it so. The
workspace's programme lanes and the Excel with all boards in one file still pack by
time.

## Tests

- `tests/test_timetable_student_groups.py`: the count, what a group holds, the order
  of the goals, and what is read of a scenario.
- `tests/test_per_plan_export_student_groups.py`: the exported sheets.
- `tests/fixtures/per_plan_export_digests.json` still holds the time packing, which
  did not change.
