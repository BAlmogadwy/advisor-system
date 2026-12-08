# Exact seat counts inside Optimise Current (step 3): definition of ready

> **Status: DRAFT for the owner's approval (2026-12-08).** No production code is
> written until the owner says go, and nothing is deployed or switched on without
> a separate yes.
>
> This is step 3 of the owner's plan for exact student seating:
> - **Step 1** shows the proven-best seat counts beside the greedy ones. It is live
>   as release B1208 (PRs #342 to #345).
> - **Step 2** is "Suggest moves": single-meeting moves ranked by the proven-best
>   seating. It is live as release M1208 (PRs #348 and #349).
>
> Both steps are display only, and guard tests keep the exact modules out of every
> engine path. Step 3 is the first time the exact counts would change what the
> engine does. That deliberately narrows the display-only rule, so it needs this
> DoR and the owner's explicit go.

## 1. The change in one paragraph

Optimise Current (the classic workspace's "Optimise current", the V2 optimiser)
gets one new stage, the **exact seat stage**. It runs after the CP-SAT polish and
before the board is saved. It looks among the local search's own moves (one
section to another time pattern) for those that the **proven-best seating**
(`timetable_exact_seating`) says seat more at-risk students or more required
requests. It takes the best such move only when:
- every rule the engine checks today still holds, and
- the panel's own (greedy) counts get no worse.

It repeats until no move helps or its budget runs out. Every stage before it runs
exactly as today. With the switch off, which is the default, the optimiser is
byte-identical to today.

## 2. Words used here

| Word | Meaning |
|---|---|
| **board** | One whole timetable of a scenario as the seating sees it: all its programme-term boards together, because students are seated scenario-wide. This is the exact modules' meaning. Here it never means one `DeliveryBoard`. |
| **greedy counts** | What the panel shows first. `assign_students_to_sections` builds one seating in priority order plus one repair pass, and `evaluate_assignability_lexicographic` scores it as the 9-tuple. |
| **exact counts** | `exact_seat_counts` / `best_single_moves`: the fewest unseated students and requests the board allows under the same seating rules. The goals are proven in order: `high_risk`, `t1`, `t2_over`, `total`. |
| **required block** | At-risk students (score position 0), T1 unseated (2) and T2 over tolerance (3). Position 1 (seated clashes) depends on the seating but is 0 except where a section overlaps itself, a data defect. |
| **flexible** | T3 plus T2 within tolerance: the greedy's position 5, and the exact `total` minus `required`. |
| **unknown** | The exact counts could not be proven: `too_large`, `out_of_time`, `not_proven`, or any other error (`assessment_failed`). |

**What the exact count promises.** It is the most students *any* seating could
seat on that timetable, under the panel's own rules.
- The app never seats students for real. Neither seating is saved
  (`docs/TIMETABLE-CONSTRAINTS.md` §5).
- So the stage improves how well the timetable can serve demand.
- The panel's greedy number stays a conservative one-seating estimate, shown first.

## 3. Why: what was measured (2026-12-07/08)

**Live scenario 71** (637 students, 94 sections). The greedy reads at-risk 5,
required 59, flexible 9, total 68 (5/59/9/68). The proven best is 4/22/13/35. Prod
proved it in 0.8 s.

**The greedy mis-ranks moves.** On 71 it calls moving CS163 S1 the best single
move (required −21). The exact count says −4. The locked CS114 S2 lab move is −17
greedy and −16 exact. After the best verified plans the panel still shows 26 and
25 required misses where the truth is 5 and 2, so it cannot tell the two plans
apart.

**The greedy misleads the search.** In a test of 60 random single-section moves
per board, both scores judged each move:
- The verdicts on the required block differ on 0/60 (663), 25/60 (665), 22/60
  (666) and 18/60 (669).
- 17 greedy "improvements" are counts the exact score calls unchanged.
- 7 of those 17 are truly worse moves that the engine's order would accept. For
  example, 666 DS451 onto CS163 adds 27 unseated requests and 10,005 idle minutes.
- These were random moves, not the engine's gated moves. PR-A (§8) measures the
  real rate.

**An exact score is affordable** (prototype, this PC):
- 3–69 ms per candidate with HiGHS and an exact price screen.
- 21–106 ms per candidate with mathopt and GLOP.
- For comparison, the greedy evaluation costs 2.9 / 12.2 / 12.3 / 226 ms on
  663 / 665 / 666 / 669.

The product search of step 2 (`best_single_moves`, behind Suggest moves) ranks
the candidate single-meeting moves of prod boards 71, 61 and 70 by proven counts
in 3.6–8.6 s.

**Why one stage, not every evaluation.**
- One Optimise click evaluates about 10^4 candidates.
- Every gate, hotspot list and side band reads the greedy
  `TimetableEvaluationResult`.
- Swapping its seat positions everywhere would raise each candidate's cost 2–4
  times and change every stage at once. One extra stage can be measured, switched
  off and reasoned about on its own.

## 4. Design

### 4.1 Where the exact score enters

```
Optimise Current (_optimise_current_timetable, timetable_optimizer_v2.py)
  baseline (greedy) → local search → chain search → CP-SAT polish
  → [NEW] Step 5b: exact seat stage   ← only here, only with TIMETABLE_EXACT_OPTIMISE on
  → persist + rooming + meeting sync → teacher re-pick → instructor repairs
  → English access close → compaction → secondary recovery
runner (run_v2_optimisation_guarded): snapshot → run → rollback gates → second try
```

- **Step 5b works in memory**, on `sections_by_id` and `current_eval`, as the
  CP-SAT polish does. It writes nothing. Saving stays the optimiser's job.
- **It runs only under the tiered objective** (production's layout). Under the
  legacy layout it is skipped with reason `legacy_layout`.
- **The exact score enters nowhere else.** Not in the candidate scoring of the
  local, chain or CP-SAT stages. Not in the repairs, compaction, recovery or
  Generate. Not in the runner's gates or the second try's choice. Not in the
  panel, the previews or Suggest moves.

### 4.2 One iteration of the stage

1. **Prove the current board** with `best_single_moves`' own base solve. It is
   cold, under the board ceiling of §4.5.
2. **Build the candidates.**
   - They come from `generate_all_repattern_moves(sections_by_id, pattern_catalog,
     locked_section_ids=locked)`: the local search's own re-pattern moves, from
     the same pattern catalogue.
   - The same exclusions apply. Locked sections are out: any locked placement
     freezes the whole section's time (`build_locked_section_ids_for_scenario`).
     External shared sections are out, and so are online sections.
   - Each move becomes `Move(section_id, meetings=<the whole pattern after the
     move>, locked=False)`.
   - Swap moves (two sections) are out, because the exact search handles one
     section per move.
3. **Rank by proven counts.** `best_single_moves(..., admissible=..., keep=5,
   max_checked=N)` ranks the candidates by proven counts, using its Lagrangian
   bound, dominance and warm-started LPs. Its `unlocked` lists of the `high_risk`
   and `required` groups are read, in that order.
   - `admissible` applies the local search's structural gates to the moved board.
     These gates are same-course overlap, section day-run (flag), teaching-time
     availability, the daily cap and instructor clash, all delta-scoped.
   - They are the same functions the local search calls today. The block is moved
     into one shared helper that both stages call, so no rule is copied (the July
     review's "one rulebook" lesson).
4. **Try the winners in rank order.** For each winner: apply the move, run the
   greedy evaluation once, and test the acceptance rule (§4.3). The first that
   passes is kept.
   - A refused move is left out until the board changes.
   - When no listed row passes, the search runs again without them, within the
     iteration's work cap.
5. **Stop** when any of these happens:
   - no admissible move improves the proven counts (`converged`);
   - the accepted-move limit is reached;
   - the work cap is spent;
   - a ceiling is reached;
   - the base board turns unknown (§4.6).

### 4.3 The acceptance rule

A move from board *b* (the board in hand) to board *m* is taken only when all
three hold:

**(a) Today's per-move vetoes, unchanged.**
- Under the day-off policy (on in production), these are `DayOffPolicy.step`'s
  vetoes:
  - the hard positions no worse;
  - no rise in overloads or teaching-time violations;
  - the English access V veto (`refuse`);
  - no new day-off breach and no fifth day;
  - a working day given up only for a strictly better greedy score (R2);
  - no spare day paid in idle.
- Otherwise they are `evaluation_is_better`'s vetoes: the V veto and, with
  instructor priority, the hard positions, overloads, availability, complete
  teacher evidence, and day and idle regressions.
- Both relations are split into "vetoes" and "ranking" with no change of
  behaviour: each relation stays `vetoes and ranking`, byte-identical, proved as
  in §6.

**(b) The panel's greedy required block is no worse.** Greedy positions 0–3 of
*m* must each be ≤ *b*'s. With instructor priority or the day-off policy this is
already part of (a). It is stated here because with priority off it is not.

**(c) The exact required block is strictly better.** *m*'s `(high_risk, t1,
t2_over)` must be lexicographically below *b*'s.
- A flexible-only gain is not a reason to take a move (decision O2).
- A move that improves the required block may cost flexible seats, as the tiered
  order allows.

What follows from (a)–(c):
- **The runner's rollback gate can never fire because of the stage.**
  `optimiser_student_outcome_regression` blocks a run when a greedy position 0–3
  rises above the baseline. Every stage move keeps positions 0–3 ≤ the board in
  hand's, so any rise the gate sees was there without the stage.
- **English access.** V never rises. Lowering V stays the English close pass's
  job (`docs/ENGLISH-ACCESS-DOR.md` D1–D4 unchanged).
- **The tiered goal order holds.** The order is at-risk, then T1, then T2 over
  tolerance. The bounded trade (gap + 120 × soft) for flexible seats is untouched
  (`docs/TIMETABLE-CONSTRAINTS.md` §3: items 1, 2 and 2a outrank 3, which outranks
  4 and 5).

### 4.4 Which board is saved

Today the search's board is saved when `stage_is_better(searched, baseline)`
holds; otherwise nothing is saved.

**Where the stage starts.** It starts from the board that would be saved:
- the searched board, when that test holds;
- otherwise the baseline board, as if the search had found nothing.

**When its result is saved.** A per-move relation does not compose across a stage
(the comment on `stage_is_better` says so). So the stage's output is saved only
when it passes the stage-boundary vetoes against the baseline:
- the hard positions;
- overloads and teaching time;
- V;
- day-off breaches and the fifth day.

If it fails them, the stage's moves are dropped, today's decision stands, and the
stage reports `dropped_at_boundary`.

The week-closure guard, rooming, meeting sync and every later pass run exactly as
today. With the switch off, or when the stage takes no move, the decision is
today's, unchanged.

### 4.5 Time and work budgets

The seating is scenario-wide, so there is no budget per programme-term board.

| Scope | Wall-clock ceiling | Deterministic work cap | Basis |
|---|---|---|---|
| **One evaluated board, cold** (the stage's base board, each iteration) | 5 s | none: a proof either finishes or is unknown | Prod 71 proves in 0.8 s; local boards under 1 s. The panel allows 3 s, the bench 20 s. |
| **One moved board, warm** | inside the iteration's ceiling | counted in `checked` | Prototype: 3–69 ms per candidate (HiGHS) or 21–106 ms (GLOP). |
| **One iteration** (every candidate of the base board) | 20 s | `checked` ≤ N_iter (provisional 300) | Step 2 ranks the moves of prod 71/61/70 in 3.6–8.6 s (71: about 5 s here, 12 s on the server). |
| **One run** (the whole stage, per Optimise Current attempt) | 120 s | at most 20 accepted moves, and Σ `checked` + greedy evaluations ≤ N_run (provisional 3,000) | Adds at most 2 minutes to a click that takes 4–7 minutes today (local, production flags). |

- **The provisional caps are calibrated in PR-B on the bench boards.** The target
  is that the stage ends on convergence or its work cap, never its ceiling, with
  at least 2× margin.
- **Stopping on work keeps a seeded run repeatable**, as `timetable_work_budget`
  promises for every other search (#266).
  - The stage records its stop with `record_search_stop("exact_seats", ...)`.
  - When a ceiling ends it, the run reports `repeatable: False`, like every other
    stage. That is expected on a slower server.
- **What the work cap needs.** `best_single_moves` gains an optional `max_checked`
  (default `None` = today). Suggest moves keeps its 30 s budget and behaviour.
- **One HiGHS thread.** The stage adds no solver call site of its own. It solves
  only through `timetable_exact_moves`' existing GLOP (`threads=1`) and HiGHS
  (`int_options["threads"] = 1`) paths.

### 4.6 When the exact count is unknown

**The rule.** Unknown is never "better". It never blocks the rest of Optimise
Current, and it never fails, blocks or rolls back a run. Every move the stage has
already taken was proven better when it was taken, so it is kept.

| When | `too_large` (weeks > `BEST_SEATS_MAX_WEEKS`, 150,000) | `out_of_time` | `not_proven` (solver trouble) | `assessment_failed` (any other error) |
|---|---|---|---|---|
| **The first base board** | Stage skipped. The run continues exactly as with the switch off. | Same | Same, and a warning is logged | Same, and `logger.exception` |
| **A moved board inside an iteration** | That move is not taken. The same new time is refused again at once (`ext_too_large`). | That move is not taken; the iteration stops, as its ceiling has passed | That move is not taken; the search goes on (step 2 already behaves this way) | The error escapes `best_single_moves` (it catches only `ExactSeatingUnavailable`): the stage stops, keeps its moves so far, and `logger.exception` |
| **A later base board** (after k accepted moves) | Stage stops and keeps its k moves | Same | Same, and a warning is logged | Same, and `logger.exception` |

The run reports the reason in `result["exact_stage"]["reason"]`. The bench treats
an unknown count as a failure of the pass bar, never as a dropped row (§7).

### 4.7 What the run reports

The run result gains `result["exact_stage"]`. It is absent when the switch is
off, so the result keys are byte-identical.
- `ran`, `reason`.
- `before` and `after`: the proven `high_risk`, `required`, `flexible` and
  `total` of the stage's input and output boards.
- `moves`: one entry per move taken, with the section, from and to pattern ids,
  and the proven counts after it.
- `iterations`, `checked`, `seconds`, `stop` (`converged`, `move_limit`,
  `work_limit`, `wall_ceiling`, `unknown_base` or `dropped_at_boundary`).
- `refused`: counts by cause (`greedy_hard_worse`, `english_v`, `teacher_rules`,
  `overload`, `availability`). The first of these is the evidence for decision O1.

No UI change in step 3 (decision O7). After a run, the panel's "best N" already
shows the result.

### 4.8 Switch and settings

These are read through `timetable_flags.py` helpers, as every `TIMETABLE_*` flag
is, so the bench records them through its generic dump.

| Setting | Default | Meaning |
|---|---|---|
| `TIMETABLE_EXACT_OPTIMISE` | `false` | The switch |
| `TIMETABLE_EXACT_OPTIMISE_SECONDS` | `120` | The run ceiling |
| `TIMETABLE_EXACT_OPTIMISE_MAX_MOVES` | `20` | Moves taken per run |
| `TIMETABLE_EXACT_OPTIMISE_MAX_WORK` | calibrated in PR-B | The run's work cap |

The board ceiling (5 s), the iteration ceiling (20 s), `keep` (5) and the weeks
guard (`BEST_SEATS_MAX_WEEKS`) are module constants, as the panel's are.

There is no migration and no new package: mathopt's GLOP and HiGHS come with the
pinned OR-Tools 9.15, and `highspy` stays tools-only.

## 5. What must not change

| Rule | How this design keeps it | What holds it |
|---|---|---|
| **A lock freezes time only**; the room may change; external sections are fully frozen | Candidates come only from `generate_all_repattern_moves(..., locked_section_ids=locked)`, so locked, external and online sections never move. Rooms are re-assigned after persist by today's rooming pass (`respect_locked=True`), unchanged. | New test: a board whose best proven move is a locked section's, and another where it is an external section's; the stage moves neither. |
| **A manual move is never refused for any clash** | The stage is engine-only. The move, switch-pattern and create endpoints, the Move dialog, the previews and Suggest moves are not touched. | The guard (§6): only Optimise Current and the bench can load the stage. The manual-move tests are unchanged. |
| **The English access rule** | V is vetoed on every move (§4.3a). English sections move only between their policy patterns (the same generator). The English close pass after the search is unchanged. English tolerance is 0 in the exact rules too (`_Rules.tolerance_of`). | New test: a move that seats more by the exact count but raises V is refused. |
| **The tiered goal order** | The stage's key is (at-risk, T1, T2 over) in that order. A flexible-only gain is never taken. The 9-tuple layout and its readers are unchanged. The legacy layout skips the stage. | New tests: an at-risk gain beats a larger T1 gain; a required gain that costs flexible seats is taken; a flexible-only gain is not; the legacy layout skips the stage. |
| **HiGHS always `threads=1`** (one HiGHS thread scheduler per process) | The stage adds no solver call site. | New repo-wide guard: every file under `core/` and `scheduler/` that names `SolverType.HIGHS` is on a reviewed list (today `timetable_exact_seating.py` and `timetable_exact_moves.py`), and each call site sets `int_options["threads"] = 1`. A runtime spy, like `test_every_solve_runs_on_one_thread`, covers the stage. |
| **Online saved exam timetables are untouched** | No exam module changes. Every measurement runs on local database copies (`bench_timetable` refuses the real `db.sqlite3` and anything that is not SQLite). Live checks stay read-only, in rolled-back transactions. | The PR file lists, checked at review |
| **Nothing on the MRI page** | Step 3 changes no template, JS or CSS at all. MRI: out of scope (owner). | The PR file lists |
| **Today's optimiser with the switch off** | Every new branch sits behind the switch. The relation split (§4.3a) is a pure refactor. | Flag-off board digests identical to master on 2 seeds × 4 scenarios; the policy's existing tests; an oracle test (§6) |
| **The runner's rollback and safety gates; the second try's choice** | Not changed. §4.3 shows the stage cannot trip the student gate. The stage runs inside each attempt. | Existing runner tests, plus a test that a stage-only run is never rolled back |
| **Day-off rulings R1–R5, the one-teacher map, the repairs, compaction and recovery** | Not changed. The stage applies today's vetoes as they are. | Existing tests |
| **Panel, Issues rows, Move preview, Suggest moves** | Not changed | Existing tests |

## 6. Guard tests: what changes and how the display-only rule narrows

**The rule today.** The exact family (`timetable_exact_seating`,
`timetable_exact_moves`, `timetable_move_suggestions`) is display and measure
only. `tests/test_tw_best_seats.py::test_no_engine_module_loads_the_exact_family`
allows exactly three readers, each importing lazily:
- the quality read, which may load `timetable_exact_seating`;
- the bench, which may load `timetable_exact_seating`;
- the workspace views, which may load `timetable_move_suggestions`.

**The rule after step 3.** The exact family stays display and measure only, with
**one** exception: Optimise Current's exact seat stage, behind
`TIMETABLE_EXACT_OPTIMISE`.
- No other engine path loads any family member. That covers Generate, the
  repairs, recovery, compaction, the split page's previews, Suggest moves, the
  scheduler, the planner, exports and exams.
- Display features still never write engine inputs.

| Test | Change |
|---|---|
| `test_tw_best_seats.py::test_no_engine_module_loads_the_exact_family` | `EXACT_FAMILY` gains `timetable_exact_optimise` (the new stage module). `EXACT_READERS` gains `core/services/timetable_optimizer_v2.py: {"timetable_exact_optimise"}`. The bench's entry becomes `{"timetable_exact_seating", "timetable_exact_optimise"}`, for its stage recorder. Both still import lazily, which the test already checks. |
| New: the stage is reachable only from Optimise Current | An AST check: in `timetable_optimizer_v2.py` the stage is imported and called only inside `_optimise_current_timetable` (never in Generate's `_optimise_scenario_timetable_v2`), under the switch. |
| New: the stage never loads the manual-move rules | `timetable_exact_optimise` imports neither `timetable_move_suggestions` nor `timetable_scenario_quality` nor the workspace previews. The manual-move semantics (clashes allowed) never become engine rules. |
| New: the stage writes nothing and reads nothing | Run on the bench's incident board, it issues 0 queries (`CaptureQueriesContext`), and its source holds no ORM write. |
| New: every HiGHS solve runs on one thread | The repo-wide guard of §5 |
| New: the relation split changes nothing | The old `evaluation_is_better` and `DayOffPolicy.step` stay in a test as oracles, compared with the new `vetoes and ranking` on randomised evaluation pairs |
| `test_tw_move_best.py::test_only_the_move_preview_endpoint_asks_...` | Unchanged: the repair still never asks `with_best` |
| `test_tw_move_suggestions.py` (writes nothing; never suggests what the Move dialog calls critical) | Unchanged: Suggest moves stays display only |
| `test_timetable_exact_moves.py` / `test_timetable_exact_seating.py` | Unchanged, plus tests of `max_checked`: by default the result is identical; with a cap it stops after that many proven moves and says `complete: False` |
| Docstrings | The "Display only" paragraphs of `timetable_exact_seating.py` and `timetable_exact_moves.py`, and the `EXACT_FAMILY` comment, say the one exception. `timetable_move_suggestions.py` keeps "Display only". |

## 7. How it is judged

**Two arms.**
- **A** is today's optimiser: the PR-B build with the switch off. Its boards are
  digest-identical to master's, as PR-B proves.
- **B** is the same build with `--set TIMETABLE_EXACT_OPTIMISE=true`.

**Runs.** `python manage.py bench_timetable --database <copy.sqlite3> --scenarios
663 665 666 669 --action optimise_current --flags production --repeats 12
--vary-seed --seed 1 --json <arm>.json`.
- Seeds 1–12 are paired across the arms.
- Production flags apply (§8 checks they still match the server).
- Every run is rolled back, and runs go one at a time on an idle machine.
- 662 and 664 are left out because Optimise Current errors on their English
  patterns.

**Score.** Each run's after-board is scored by `measure_board`'s exact counts:
`(exact_high_risk, exact_required)`, compared lexicographically. Flexible and
total are reported. The greedy counts, rule counts, gap, teacher days and idle,
unroomed meetings and time are reported beside them as median [min–max] over the
seeds.

**Pass bar, fixed now, before any measurement.** Every item must hold:

1. **Proven gain.**
   - Over all 48 (scenario, seed) pairs, B's exact key beats A's in significantly
     more pairs than it loses: a one-sided exact sign test over the non-tied
     pairs, p ≤ 0.05.
   - No scenario has more B-worse pairs than B-better pairs.
   - If every pair ties, the bar fails: no gain.
2. **The stage keeps every rule, in every B run** (from its report, checked
   mechanically):
   - it never raises greedy positions 0–3, V, overloads or teaching-time
     violations;
   - it adds no day-off breach and no fifth day;
   - it never moves a locked, external or online section;
   - it never triggers a rollback.
3. **No rule regression at the end of the run.** For each of these counts, the
   number of B runs ending above their own stored board is ≤ A's:
   - hard clashes;
   - required sections missing;
   - overloads;
   - teaching-time violations;
   - English V;
   - five-day teachers.

   B's safety-gate rollbacks are ≤ A's on every scenario.
4. **The panel's numbers are not worse.** Two one-sided sign tests at p ≤ 0.05
   must not find B worse:
   - the greedy required block (positions 0, 2, 3);
   - unroomed meetings.
5. **Time and repeatability.**
   - In every B run, the stage's own seconds are within its ceiling, and B's wall
     time minus A's for the same seed is ≤ the ceiling + 10 s.
   - In at least 11 of 12 seeds per scenario, the stage ends on convergence or its
     work cap, not the ceiling.
   - One B seed run twice ends on the same board digest.
6. **Measurability.** All 96 runs have proven exact counts before and after. An
   unknown fails the bar; it is never dropped.

**What the bar decides.**
- The comparison is computed by PR-A's `--compare` tool from the two JSON files.
  The bar is in its code, so it cannot drift.
- A miss keeps the switch off and goes to the owner with the table. There is no
  tuning loop to chase the bar: at most one re-run after fixing a real defect,
  reported as such.
- Meeting the bar makes the switch **eligible**. Switching it on in production is
  still the owner's decision, made with the table, including the costs reported
  under item 4 (student gap, teacher idle), which the tiered order allows the
  required block to buy.

**Cost.** About 12–14 hours of machine time for both arms (Optimise Current takes
4–7 min a run on 663/665/666, about 12–15 min on 669 with the 600 s chain limit).
Arm A runs once in PR-A and is reused, so PR-C runs only arm B.

## 8. PR plan

Each PR is cut from `origin/master`, merged with a merge commit after green CI and
one Sonnet reviewer. Auto-merge is armed only on the owner's word.

| PR | Contents | Behaviour change |
|---|---|---|
| **PR-A: measure first** (bench only) | In `timetable_benchmark.py`: `exact_flexible` and unroomed-meeting fields; per-stage exact counts in `stage_trace` behind `--stage-exact`, which proves each stage's output board and so measures how often today's stages keep a board the exact count calls worse; `bench_timetable --compare A.json B.json` with this DoR's pass bar in code. A read-only check that `render.yaml`'s `TIMETABLE_*` values (the bench's "production flags") match the OVH runtime env. Arm A measured (scratch/tools folder: student ids never enter the repo), and this DoR updated with the baseline table. | None (measurement only) |
| **PR-B: the stage** (switch off) | (1) The vetoes split out of `evaluation_is_better` and `DayOffPolicy.step`, byte-identical (oracle test). (2) The local search's structural gates moved into one shared helper, byte-identical. (3) `best_single_moves(..., max_checked=None)`. (4) New `core/services/timetable_exact_optimise.py`, Step 5b, the boundary rule of §4.4, `result["exact_stage"]`, the search-stop record, the flags. (5) The guards of §6 and the bench's stage list. Work caps calibrated on the bench boards. Tests on small boards with a brute-force oracle (the stage's descent equals enumeration), every veto, every unknown reason, repeatability, flag-off parity; mutation-tested by the author; the full suite in 10 shards locally, then CI. | None with the switch off (proven by digests) |
| **PR-C: measured** (docs only) | Arm B; the `--compare` verdict and table folded into this DoR. | None |
| **Release** (owner's yes for each step) | Deploy PR-B with the switch off: no behaviour change, and the read-only smoke runs the stage alone in a rolled-back transaction on prod boards 71, 61 and 70. Only after PR-C, and only on the owner's go: set `TIMETABLE_EXACT_OPTIMISE=true` in the OVH runtime env and restart. Rollback: unset the switch and restart. | Only with the owner's go |

## 9. Open decisions for the owner

| # | Decision | Recommended |
|---|---|---|
| **O0** | Approve this DoR and start PR-A | Yes |
| **O1** | When the exact and greedy counts disagree. (A) **Both no worse**: take a move only when the exact required block improves AND the panel's greedy block is no worse (§4.3). (B) **Exact leads**: take it on the exact count alone; then the runner's rollback gate must read the exact counts, and the panel's first number may rise after Optimise. | **A** for step 3. Every move B would refuse is counted (`refused.greedy_hard_worse`), so B can be decided later with evidence. |
| **O2** | Which goals the stage chases | At-risk and required only. Flexible seats keep the owner's bounded trade (gap + 120 × soft), which the exact model cannot price yet: that would need a least-idle goal in the product model. |
| **O3** | May a proven seat gain buy a teacher's spare day (R2) or idle (R3/R4)? | **No** in step 3. Today's vetoes apply as they are, and R2's "strictly better score" stays the greedy one. |
| **O4** | Budget: up to 2 more minutes per Optimise Current click (120 s ceiling, 20 moves) | Yes, with the caps calibrated in PR-B |
| **O5** | Bench set: local 663/665/666/669 only, or also a copy of live 71 (the largest gap: 59 vs 22)? No prod → local scenario copy exists today. | Local four for the bar. A one-scenario read-only export is its own small task, if wanted. |
| **O6** | Add the stage to Generate too | Not in step 3; decide after PR-C |
| **O7** | Show the stage's line ("exact seats: 3 moves, required 22 → 6") in the Optimise summary | Not in step 3. A follow-up UI PR (both languages, `?v` bumps) if wanted. |
| **O8** | Also stop the greedy stages keeping boards the exact count proves worse (a check at the stage boundaries) | Decide after PR-A measures how often it happens |
| **O9** | Switch it on in production | Only after PR-C meets the bar, on the owner's go |

## 10. Risks, and what is not verified at design time

- **Later passes may erode the stage's gain.** The instructor repairs, English
  close, compaction and secondary recovery are judged by the greedy counts.
  PR-A's per-stage trace measures this. If erosion is large, O8 or moving the
  stage later are follow-up decisions.
- **The "both no worse" rule may refuse many real gains.** The stage counts them
  (O1 evidence).
- **The budgets are provisional.** They are calibrated in PR-B. The server is
  slower than this machine (step 2 on 71: 5 s here, 12 s there), so a ceiling
  stop there makes a run not repeatable, as with every other stage on the server.
- **The bench boards may have little headroom.** 663's required block is already
  0 by the exact count. 669's misses are real capacity (698 = 698). A "no gain"
  result is possible and would be reported as such.
- **The exact and greedy rules could drift.** Any change to the greedy seating's
  rules must change the exact model too.
  `test_never_worse_than_the_panels_greedy_seating...` (exact ≤ greedy on random
  boards) is the existing net. PR-B names this in both modules' docstrings.
- **Load on the web process.** The stage runs in the planner job's thread, as
  every Optimise stage does. Memory is bounded by the 150,000-week guard.
- **Phantom rate.** How often today's gated moves are greedy artefacts is unknown.
  The 7 of 17 above came from random moves; PR-A measures it on real runs.

## 11. Out of scope

- Generate (O6).
- Swap and pair moves.
- Chasing flexible seats (O2).
- A saved seating, and "fewest changes" re-seating after a move (an owner design
  decision, not offered).
- A least-idle seating goal.
- Fix-and-optimise neighbourhoods with seating inside (research).
- Any UI (O7).
- The exam optimiser.
- The split page.
- The MRI page (owner).
- The ITC 2019 tracks.
