# Project Memory

The rules and the history behind the timetable builder. Read it before changing how a
timetable is generated, optimised or repaired. What changed lately in the whole system is in
[CHANGELOG.md](CHANGELOG.md), and the decisions are in [DECISIONS.md](DECISIONS.md).

## Added in January 2027

- **Who teaches a course** is one list for the men and one for the women, named once by the department
  that teaches it, for the students of every department (ADR-042). A course of another college has a list
  for each department of ours. `core/services/course_teachers.py` is the only module that touches the
  table, and a list is saved only over the version its author has seen (ADR-039).
- **A finished timetable keeps its teachers** (ADR-034): a published one, and one whose term is running or
  over while a later one is planned. It holds with one teacher per section
  (`TIMETABLE_ONE_TEACHER_PER_SECTION`, on in production). All others work their teachers out of the lists at every reading, so
  a change on the Instructors page shows in every such draft at once. "Change teacher" is for one section.
- **A teacher's weekly limit** counts the credit hours of every section and is a hard rule of both
  planners (ADR-031).
- **Men and women have elective lists and section limits of their own** (ADR-035, ADR-036). Each table has
  one module (`term_electives.py`, `section_limits.py`), and who asks it names the side.
- **One count of the sections** (ADR-037): Section Planning and Generate ask the same two functions.
  Projects, training and the courses numbered 101 are never on a timetable and are added up apart.
