# Timetable Constraints — Hard & Soft (authoritative reference)

Extracted from the code on 2026-07-22. Every entry cites where it lives so it can
be re-verified. "Hard" = a violation is never accepted (the candidate is rejected
or repaired). "Soft" = it is priced into the objective and traded against other
soft terms.

**Scope note.** The builder decides only `(weekly pattern, day/period, room)` per
section. Section counts, section capacities, expected demand and instructor
assignment are frozen upstream. See `docs/` cohort briefing for input shape.

---

## 1. Hard constraints

### 1.1 Structural / per-section

| # | Constraint | Rule | Where |
|---|---|---|---|
| H1 | **Meeting count & duration** | By credit hours unless the scenario chose a weekly shape: 4cr → 3 meetings (75/75/100 min); 3cr → 2 meetings (75/75), or **2 × 100** when the course's budget row says `meeting_pattern = "2x100"` (Generate seeds a new scenario's rows from what its programmes agreed on, `ProgrammeRequirement.meeting_pattern`: a programme that set nothing does not count, and any disagreement keeps the default, as does a course its programmes' rows teach at different credit hours); 2cr → 1 meeting (100); 1cr → 1 meeting (75). ENG101/ENG102 keep their fixed weekly bundles. A placed section of a configured course in another shape is a Check warning (`section_meeting_pattern_mismatch`; an online course's meetings in an online-only window are not judged), never a refusal of a manual move | `get_meeting_pattern` (`timetable_autoplace.py`), `timetable_meeting_shape.py` (`merge_programme_patterns`); `infer_required_meeting_count` |
| H2 | **All-different-days** | No more than **1 meeting per day per section** | `timetable_autoplace.py` |
| H3 | **Legal slot grid** | Lectures start only at 09:00, 10:30, 10:50, 13:00, 14:30, 14:45, 16:00; labs (the 100-minute columns, which also hold a 2 × 100 course's lectures) at 09:00, 10:45, 13:00, 14:45, 16:30. Days SUN–THU. A user may start a single class off the grid by hand; a run puts it back in its slot first, unless it is locked (`timetable_own_times`, ADR-023) | `scenario.slot_config` / `lab_slot_config`, `DEFAULT_SLOTS` |
| H4 | **Blocked slots** | Scenario `blocked_slots` cells are never used | `blocked_slot_keys()` in `timetable_validation.py` |
| H5 | **Prayer compliance** | No lecture starts in **11:30–12:59**, no lab in **11:10–12:59**. NOT enforced in code — holds only by curated grid construction (the earlier grid validator was unused and removed) | `DEFAULT_SLOTS` / `DEFAULT_LAB_SLOTS` (curated start times) |
| H6 | **Locked placements** | `is_locked` placements' days/times are never moved and the rows are never deleted; their rooms may be reassigned | gated by `TIMETABLE_ENFORCE_LOCKS` (default **true**) |
| H6a | **One board per course** | The board of a course's own term places the course (Generate makes one board per term). Another term's board places it only when no board of the scenario has that term, and then the one with most of its students: placed twice, a section would meet at two times of the week | the cross-term step of `auto_place_board`, `timetable_autoplace.py` |

### 1.2 Resource exclusivity

| # | Constraint | Rule | Where |
|---|---|---|---|
| H7 | **Instructor clash** | An instructor is never double-booked. **Interval-aware** (not exact-start): a 10:30–11:45 lecture and a 10:45–12:25 lab *do* conflict. With **one teacher per section** a section is charged to its own teacher only (nobody while its teacher is to be decided), and the assignment never chooses a teacher who would clash. A timetable that keeps its teachers (ADR-034) is not assigned again: a clash that a person brings by choosing a teacher is saved and shown | `has_instructor_clash` / `count_instructor_clashes` / `move_introduces_instructor_clash` / `list_instructor_clashes` — `timetable_constraints.py`; flag `TIMETABLE_PR4_INSTRUCTOR_CLASH_ENABLED` (**true**); assignment `section_teacher_assignment.py` |
| H8 | **Instructor daily cap** | An instructor teaches **≤ 3 sessions/day** (lectures *and* labs count). A 4th is forbidden; the cap **wins against students**. With **one teacher per section** the cap is also hard inside the assignment, alongside **≤ 15 sessions a week** (nominal, from the budget pattern) and **D10**: a course running more than 3 sections gives one teacher at most 2 of them (a number stored for a teacher on a course, `CourseInstructor.max_sections`, replaces that 2 for him at any section count; the smallest number among his rows of the course counts, and the meeting-policy cap still applies); a section not placed yet goes only to a teacher who keeps one of its placer options free of clash and the cap | `exceeds_instructor_daily_cap` / `count_instructor_daily_overloads` / `move_exceeds_instructor_daily_cap`; flags `TIMETABLE_INSTRUCTOR_DAILY_CAP_ENABLED` (**true**), `TIMETABLE_INSTRUCTOR_DAILY_CAP` (**3**) |
| H9 | **Room exclusivity** | No two meetings share a room at overlapping times | `detect_board_conflicts` → `room_clashes`; persist-time checks |
| H10 | **Same-course separation** | Sibling sections of one course must **not overlap** in time. With `TIMETABLE_SAME_TIME_TEACHERS` (§1.5) only the two sections of **one person** must not | `has_same_course_overlap` / `move_introduces_same_course_overlap` — `timetable_constraints.py`, `timetable_same_course.py` |

### 1.3 Room compatibility

| # | Constraint | Rule | Where |
|---|---|---|---|
| H11 | **Room type** | A lab meeting requires a `room_type = "lab"` room; lectures use lecture rooms. A lab meeting is a 4-credit course's 100-minute meeting: a 3-credit 2 × 100 course's meetings are lectures | `timetable_rooming.py` pools (`_room_type_for_credit_duration`) |
| H12 | **Room capacity** | `room.capacity >= section demand`, where demand is the **budgeted section capacity × capacity buffer** (`TIMETABLE_CAPACITY_BUFFER`, default **1.1**) — *not* actual enrolment | `assign_best_fit`, `get_capacity_buffer()` |
| H13 | **Room gender** | Room `section` (M/F) must match the board/section gender | `_section_gender`, `get_board_gender`, `check_gender_feasibility` |
| H14 | **Room department policy** | Room's comma-separated `department` must contain the section's programme | `timetable_rooming.py` (`room_progs` match) |

### 1.4 Student-facing hard rules

| # | Constraint | Rule | Where |
|---|---|---|---|
| H15 | **Critical student overlap** | Two sections at the same time are **critical** if they are same-course, *or* if the overlap **blocks students**: **≥ 20 students** (`HARD_OVERLAP_THRESHOLD`) need both courses **and** no placed section of one course fits round a placed section of the other (`blocked_students > 0`). A cross-course overlap every student can route round through sibling sections is a **warning**. Critical conflicts block publish | `detect_board_conflicts` (decides severity once; `compute_affected_students` reports the same blocked count), `timetable_overlap.py` |
| H16 | **Section capacity** | A section never exceeds `max_capacity`; `reserve_capacity` is held back so `regular_limit = max_capacity − reserve_capacity` | `SectionState` in `timetable_assignment_models.py` |
| H-EA | **English access** (`TIMETABLE_ENGLISH_ACCESS_RULE`, default on) | ENG101 and ENG102 (every course whose meeting policy is the intensive English one; no code is named) are never blocked by a co-course's hours. The measure V (pair shortfalls of English and each co-course, plus English students with no free bundle) must be 0. It ranks below every hard rule and above the student score, but V is never bought with a hard student position ([:4] elementwise no worse), never rewards a board that places fewer sections, and never refuses a hard-rule repair (its rise is recorded). The English tolerance in position 3 is 0. Generate places English first, splits AM/PM, and ranks co-course options by V (a rank, never a filter); every search and repair is V-gated; a closing pass moves English bundles or binding co-course sections, week-neutral. A manual move is never refused; the board shows the Issues row and the publish warning | `timetable_english_access.py` (measure), `timetable_optimisation_policy.english_access_verdict`, `timetable_autoplace.py`, `timetable_english_access_repair.py`; docs/ENGLISH-ACCESS-DOR.md |

> **Publish gate:** `critical = critical overlaps + len(instructor_clashes)`;
> `warning = warning overlaps + len(room_clashes)`. Critical blocks publication.
> Board badges, the conflict panel, next actions (block vs warn), exports, the
> graph twin and the publish gate all read the one severity `detect_board_conflicts`
> sets. So do the workspace screens: the split Issues tab and the older
> workspace's issues list put a warning overlap under its own amber
> "non-blocking" heading, and the older workspace's cards and board strip never
> show it as a red clash.
>
> **H15 counts course demand, keyed by planner identity.** "Share" means students
> who *need both courses* (`CS112::PROGRAMMING_II`, never the bare display code,
> which can name two courses), not students seated in both sections, so with
> sibling sections it is an upper bound. The optimiser's rollback gate therefore
> counts only the same-course part of H15 (`same_course_overlaps`); the real cost
> of a cross-course overlap is what the student-outcome gate measures.
>
> **Why "blocked", not "shared", decides critical.** A student is hurt by an
> overlap only when *every* pair of their two courses' placed sections clashes
> (each section's whole week, all its placements); one clash-free pair is a
> timetable they can take. The old rule — critical at ≥ 20 shared — never ran:
> the matrix was keyed by display code and stayed empty, so no cross-course
> overlap was ever seen. Restoring the matrix made it flag 44 critical overlaps
> on scenario 667 and publish-block every board while **0** students were
> blocked (each could take a sibling section) and the seated assignment had
> **0** clashes. The threshold now applies to blocked students only; a blocked
> overlap below it stays a warning, as it was.

### 1.5 Two sections of one course at one time (`TIMETABLE_SAME_TIME_TEACHERS`, owner 2026-12-30)

Off by default: H10 as it always was. On, H10 asks **who teaches** the two
sections. `core/services/timetable_section_holders.py` holds the rule and
`section_teacher_assignment.py` applies it to a scenario's teachers. With *n* =
all the sections of the course in the timetable, on every board:

| The two sections | May they meet? |
|---|---|
| Each has a teacher | Yes, when the teachers differ |
| One or both have none, *n* ≤ 3 | No: the one still to be found may be the other's |
| Neither has one, *n* > 3 | Yes, but not the two of one **supposed teacher** |
| One has none, *n* > 3 | Yes |
| The teacher of one is not known by name | No |

- **Supposed teachers.** The sections without a teacher go two by two, and each
  two have one supposed teacher. The pairs are worked out from the week (as many
  as can be made without a clash, then those that stand back to back) and never
  stored. Two that belong to one supposed teacher at one time are a clash.
- **How many may stand at one time:** one for each two of the sections that no
  one has, where a name a person typed counts as a section no one had. So typing a
  name never makes a correct week wrong.
- **Naming a teacher** never makes a new clash either: the planner leaves such a
  section to be decided (reason `same_time`).
- **More sections at one time than that** are an alarm of the board and block
  publishing; on two boards they are a warning of the publish check, like every
  clash between two boards. The extra sections that typed names leave over are never
  more than a warning: the check says how many more teachers the course needs
  (`too_few_teachers`).
- **A change is judged on the week after it**, with all its classes moved, because
  which two share a supposed teacher depends on the whole week. The Move and Place
  dialogs, the answer to a save and Repair (`timetable_repair_same_time.py`) also
  name two other sections the change leaves with one, on any board.
- **Closeness** (§2.3) is asked only between the sections of one person, real or
  supposed: back to back first, over the noon break second. A class **stands apart**
  when it has no class of the person's other section right before or after it. Every
  ranking of two weeks charges `CLASS_APART_MINUTES` (400) minutes of waiting for each
  such class (`ranked_score`; the score itself does not change). An optional step may
  add one only for something that comes first (`section_pairs_refuse`): a seat, a
  teacher's first free day, or an English gain. Changes by hand are not weighed.
- **The lab of a course is at the hour of its lectures:** at the lab time nearest to
  them (`_matching_places`). A lab whose hour is closed takes the first open time of its
  day. With the rule off the lab has the same place in the list of lab times as
  the lectures in theirs, whatever the hour: a new timetable has seven lecture times
  and five for labs, so lectures at 13:00 have their lab at 14:45. It stays like that
  there, because then no two sections of a course may meet: with every lab at the
  hour of its lectures five sections of a course have a time, and like this seven.
- **Outside the rule:** ENG101 and ENG102, whose sections have times of their
  own, and the new scheduler engine, which keeps every two sections of a course
  apart. Generate refuses that engine while the rule is on (`SAME_TIME_NEEDS_CLASSIC`).
- Every copy of H10 asks `timetable_section_holders.may_meet`. Outside a
  `holders_scope` it answers "no": a stage that forgets the scope is strict, never
  wrong.
- **Turned off again,** a week built with the rule shows its same times as
  clashes.

### 1.6 Sections by department (`TIMETABLE_DEPARTMENT_SECTIONS`, owner 2026-12-30)

Off by default: all students of a timetable are counted together, as always. On,
and only in a timetable whose programmes belong to **two departments or more**
(the college's own list, `course_department.homes()`: AI and DS are one
department, and a new plan such as AI2 is of its old one's), each department opens
the sections of its own students. `core/services/section_homes.py` holds the rule and
`section_home_plan.py` gives it the numbers. One course at a time:

1. A department opens a section for every full limit of its students, regular and
   irregular.
2. Of the students left over, half a section or more opens one more at home.
3. Fewer than that take the free seats of the other departments' sections, the
   irregular ones first.
4. Only when those seats are too few do more sections open, each in a department with
   students still over: as few as possible, where the fewest regular students have to
   leave their department.

- **The limit** is each department's own: what its programmes declare for the men or the
  women of this timetable (ADR-036), and for a course taught in a lab never more than its
  largest lab holds. A limit a person typed for the course holds for everybody.
- **What is kept:** which department opened a section (`ScenarioSectionHome`), and its
  limit where the departments' limits differ (`ScenarioSectionCapacity`). The course's
  own limit is the lowest of them. The departments take turns with the names S1, S2,
  ..., so a name says nothing about its department.
- **Seating.** Its own students get a department's seats first (`_Doors`); once they have
  had their turn, the seats still free are for anybody. A seat in another department
  counts as `SEAT_ELSEWHERE_MINUTES` (15) more minutes of waiting: a price, never a
  refusal, so a student goes there for a seat or for a clearly better week. The searches
  take the students in their usual order (at risk first); that regular students come first is for
  the last seating (`TIMETABLE_REGULAR_FIRST_SEATING`), which has the same price.
- **A seat by exchange** (`timetable_seat_search.py`). Whoever still has no seat gets one when
  seated students can change section for it: one after another in the same course, or with
  the classes that stand in their way. Whole or not at all: nobody loses a seat, no section
  passes its capacity, nobody gets a clash. Only a timetable of departments has this step.
- **Rooms.** A section with a limit of its own asks for a room with that many chairs,
  with nothing added for late students. Any other asks as before (H12).
- **Section Planning counts the same way,** so it shows the sections that Generate
  makes, for one department as for several (ADR-037). What is never on a timetable
  (`timetable_course_exclusion.py`: projects, training, the 101 courses) belongs to no
  department's count and is added up apart. With no programme on screen its list of limits
  names what each department declares, where that differs; a number typed there holds for
  all of them. The list does not know the largest lab: the plan below it does.
- **By hand.** A new section says which department opens it, and gets that department's
  own limit. A section taken off the timetable stays its department's: a new one never takes
  its name. The Departments window lists
  the sections, seats, students without a seat at home and free seats of each
  department, and what a person may want to change: a limit a few seats higher that
  saves a section, a section for 5 students or fewer, a limit above the largest lab, more
  students than seats.
- **Who may change what** (with the roles on, `core/services/access/`). Whoever has a role
  in one of the departments sees the whole timetable: how many students, never which ones
  (`part=True` in `routes.py`). Who builds the timetables of that department changes
  its sections there: time, room, lock, limit, place, remove, one more section. A change of
  two sections needs both to be of departments of one role. The rest is of the whole
  timetable and stays with a superuser: Generate, Optimise, Repair, copying, publishing, the
  class times, blocked times, the boards and the weekly meetings of a course. So does a
  section without a department. The pages hold the same back and say why.
- **Students are never locked to a department,** and no teacher belongs to one: a
  teacher's limits (H7, H8) are counted over all sections, as before.
- **Turned off again,** a timetable built with it keeps its sections and their limits;
  only whose section it is is no longer asked.

### 1.7 The week, group by group (`TIMETABLE_GROUP_WEEK`, owner 2026-12-30)

Off by default: Generate builds a week course by course and then makes it better one or two
sections at a time. On (it needs the switch above), it also plans whole weeks of a timetable
of several departments: `core/services/timetable_group_week.py` holds the search and
`timetable_group_week_candidates.py` gives it the timetable. A timetable of one department
is built and ranked as before, unless it avoids late classes (§2.5): then its weeks are planned
so too.

1. **Groups.** The regular students of one department and programme who need the same
   courses move as one, 25 at most. So whole groups get a full week without a clash
   before any single student is looked at. Whoever takes intensive English is in a group too:
   it fills half of the week.
2. **Students.** The groups are taken apart, the irregular students join, and everybody may
   change section alone.

Four such weeks are planned, each from another beginning. They join the weeks of the other
strategies, and **the site's own ranking (§3) says which of them are better** than the best of
those. Of the better ones the run goes on with the one that has the lowest price below.

- **When wishes disagree.** Everything has one price, in minutes of one student's waiting a
  week. From dear to cheap: a request without a seat, and a teacher without a free day; a
  section whose classes are more than one class time apart; two days in a row; a class away
  from the teacher's other section of the course (§1.5); a class time beside the usual one; a
  teacher's day at work and waiting; a seat in another department. The numbers are at the top
  of the module.
- **What it never does** is what no search may do: move a locked section, use a blocked time
  or an hour a teacher does not have, put a person in two places or over the classes of a
  day (H7, H8), put two sections of a course at one time that may not meet (§1.5), or an online
  class outside its windows. Three days in a row only when the teacher's hours leave nothing
  else. It counts the rooms of each size, so a class is not planned where no room is left.
- **After it** only the search that moves one section goes over the kept week. The chain
  search, the exact polish and the other English arrangements (D19) are left out: the groups' weeks
  have tried all of these at once. When none of its weeks is better, everything runs as
  without it, and nothing is planned again for the other English arrangements.
- **The two sections of one teacher stay together** afterwards, in Optimise too: with this
  switch the ranking charges, next to the 400 minutes for a class apart (§1.5), what the
  distance costs: 60 minutes over the noon break, about the time between the two classes on
  one day, 1,000 on two different days. (The older 6-number score has this in its waiting
  already.)
- **A student keeps the seat afterwards,** in Optimise too. The score sells a seat in a general
  course for 120 minutes of waiting (§2.1), and for any minute of a teacher's idle, which ranks
  before both. With this switch no optional step leaves more courses without a seat, unless
  it wins a seat that counts more or is an English gain (`lost_seat_refuses`). A teacher's
  first free day buys none: it comes after the seats.
- **A class keeps its room afterwards,** in Optimise too. The searches move classes without a
  look at the rooms, which are given out at the end. So with this switch every evaluation of
  a run counts for how many minutes a week classes stand without a room
  (`timetable_room_supply.py`): at each moment the largest class takes the largest room of its
  kind, among the rooms of the boards' programmes. A class that no such room can hold is left
  out: it has no better hour. An optional step may add to these minutes only when it seats
  as many students as the planning asks for a room, 15 for a class of 75 minutes
  (`lost_room_refuses`), or for an English gain (H-EA). The stage that recovers seats in general
  courses counts the rooms its own way, and leaves no more classes without one. The steps
  hardly look for more rooms than the planned week has: a minute without a room counts in the
  ranking as a minute of one student's waiting. Which class gets which room is decided as
  before (H9 to H14), and a move by hand is never refused for it.
- **The groups are for planning only.** Nobody is seated by them and nothing is locked:
  the seats follow §1.6, and the student groups of the pages stay display only.
- **What the result says:** that the week was planned group by group and for how many groups, or
  that another week was better; and by name the teachers whose sections and hours leave no
  day of the week free. They need another section or more hours, not another week.
- **How long.** The search stops on counted tries, so the same timetable and the same start
  number give the same week. `TIMETABLE_GROUP_WEEK_CEILING_SECONDS` (600) is only for a machine
  that is far too slow: then the weeks finished by then are used, and the run says so.

---

## 2. Soft constraints (the objective)

Optimised **lexicographically** — position 0 dominates position 1, and so on.
Produced in one place: `evaluate_assignability_lexicographic`
(`timetable_student_assignment.py`). Decode with `decode_score()`, never by
fixed index.

### 2.1 Tiered objective — 9-tuple (default; `TIMETABLE_TIERED_OBJECTIVE_ENABLED` = **true**)

| Pos | Term | Meaning |
|---:|---|---|
| 0 | **High-risk unresolved** | A `RiskTier.A` (retake) student with an unresolved T1/T2 course — drive to 0 |
| 1 | **Student clashes** | Time collisions in the seated student schedules |
| 2 | **Tier-1 unresolved** | Unresolved (student, course) pairs for **core major** courses — hard, drive to 0 |
| 3 | **Tier-2 over tolerance** | Shared-foundation unresolved **beyond** `TIMETABLE_TIERED_T2_TOLERANCE` (default **3** per course) |
| 4 | **Student cost** | `real_gap_minutes + TIMETABLE_TIERED_SOFT_GAP_BUDGET × soft_unresolved` (budget default **120**) — a **bounded trade**, not strict priority (in a week planned group by group no step makes it, §1.7) |
| 5 | **Soft count** | Tier-3 (gen-ed) + Tier-2 within tolerance |
| 6 | **Reserve used** | Reserve seats consumed |
| 7 | **Same-course spread** | Sibling-section spread quality (its own term, unbundled from gap) |
| 8 | **Instructor idle** | Instructor idle minutes (only when `TIMETABLE_INSTRUCTOR_GAP_PENALTY_ENABLED`) |

Real gap is recoverable as `score[4] − budget × score[5]`. Budget `0` reproduces
strict quality-first.

**Course tiers** (`timetable_course_tier.py`): **T1** = specialised major course
(in ≤ 2 plans); **T2** = shared foundation (MATH/STAT prefix, or in > 2 plans);
**T3** = gen-ed (ENGL, GS, GSE, FE prefixes). Tiers are load-bearing on the
*seating order*, not only the score — core is seated first.

### 2.2 Legacy objective — 6-tuple (`TIMETABLE_TIERED_OBJECTIVE_ENABLED` = false)

```
(tier_a, unresolved_students, unassigned_courses, clashes,
 gap_minutes[+spread folded in], reserve)  [, instructor_idle]
```

### 2.3 Other soft preferences

| Term | Rule | Where |
|---|---|---|
| **Same-course same-day preference** | Sibling sections *prefer* the same day; a spread penalty prices deviation | `same_course_section_spread_penalty` |
| **Back-to-back detection** | Adjacent sibling meetings scored separately | `is_back_to_back_gap`, `has_back_to_back_pair` |
| **Instructor day compaction** | Post-build pass shrinking within-day instructor idle gaps, with layered student guards | `timetable_instructor_compaction.py`; flag `TIMETABLE_INSTRUCTOR_COMPACTION_ENABLED` (**true**) |
| **Late classes** | Only in a timetable whose staff ticked "Avoid late classes": fewer classes start at 15:45 or later (§2.5) | `timetable_late_classes.py` |
| **Warning-level overlap** | Cross-course sections sharing demand that do **not** block students — every student has a clash-free section pair, or fewer than 20 need both — flagged, does **not** block publish | `HARD_OVERLAP_THRESHOLD = 20`, `detect_board_conflicts` |

> ✅ **Online sessions are excluded from gap terms** (positions 4 and 8). An online
> class is attended remotely, so it neither creates nor bridges a campus gap.
> Gated by `TIMETABLE_ONLINE_GAP_EXCLUSION_ENABLED` (**true**) — see §2.4.

### 2.5 Late classes, avoided where staff ask for it (owner 2026-12-31)

The searches treat all hours of the day alike: among equal places the earlier one wins, and that
is all. The tick "Avoid late classes" in the Generate window changes that for one timetable. It
is off unless staff tick it, and kept with the timetable
(`TimetableScenario.avoid_late_classes`), so every run on it and every copy of it avoid them
too. Without it a run is exactly as before. (The old jobs `full_rebuild` and `optimise_current`,
which no page offers, place section by section and do not know the wish.)

- **What is late:** a class on campus that starts at 15:45 or later. An online class never is.
- **It is a wish, not a rule, and it buys no seat.** A class still starts late where students
  would lose a seat, or where no room is free earlier. Closing the late hours altogether (blocked
  times do that) costs seats.
- **Whole weeks are planned for it** (§1.7), for one department too. There a late class costs 4,000
  minutes of one student's waiting a week, and a request without a seat 20,000 in place of 8,000:
  more than all the classes of one section, four at most (`LATE_CLASS` and `NO_SEAT_AVOIDING_LATE`
  in `timetable_group_week.py`), and so more than a teacher's free day, which stays at 8,000. Of
  the weeks that are better the run goes on with the one in which the site's own seating leaves the
  fewest requests without a seat; of those with as many, with the one that has the lowest price.
  What §1.7 says of a planned week holds here too, also which searches are left out after it.
- **In a timetable of one department** a step of its own then takes the late classes that are
  left (`timetable_late_class_moves.py`), after the searches and before the timetable is saved,
  in Generate and in Optimise. The searches do not do that: they try the courses in which somebody
  has no seat, so a late class of any other course stays where it is. The step takes one
  section after the other. It tries every earlier week of the section, then those with one
  other section moved out of the way, and keeps the best that every optional step may keep.
  No class loses its room. It stops on counted work, so the same timetable always ends the
  same way. With the switch of §1.7 off it is all there is for the late classes.
- **The last stage finds rooms and seats** in general courses, and takes the first place that
  serves. In a timetable of one department it looks at the earlier hours first, and then the
  step above goes over the timetable once more, by the guards of that stage. A room at a late
  hour is still better than none. It moves no section that needs no shared room, like intensive
  English: such a move is not saved from there.
- **The ranking** charges the 4,000 minutes for each late class too, on the waiting. And it puts
  the requests without a seat in general courses before the waiting, where the score has 120
  minutes for one (§2.1): one late class would be worth 33 of them. So no number of late classes
  makes up for a seat.
- **No optional step adds a late class,** unless it wins a seat, a teacher's first free day or an
  English gain, or, in that last stage, a room for a class. And none sells a seat to be rid
  of one (`late_class_refuses`). The gates, the saved score and the pages keep the score itself.
- **What the result says:** "Late classes: 8", after Optimise "Late classes: 20 → 8".
- The new scheduler engine does not know the wish, so Generate refuses the tick with it.

---

## 3. Priority order (what wins against what)

1. Hard feasibility (§1) — never traded.
2. **Instructor daily cap wins against students** — a section may go unplaced rather than create a 4th same-day session.
2a. **English access (H-EA)** — V = 0 before the student score, but only among boards that place no fewer sections and keep every hard student position no worse; a hard rule (instructor clash, cap, teaching time, day off) always wins.
3. High-risk unresolved → student clashes → Tier-1 → Tier-2-over-tolerance.
4. Student cost (gap ⟷ soft enrolment, bounded trade). With the same-time rule on, a
   class apart from its teacher's other section counts here as 400 minutes (§1.5); with the
   week planned group by group, a class without a room as its minutes (§1.7); where late
   classes are avoided, each of them as 4,000 minutes, and the soft count of 5 goes before the
   whole cost (§2.5).
5. Soft count → reserve → same-course spread → instructor idle.

The mandatory instructor repairs (cap, clash) are **exempt from both rollback
gates** — they are judged against `score_before_instructor_passes` /
`safety_before_instructor_passes` so a required repair cannot be vetoed and
reinstate the violation it just cleared.

### 3.1 Instructor days off (`TIMETABLE_INSTRUCTOR_DAY_OFF_POLICY`, owner rulings 2026-10-19)

With instructor priority on, the default is a strict veto: no optional change
may raise any instructor's working days or idle minutes. With this flag on, the
owner's rulings replace it, judged **per instructor against the run's start**
(the saved board under the saved teacher map for Optimise Current; the winning
candidate for Generate):

- **R1** The teaching week is SUN–THU. Everyone keeps at least one day off where
  possible (at most 4 working days); no optional change **adds a 5th day**.
- **R2** A **spare** day off (an instructor on 3 working days or fewer) may be
  given up, never above 4 days, only for a student gain: the full score strictly
  better and the four hard positions each no worse — on every move that gives one
  up, and against the run's start.
- **R3** Whoever gives up a spare day may gain at most **60 idle minutes per day
  given up**, cumulative, against the run's start. A large total fall does not
  excuse more.
- **R4** One instructor's idle may rise only if the **total** instructor idle
  strictly falls.
- **R5** Compaction spends the day trade's student budgets only on a **first day
  off** (5 days → 4); a second or third day off must not cost students. The day
  trade's 255-minute idle allowance also covers a first day off only: freeing a
  second or third day off may raise that instructor's idle only when the total
  falls (owner, 2026-10-20).

Ranking (one key for every optional stage): the four hard student positions,
then instructors with no day off, then instructor idle net of the R3 and
first-day allowances, then the rest of the student score (with the same-time rule
on, plus the price of each class that stands apart, §1.5), then total working
days (spare days), then raw idle. Stage boundaries use a strict partial order
with a breach ratchet (a breach can only shrink), moves add R2 per move, and
a change of who teaches what (one teacher per section) is admitted only with no
worse coverage, no new violation, no instructor's days rising and a no-worse
instructor key. The runner blocks any final breach of R1–R4 (a mandatory
repair's included); Generate never blocks on a 5th day but now works against it
(owner, 2026-11-23). Two measures, both only with the policy active and teachers
in force: (1) the greedy placer keeps a section that sits on two boards on its
teacher's four days (`aligning_shared_section_days`; it fires for the board placed
second, counts online sections' meetings as teaching days, and is a soft cost
that never outranks a clash, an overlap or a room); (2) one bounded pass
(`timetable_five_day_repair`, run before the board is stored) moves one or two of
a five-day teacher's own sections to bring him to four, kept only when the hard
student positions are no worse and no other teacher's days rise
(`result["five_day_repair"]`; at most 300 evaluations, counted not timed; a section
shared by two boards has no alternative pattern, so only the placer can help it).
Whoever is still on five days is listed in `day_off_policy.audit.five_day_teachers`
(`fifth_day_added` compares with the saved board, which is empty for Generate).
Boards without teachers and runs with the policy off are unchanged. The constants 5, 4 and
60 are rulings in `timetable_optimisation_policy`, not settings. Off: the strict veto, unchanged.

---

## 4. Feature flags that gate constraints

| Flag | Default | Gates |
|---|---|---|
| `TIMETABLE_ENFORCE_LOCKS` | **true** | H6 locked placements |
| `TIMETABLE_PR4_INSTRUCTOR_CLASH_ENABLED` | **true** | H7 instructor clash |
| `TIMETABLE_INSTRUCTOR_LINKS_ENABLED` | **true** | per-section instructor identity (prerequisite for H7/H8) |
| `TIMETABLE_INSTRUCTOR_DAILY_CAP_ENABLED` | **true** | H8 daily cap |
| `TIMETABLE_INSTRUCTOR_DAILY_CAP` | **3** | cap value |
| `TIMETABLE_TIERED_OBJECTIVE_ENABLED` | **true** | 9-tuple objective |
| `TIMETABLE_TIERED_T2_TOLERANCE` | **3** | position 3 tolerance |
| `TIMETABLE_TIERED_SOFT_GAP_BUDGET` | **120** | position 4 trade |
| `TIMETABLE_CAPACITY_BUFFER` | **1.1** | H12 room sizing |
| `TIMETABLE_INSTRUCTOR_GAP_PENALTY_ENABLED` | **false** | position 8 (proven a no-op — see below) |
| `TIMETABLE_INSTRUCTOR_COMPACTION_ENABLED` | **true** | instructor compaction pass |
| `TIMETABLE_ONE_TEACHER_PER_SECTION` | **false** | one teacher per section (or "to be decided"): H7/H8 charged per section, the 15-session weekly ceiling and D10; needs `TIMETABLE_INSTRUCTOR_LINKS_ENABLED`. Off: byte-identical to before |
| `TIMETABLE_ONE_TEACHER_TIME_LIMIT_SECONDS` | **10** | wall budget of one whole assignment solve |
| `TIMETABLE_ONE_TEACHER_STAGE_DETERMINISTIC_TIME` | **1.0** | deterministic time of each of the assignment's lexicographic stages |
| `TIMETABLE_SAME_TIME_TEACHERS` | **false** | two sections of one course may meet when different people teach them (§1.5); needs `TIMETABLE_ONE_TEACHER_PER_SECTION` and `TIMETABLE_PR4_INSTRUCTOR_CLASH_ENABLED`. Off: byte-identical to before |
| `TIMETABLE_DEPARTMENT_SECTIONS` | **false** | in a timetable of several departments each opens the sections of its own students, with its own limits, and seats them there first (§1.6); needs `TIMETABLE_SAME_TIME_TEACHERS`. Off: byte-identical to before |
| `TIMETABLE_GROUP_WEEK` | **false** | Generate also plans whole weeks, group by group (§1.7); needs `TIMETABLE_DEPARTMENT_SECTIONS`. Off: byte-identical to before |
| `TIMETABLE_GROUP_WEEK_CEILING_SECONDS` | **600** | wall backstop of that search; it normally ends on counted tries |
| `TIMETABLE_INSTRUCTOR_DAY_OFF_POLICY` | **false** | the owner's day-off rulings R1–R5 (§3.1) instead of the strict per-instructor day/idle veto; needs `TIMETABLE_INSTRUCTOR_PRIORITY_ENABLED` |
| `TIMETABLE_ENGLISH_ACCESS_RULE` | **true** | H-EA English access (off = byte-identical to before) |
| `TIMETABLE_ENGLISH_BUNDLE_BALANCE` | **true** | The arrangement Generate's strategies start from: English sections split across AM and PM (only with the rule on) |
| `TIMETABLE_ENGLISH_BUNDLE_CHOICE` | **true** | Owner decision D19 (2026-12-21): the split is not mandatory. Generate surveys every other AM/PM arrangement of each English course (at most `TIMETABLE_ENGLISH_BUNDLE_CHOICE_MAX_PLANS`, default 8), runs the best-ranked `TIMETABLE_ENGLISH_BUNDLE_CHOICE_FINALISTS` (default 2) again as whole Generates and keeps the best finished timetable (only with the rule on; each finalist costs about one more Generate) |
| `TIMETABLE_ENGLISH_ACCESS_REPAIR_MAX_EVALUATIONS` | **60** | closing English pass: full evaluations |
| `TIMETABLE_ENGLISH_ACCESS_REPAIR_SECONDS` | **30** | closing English pass: wall budget |

---

## 5. Known gaps — constraints we do **not** model

Be explicit about these; they are data limits, not solver limits.

- **Instructor personal availability** — no per-instructor unavailable/preferred
  periods exist. Only occupancy (H7), the daily cap (H8) and scenario-wide
  blocked slots apply. "Instructor X can't teach Sunday" is **not** expressible.
- **Arbitrary room features** — room compatibility is type + capacity + gender +
  department + building only. No equipment/accessibility tags.
- **Walking distance / campus travel** — building/wing/floor exist but are not
  optimised (most rooms lack location metadata).
- **Student→section membership is not an input** and is not persisted. The
  evaluator performs an **ephemeral, greedy, risk-tier-ordered seating** to score
  a board; per-student clash/gap numbers are real *under that seating* but are
  neither globally optimal nor saved.
- **Instructor coverage is sparse** — in the AI/AI2/DS/DS2 M 1448-T1 cohort only
  5 course-rows (3 instructors, 25 of 168 meetings) carry an instructor, so H7/H8
  bind on that slice only.
- **Position 8 (instructor idle) is effectively inert** — measured on scn 627 it
  decided **0 of 6,661** moves, because a term last in a lexicographic tuple only
  breaks exact ties. Real instructor compaction requires the dedicated pass (§2.3).

### ~~Online courses counted as campus gap time~~ — **FIXED 2026-07-22** (moved to §2.4)

Kept here only as history; the live description is §2.4.

**Rule:** an **online** meeting must **not** create campus idle time.
A student attending an online class remotely has no on-campus gap before or after
it, so the minutes around it should not be charged to `gap_minutes`, and the
online meeting should not be treated as an on-campus anchor that "fills" a day.
The same applies to instructor idle (§2.3) and to attendance-day counts.

**Behaviour BEFORE the fix (historical):** the gap computation was online-blind:

- `_compute_total_state_gap()` collects **every** meeting of every seated
  section per day, and `_compute_day_gap()` sums
  `next.start_min − prev.end_min` across all of them, with **no online filter**
  (`timetable_student_assignment.py`).
- `timetable_student_assignment.py` — the module that owns **both** the seating
  and the objective — contains **zero** references to online courses, while
  `OnlineCourseLookup` is used in ~10 other modules (`timetable_rooming`,
  `timetable_autoplace`, `timetable_solver`, `timetable_workspace`,
  `timetable_repair`, …). The concept exists everywhere *except* the scorer.
- `SectionMeeting` carries **no online flag** (`day`, `start_min`, `end_min`,
  `slot_size`, `mask`), so the evaluator has no way to tell the two apart even
  in principle.

**Consequences**

1. `gap_minutes` (tuered position 4 / legacy position 4) is **overstated** for
   every student holding an online course, so the optimiser pays real on-campus
   quality to close gaps that do not exist.
2. It can actively pick a **worse** board: moving an in-person class to sit
   "next to" an online one scores as a gap reduction while changing nothing for
   the student.
3. Same distortion applies to instructor idle and to attendance/campus-day
   metrics.

In the AI/AI2/DS/DS2 M 1448-T1 cohort this was not hypothetical: **6 of 70
sections** are online (the meetings intentionally carrying no room).

---

## 2.4 Online sessions are excluded from gap chains ✅

**Rule.** An ONLINE session is attended remotely, so it neither creates nor
bridges an on-campus gap. It is excluded from:

- the **student** day-gap chain (`_compute_total_state_gap`),
- the **candidate pricing** used while seating (`calculate_added_gap` — an online
  candidate adds 0 gap, and an online section never anchors the chain),
- the **instructor** idle chain (`_compute_instructor_idle_minutes`).

A day containing only online sessions therefore scores **zero** campus gap.

**Implementation.** `SectionState.is_online` is resolved **once** when states are
built (`build_section_states_for_scenario`) from
`OnlineCourseLookup.codes_for_programmes(scenario.programs)`, matched on the
**bare** `TermSection.course_code` — *not* the planner `CODE::NAME` identity the
`SectionState` carries. The gap hot loops then just read a bool via
`_campus_meetings()`. The CP-SAT polisher copies the marker through, or a
polished board would be rescored as if every online session were on campus.

**Flag.** `TIMETABLE_ONLINE_GAP_EXCLUSION_ENABLED`, default **true**. With it off
no section is ever marked online, so the previous online-blind scoring is
reproduced **byte-for-byte** (verified: scn 643 flag-off = 112330, the historical
value).

**Measured impact (scn 643, AI/AI2/DS/DS2 M 1448-T1):**

| | flag off | flag on |
|---|---:|---:|
| Sections marked online | 0 | 6 |
| Student cost (pos 4) | 112,330 | 87,060 |
| **Real gap minutes** | **105,610** | **80,340** |

**−25,270 minutes (−23.9%)** of the reported student gap was phantom. Positions
0–3 (feasibility/tiers), soft count, reserve and same-course spread are all
unchanged — the fix is surgical.

> **Not covered yet:** attendance-day counts still treat an online-only day as an
> attendance day. If that metric starts driving decisions, apply the same
> exclusion there.

---

## 6. Enforcement points

| Stage | Enforces |
|---|---|
| Greedy (`timetable_autoplace`) | H1–H8, H10–H14 as candidate filters |
| V2 local / chain search | H7, H8, H10 per move (delta form) |
| CP-SAT polisher | H7, H8, H10 natively |
| SA polish (`timetable_local_search`) | H7, H8 (board-scoped — blind to cross-board) |
| Rooming (`timetable_rooming`) | H9, H11–H14 (**per board**, not global) |
| Repair passes | cap repair (H8, relocate-never-drop), clash repair (H7) |
| Persist-time backstop | H7 scenario-wide across every writer (observability; enforcement only at the V2 gate) |
| Publish gate | H15 critical conflicts block |

> **Known weakness:** rooming is **per-board**, so it cannot coordinate the shared
> room pool globally, and it sizes to *budgeted capacity × buffer* rather than
> actual enrolment. Both together are why a build can leave physical meetings
> unroomed. Manual/bulk placement writers do **not** enforce H8.
