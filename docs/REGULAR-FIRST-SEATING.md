# Regular-first re-seating

Owner request, 2026-12-15: once every student is seated, re-seat so that regular
students wait as little as possible between classes. Other students may get a
worse week, but they must still be able to register. Regular students come first
for timetable comfort.

## Who is regular

A student is regular when they take **every timetabled course of their own plan
term that they have not already passed** (owner, 2026-12-15).

- Their own term is the scenario's `primary_term` for them: the plan term most of
  their requested courses belong to. A chosen elective counts at the term of the
  slot it fills (DS482, AI441, AI462).
- A plan course counts only if the scenario has a section of it. Elective
  placeholders and the graduation project (AI490, DS490, AI492, DS492) never count.
- A passed course is not required of them, so a student who is ahead stays
  regular. Exempt (E) and transferred rows are stored as passed.
- Nor is an elective row that a course of the running term is taken for
  (`elective_rows_taken`): no list of recommended courses asks for it again, so a
  student who takes CS486 for CS2 now stays regular in the next term.
- An extra course from another term does not make a student irregular.

This is **not** the cross-term "visitor" of `TIMETABLE_GAP_REGULAR_STUDENTS_ONLY`.
For example, 19 Term 10 DS students are cross-term only because DS482 sits in the
Term 8 DS1 slot, and they are regular here.
Code: `core/services/timetable_regular_students.py`. On live scenario 61 it counts
Term 8 31 of 101 and Term 10 65 of 74, the numbers the owner agreed.

## What the step does

`core/services/timetable_regular_first.py` runs after the seating, the repair and
the programme grouping. Seated students change sections, but only within the
courses they already hold. It never changes:

- who is seated in which course, or any unresolved course;
- clashes: a student moves only into a clash-free week, and a student whose week
  already clashes stays where they are;
- a regular student's waiting time: it never rises;
- a student's "mainly for programme" grouping cost: it never rises;
- seats: no section goes past its capacity, and no section's reserve use rises.
  A section holds at most today's count or its regular limit, whichever is higher.

Reserve use can fall, when a student leaves a section that is over its regular
limit. Moving students between the sections of one course never changes that
course's free seats, so it is not capacity pressure. The step therefore treats
reserve the way the programme grouping pass already does: it adds its change in
each section's reserve use to `reserve_shift`, which every reserve reader
subtracts. Each section reads exactly as it did without the step, and never
below zero.

So every count the panel shows is identical with the step on or off: seated,
unseated, clashes, the course tiers, reserve use and the reserve-heavy
sections. What changes is who sits in which section: each section's head count
and the moved students' weeks (waiting time and day load). The soft quality
penalty reads those, but it is only a tie-break in Optimise's ranking, which
never runs the step.

The answer is exact. The step groups interchangeable students (same courses,
programme, regular flag and current sections) and gives each pair of (group,
allowed week) one integer variable. CP-SAT then minimises:

1. the total waiting minutes of regular students;
2. then everyone else's waiting minutes, keeping as many students as possible
   where they were.

The solver uses one worker, a fixed seed and a deterministic work budget, so the
same board always gives the same seating. A guard re-checks every rule after the
moves. Any failure, or any error, restores the seating exactly as it was.

**A timetable of several departments** has too many (group, week) pairs for that
model: scenario 82 (1,142 students) has 53,000 to 126,000, one department at most
some 2,400. The model used its whole budget (30 to 45 seconds) and moved almost
nobody. Past `MAX_MODEL_WEEKS` (10,000) the same two stages are solved from the
weeks that can help only. Each stage starts from the answer before it, the first
one from the weeks the students have now:

1. A linear model (GLOP) starts from the weeks joined so far. Its prices say which
   other weeks can lower the total; those join, and it is solved again until there
   is none. Its total is then one that no answer is below.
2. HiGHS looks for whole students among 5,000 weeks (`WEEKS_SEARCHED`): those the
   linear answer uses, the joined weeks of the few groups it splits, those of the
   answer before, and then the ones that make an answer the least worse.

A stage that finds nothing better keeps the answer before it. The search stops
after a number of branches (`SEARCH_BRANCHES`), not after a time, so this way too
gives the same seating for the same board. The 30 seconds of a stage are only a
safety net; a search they stop leaves a warning in the log. `proven` means that no
answer has less waiting. Among equal answers the most students stay where they are,
as far as the weeks searched allow.

## Where it runs

The step is behind **`TIMETABLE_REGULAR_FIRST_SEATING`** (default off). It runs
only in the reads that show the seating: the quality panel (its report is
`regular_first_seating` in the payload) and the plan lens. The board lanes and
the per-plan export read the plan lens.

Optimise's trial seatings never run it: it would make Optimise several times
slower, and it never changes a count that Optimise ranks first. A test lists the
only callers allowed to ask for it.

## Measured (production flags, 2026-12-15)

All results are proven optimal. Averages are waiting minutes per student per
week, before → after.

| Board | Regular | Regular avg | Others avg | Others worse | Time added |
|---|---|---|---|---|---|
| live 61 (read only, in memory) | 273 of 401 | 256 → 231 | 285 → 294 | 13 (max +460) | 0.5 s |
| local 663 | 28 of 257 | 86 → 80 | 44 → 43 | 0 | 0.02 s |
| local 665 | 264 of 401 | 316 → 249 | 380 → 380 | 34 | 0.5 s |
| local 666 | 264 of 401 | 293 → 210 | 394 → 374 | 24 | 0.6 s |
| local 669 | 569 of 637 | 221 → 194 | 316 → 353 | 15 | 0.5 s |

A timetable of several departments (scenario 82 on a private copy, 2026-12-30:
1,142 students, 804 of them regular; the same week and seats, only the step
differs):

| Week of 82 | Step | Regular avg | Others avg | Time |
|---|---|---|---|---|
| Optimised | whole model | 264 → 263 | 330 → 333 | 34 s |
| Optimised | from the weeks that help | 264 → 172 | 330 → 346 | 4 s, proven |
| Generated | whole model | 288 → 288 | 343 → 343 | 45 s |
| Generated | from the weeks that help | 288 → 201 | 343 → 317 | 5 s, proven |

On live scenario 61, the regular averages by term are: Term 2 333 → 333, Term 4
358 → 300, Term 6 188 → 188, Term 8 300 → 201, Term 10 72 → 71.

**Optimise is unchanged with the switch on.** Measured with `bench_timetable` on
board 663: Optimise Current, production flags as on the server, switch off and
on, run on the same day with nothing else running.

- Seed 1: identical at all 36 stages.
- Seed 2: identical at every stage before the second try's secondary recovery,
  in all six runs. That stage stops on a wall-clock backstop, so it ends on one
  of two boards whatever the switch is set to: of three runs each, the switch-off
  runs and the switch-on runs alike gave board X once and board Y twice. The
  hard positions are equal in all six.

## Switching it on

Switching it on is the owner's decision. It needs a deploy, then
`TIMETABLE_REGULAR_FIRST_SEATING=true` in the server's runtime env and a recreate
of the web service. To switch it off, remove the line and recreate.

## Tests

- `tests/test_regular_first_seating.py`: each rule is checked on hand-made
  boards. Every rule is also checked on 120 random synthetic boards and 20
  perturbed real boards, with marks and regular flags set at random. Both ways
  of solving must reach the same totals on 68 of them. Further tests cover the
  guard, error recovery, the default, and the list of allowed callers.
- `tests/test_regular_students.py`: who counts as regular, plus the profile,
  quality and plan-lens hooks.