- **"Term setup"** leads through all of this and keeps nothing of its own (ADR-038).
- **Late classes** are avoided only where staff tick it in the Generate window (ADR-032). Seats come first.
- **An elective that is being taken is not recommended again** (#512), so no seat is planned for it.
- **The solver's "none" is asked again** without its shortcut before a proven best goes up by one (#524).
- **Known limit:** two timetables of one term do not see each other. A teacher can stand in both at one
  time, and hours and "most sections" count in each alone. In one timetable of several departments all of
  it holds, but for five courses that the plans spell in two ways: there "most sections" counts for each
  spelling (ADR-042).
- **The old places stay for one release** and nothing goes by them: the table `course_instructors` (only
  joining two teachers still moves its rows), the old elective mappings and the column
  `programme_requirements.max_capacity`. A program older than the
  database saves into them, so keep the local copy of the program as new as its database.

## Added in December 2026

- **Jobs.** Generate, Rebuild and Optimise run in a process of their own, on private copies of
  the timetable (ADR-015).
- **Student groups** show what the regular students of a level need: regular students divided
  by the smallest section limit, rounded up. They are never the seated students, and nothing
  that builds a timetable reads them. See [docs/STUDENT-GROUPS.md](docs/STUDENT-GROUPS.md).
- **Regular students first.** With `TIMETABLE_REGULAR_FIRST_SEATING`, once everybody is seated,
  students change sections so that regular students wait less between classes. Nobody loses a
  course ([docs/REGULAR-FIRST-SEATING.md](docs/REGULAR-FIRST-SEATING.md)).
- **The exact seat stage** of Optimise Current, `TIMETABLE_EXACT_OPTIMISE`
  ([docs/EXACT-OPTIMISE-DOR.md](docs/EXACT-OPTIMISE-DOR.md)). Both are on in production and off
  by default.
- **Repair.** A section with two meetings may take any two days when it is repaired, also
  consecutive ones: day spread is a wish for building, not for repairing. The analysis can move
  a second section with the first, and says "not tested" where its time ran out.
- **English.** Generate tries the morning and afternoon arrangements of the English sections and
  keeps the one with the best finished timetable
  ([docs/ENGLISH-ACCESS-DOR.md](docs/ENGLISH-ACCESS-DOR.md)).
- **A manual move is never refused because of a clash.** It is saved and shown. Only days, times
  and sizes that cannot exist are refused.
- **Demand** counts only students who will come: dismissed, finally withdrawn, cancelled and
  graduated students no longer count for sections and seats. Students on leave do.
- **A course is its code and its name.** CS111, CS112 and PHYS103 are two courses each; ask
  `core/services/course_identity.py`, never the bare code.

## Current Product North Star

Generate and Optimise now put **instructor campus working days, then instructor
idle minutes** ahead of student schedule-quality tie-breaks. This is the user's
2026-10-10 direction. Hard student coverage, instructor constraints, locked
placements, contact minutes and delivery mode remain safeguards. Optional
improvements must not add a campus day or idle minutes for any individual
instructor. Optimise Current protects the saved week even through mandatory
cap/clash repairs: an incompatible repair rolls back and reports the remaining
constraint instead of silently granting a teacher exception. Full Generate
still prioritises repairing hard constraints while constructing its new board.

The classic selection policy lives in
`core/services/timetable_optimisation_policy.py`, controlled by
`TIMETABLE_INSTRUCTOR_PRIORITY_ENABLED` (default on). The serialized 6/7/9-element
student score is unchanged; instructor days/idle are separate metrics. Setting
the flag off restores the previous classic candidate-comparison policy. The
scheduler uses strict instructor days then gaps by default and confirms actual
student seating among finalists after room assignment.
See [real-data validation](docs/TIMETABLE-INSTRUCTOR-PRIORITY-VALIDATION.md)
for replay budgets, safeguards, results and remaining trade-offs.

The follow-up adds `timetable_secondary_recovery.py` and its atomic runner after
the teacher passes. It recovers soft-course seats and physical room coverage
inside per-teacher day/idle ceilings, protects both secondary counts, then
polishes student gaps without losing recovered seats. Room evaluation uses strict
per-meeting exact assignment, including capacity buffer, locked times,
externally owned rooms, gender and department eligibility (a lock never freezes
a room). Count-only solves share the exact model and distinguish
count proofs from full lexicographic proofs. Actual shortages include assigned
rooms that are undersized; the old blank-room count understated shortages.
Targeting follows congested room components and their blockers, including
unlinked teachers' sections, rather than wasting searches on capacity-impossible
meetings. Persistence preserves placement/meeting identities, locked times
and unchanged meetings; local rollback retains preceding mandatory repairs.
`TIMETABLE_SECONDARY_RECOVERY_ENABLED` defaults on with 45 seconds/12 recovery
iterations and bounded polishing in the same remaining budget. Turning off
instructor priority also skips this pass for legacy compatibility.
See [secondary validation](docs/TIMETABLE-SECONDARY-RECOVERY-VALIDATION.md).

The follow-up UI fixes add canonical read-only scenario quality, coordinated
toolbar/background-card job ownership, server-side write guards, safe running
cancellation with complete snapshot restoration, repeated Undo/Redo support,
saved-board manual section search, accessible responsive menus/tabs, and scoped
Graph/Split navigation (the MRI page was deleted on 2026-12-26). Cancellation is cooperative at V2 phase/scheduler
progress boundaries; Classic checks at call completion. A live worker cannot
be stale-swept locally, and lost ownership prevents later restoration over
manual edits. Browser tests used a copy of real scenario 663; cancellation
restored all snapshot fields and retained 18 instructor days/780 idle minutes.
The final broad regression run passed 1,120 tests (3 existing skips). See
[UI validation](docs/TIMETABLE-UI-VALIDATION.md). The local main server uses
port 8001; the temporary browser test server on 8002 was stopped.

Final replay of the user's latest saved AI/DS board recovers soft unresolved
18 -> 2 and true room shortages 3 -> 2 while retaining 18 instructor days and
reducing idle 780 -> 755 minutes. A three-meeting Sunday repair removes the
existing instructor clash without losing hard student coverage. It preserves
shared physical groups and locks; failed Current-mode attempts restore the
original board and report remaining violations accurately. The earlier compact
AI board improves soft 17 -> 4 and idle 380 -> 370 with 20 days unchanged;
IS/IS2 improves soft 28 -> 1 and rooms 16 -> 2 (no instructor links). Student
gaps can increase as additional enrolments are seated. The remaining two classic
room deficits per cohort are capacity-impossible under the existing inventory.

The timetable builder is optimised for actual student outcomes, but **not all
enrolments are worth the same**. The flat "register every student where
feasible" goal was replaced by a **course-tier-aware** policy (merged PR #40 /
#41), because chasing the last few low-value enrolments inflated student
schedule gaps by up to +233%.

Resolution priority depends on the course's tier, derived from the curriculum
(`ProgrammeRequirement` plan counts + code prefixes):

- **Tier 1 — specialised major courses** (in <= 2 programme plans). Enrolment is
  hard. Never traded for schedule quality.
- **Tier 2 — shared foundations** (`MATH`/`STAT` by prefix, plus any course
  required by **> 2** plans, e.g. CS111/PHYS103 service courses). Up to
  `TIMETABLE_TIERED_T2_TOLERANCE` (default 3) unresolved seats **per course** are
  acceptable; the excess is near-hard.
- **Tier 3 — general education & free electives** (`ENGL`/`GS`/`GSE`/`FE`). Soft:
  a student can take these in another section university-wide, so they are only
  seated when cheap.

Gaps and gen-ed enrolment trade on **one** axis (a bounded trade), not strict
priority: the objective's student-cost term is
`real_gap_minutes + TIMETABLE_TIERED_SOFT_GAP_BUDGET * soft_unresolved`
(budget default 120), so a soft course is seated exactly when doing so adds
fewer than `budget` gap-minutes. `budget = 0` reproduces strict quality-first.

Also true of the objective now:

- Real student gap-minutes are **unbundled** from the same-course *spread*
  pseudo-penalty (they used to be summed into one number, which is why old "gap"
  figures were inflated).
- A high-risk (`RiskTier.A`) student with an unresolved **T1/T2** course
  overrides everything; a high-risk student with only a T3 course does not.

Still true:

- Protect already registered students from losing courses.
- Minimise moved students and section changes.
- Keep hard timetable constraints valid.
- Treat cross-board conflict counts as diagnostic/safety signals, not the main
  optimisation target.

**The policy lives in BOTH the scoring and the seating.** See
[docs/TIERED-OBJECTIVE-DOR.md](docs/TIERED-OBJECTIVE-DOR.md) before changing
either — it documents two traps that have already been fallen into once.

## Timetable Repair / Move Optimisation Direction

The selected-section slot workflow should answer:

> If section X moves to a new slot, can the system rearrange students across
> available sections, possibly across multiple courses, so blocked students can
> register while existing registrations are protected as much as possible?

This is not a simple empty-slot check and not only a direct unresolved-count
preview. Candidate slots should be evaluated after the best available student
reallocation is solved.

## Graph Usage Clarification

The current selected-section move optimiser does not use Neo4j or the timetable
graph twin as its decision engine.

What is used now:

- An in-memory, graph-shaped affected-component expansion:
  students -> current/requested courses -> sections -> neighbouring students.
- Solver-native indexes such as `sections_by_course`, `students_by_section`,
  `courses_by_student`, and `requested_courses_by_student`.
- CP-SAT/min-cost-flow/LNS repair solving on the bounded component.
- Student time-conflict edges are converted into `AddAtMostOne` and pairwise
  CP-SAT constraints.

What exists separately:

- `core/services/timetable_graph_twin.py` builds a disposable scenario graph
  and can sync/view Neo4j data for relationship analysis and explanation.
- That graph twin is useful for diagnostics, visual explanation, and future
  cascade visualization, but it is not currently wired into
  `SectionMoveOptimisationEngine`.

## Naming Decision

Public/service concept:

- `SectionMoveOptimisationEngine`

Reason:

- The feature is broader than "repair"; it evaluates section movement options
  by actual student-registration outcomes.

Important implementation detail:

- `core/services/section_move_optimisation.py` is the public facade for the
  selected-section workflow.
- `core/services/timetable_repair.py` remains the audited implementation layer
  for candidate generation, solving, approval, apply, rollback, reporting,
  jobs, and global plans.
- Do not delete `timetable_repair.py` just because the UI wording changed. It
  is still active infrastructure.

## Recently Completed

### Tiered objective (PR #40, merge `6299ea8`) + tier-aware seating (PR #41, merge `0940576`)

- Replaced the flat lexicographic objective with a **course-tier-aware** one.
  New module `core/services/timetable_course_tier.py` classifies each course
  (pure `classify_course_tier` + an `lru_cache`d global plan-count read that is
  invalidated by a `post_save`/`post_delete` signal on `ProgrammeRequirement`).
  `build_course_tier_map_for_scenario` builds a per-run map keyed by the
  `course_key or course_code` identity the evaluator sees, so the hot loop is one
  `dict.get` — no DB per eval.
- Objective is a fixed **9-tuple** when the flag is on (smaller = better):
  `(high-risk, clashes, T1-unresolved, T2-over-tolerance, student-cost,
  soft-count, reserve, spread, instructor-idle)`. Position 4 is the bounded
  trade; pure real gap is recoverable as `score[4] - budget * score[5]`, which
  `decode_score` does.
- Threaded through **every** stage: V2 rank/local/chain/CP-SAT, the SA rebuild
  gate, cap/clash repair, compaction, and the interactive move-preview. Every
  positional score consumer was made layout-aware via shared accessors
  (`is_tiered_score`, `reserve_used_of`, `instructor_idle_of`,
  `strip_instructor_idle`, `decode_score`), including the v2 safety gate and the
  two workspace JS decoders.
- **PR #41 — the seating half.** The objective *scored* by tier while
  `assign_courses_for_student` ordered a student's courses purely by scarcity, so
  a scarce Tier-2 service course could take the slot a Tier-1 core course needed.
  Fixed by leading the sort key with the tier rank (scarcity stays the
  within-tier tiebreak) and repairing unresolved courses core-first.
- **Invariant introduced by #41:** `course_tiers` is now load-bearing on the
  *assignment*, so **any caller that reconstructs seating must thread the tier
  map** or it models a board that was never built. Threaded into
  `timetable_plan_lens`, `timetable_repair`, and `timetable_repair_domain`.
- Both flag-gated by `TIMETABLE_TIERED_OBJECTIVE_ENABLED`, **default ON as of
  2026-07-16**; `=false` restores the legacy objective byte-identically.
  Validation command:
  `python manage.py tiered_objective_report [scn...] [--fast] [--soft-budget N]`
  runs the pipeline OFF vs ON inside a rolled-back transaction (no persist).
- Measured on real scenarios: core unresolved -> 0, clashes 69 -> 0, real gaps
  -13%..-32%, and far fewer gen-ed dropped than strict quality-first.

### Earlier

- Refactored the selected-section repair flow into blueprint-shaped component
  boundaries in `core/services/section_move_optimisation_components.py`.
- `analyse_timetable_repair` now builds the affected component through
  `AffectedComponentBuilder`.
- `evaluate_repair_candidates` now routes candidate generation, candidate
  solving, objective ranking, impact scoring, and audit persistence through the
  blueprint components instead of direct inline orchestration.
- Added focused component tests in
  `tests/test_section_move_optimisation_components.py`.
- Added `SectionMoveOptimisationEngine` facade.
- Routed selected-section analyse/detail/approve/apply/rollback views through
  the new facade.
- Kept audited repair functions as the underlying implementation for jobs,
  global plans, rollback, reports, and tests.
- Changed selected-section visible wording toward "Move optimisation".
- Removed obsolete second-click exact-repair UI branch. Repair/optimisation
  slots now use the direct apply-ready flow.
- Added generated-scenario baseline materialisation so an applied candidate can
  write audited `StudentTermSection` rows when a generated scenario did not
  already have persistent student-section assignments.
- Changed exact repair candidate preselection so scanned slots are ordered by
  actual student-outcome preview first. The CP-SAT budget now goes to slots
  that reduce unresolved students/courses before visually clean board slots.
- Changed global unresolved-student scan target selection to cover one
  placement from each unresolved-course hotspot before spending remaining scan
  budget on extra sections of the same course.
- Fixed simulation run rows so unsolved/no-exact candidates no longer appear
  as `unresolved_blocked = 0`; they carry the target unresolved count and rank
  behind real recovery.
- Added explicit selected-section move scopes:
  `single_session`, `all_sessions`, and `lectures_only`.
- Scoped moves are carried as a candidate move-set through slot generation,
  actual student-outcome preview, CP-SAT meeting replacement, apply preflight,
  apply, and rollback. `single_session` remains the default.
- The first multi-session implementation preserves the selected section's
  existing relative day/time pattern when evaluating companion lecture/lab
  sessions.
- Bumped the repair cache version to avoid reusing old candidate ordering
  results.
- Verified the direct slot apply path in the browser on a generated scenario:
  approval and apply succeeded, placement moved, student changes were written,
  and rollback remained available.

## Current UX Expectations

- The first quick board-level slot badges should not be treated as final
  student-outcome evidence.
- During actual section-move optimisation, show the UI as actively calculating
  rather than showing misleading fast results.
- A valid apply-ready slot should allow direct click to approve/apply the exact
  audited candidate.
- Rejected slots must show why they were rejected.
- Filtered panes should be treated as filtered views for slot availability.
  Do not reject a filtered AI pane slot just because a non-filtered hidden
  section occupies the same visual pane slot.

## Data/Domain Notes

- ENG101 and ENG102 alone use the shared `ENG_INTENSIVE_V1` weekly policy:
  SUN/MON/WED/THU, all 09:00–12:00 or all 13:00–16:00. Each section selects one
  whole pattern. They require no room assignment (owner clarification,
  2026-10-10), while actual times and instructor/student constraints remain
  active. Keep ordinary courses unchanged; do not infer English labs from
  180-minute durations. One locked meeting protects all companions and board
  copies. Saved timetables are not migrated; generate new ones to use this rule.
  See `docs/TIMETABLE-ENGLISH-PATTERNS-VALIDATION.md` for checks and limitations.
- A scenario may teach a 3-credit course as **two 100-minute meetings a week**
  (`ScenarioSectionBudget.meeting_pattern = "2x100"`, owner 2026-11-10): two
  different days, the 100-minute (lab-grid) columns, a LECTURE room (room type
  stays credit-gated). It is an ordinary duration shape, not a course meeting
  policy, keyed by the budget row (course_key, never the bare code). Every
  engine reads it through `get_meeting_pattern(..., meeting_pattern=)`, whose
  keyword is required on purpose. Changing it moves no placement: Check warns
  about sections of another shape (an online course's meetings in online-only
  windows excepted); remove them and Optimise (or Full rebuild).
- A programme sets the default weekly meetings of its 3-credit courses
  (`ProgrammeRequirement.meeting_pattern`: `""` not set, `"standard"` or
  `"2x100"`; owner 2026-11-10 "per programme", Male and Female alike) in
  Section Planning -> Advanced: Weekly meetings, whose service
  `programme_meeting_pattern_editor` is the only writer. Generate copies into a
  NEW scenario's budget the value the scenario's programmes agreed on
  (`timetable_meeting_shape.merge_programme_patterns`: a programme that set
  nothing abstains; any disagreement keeps the credit default and is listed in
  `department_meeting_patterns`, and so does an identity its programmes' rows
  teach at different credit hours, 3 in one plan and 4 in another); the
  scheduler engine is handed Generate's per-course map
  (`build_params["meeting_patterns"]`). A saved scenario never
  changes by itself: the workspace marks a course that differs from its
  programmes' value and offers "Use programme defaults". Importers keep a vote
  only on the same 3-credit course identity and report what they dropped; the
  release seed carries it. A course a programme reaches only through an
  elective slot has no vote there yet: set it per scenario.

- `StudentTermSection` is the persistent student-section assignment table.
- Generated scenarios may initially have no `StudentTermSection` rows; the
  evaluator baseline can be materialised at apply time when needed.
- Scenario-level student demand is represented through scenario demand/request
  structures. Avoid adding duplicate request models unless the app truly needs
  a new normalized source of truth.

## Useful Verification Commands

```powershell
python manage.py check
python -m py_compile core\services\section_move_optimisation.py core\timetable_workspace_views.py core\services\timetable_repair.py core\services\timetable_repair_domain.py
node --check static\js\page-timetable-workspace-split.js
```

## Local Entry Points

- Planner (staff, for one student): `/planner/`
- Term setup: `/ops/term-setup/`
- Section Planning: `/section-planning/`
- Instructors: `/instructor-management/`
- Move students: `/ops/section-moves/`
- Sections Import: `/ops/sections-import/`
- Timetable workspace: `/timetable-workspace/`
- Split timetable workspace: `/timetable-workspace/split/`
- Backend API namespace used by the split workspace: `/ops/tw/`
