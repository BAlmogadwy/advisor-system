# Exact seat counts inside Optimise Current (step 3): definition of ready

> **Status: APPROVED by the owner on 2026-12-08** ("Yes, as recommended"), after
> one Sonnet review. Every decision in §9 is settled at its recommended answer.
> PR-A (measurement only) measured today's optimiser: the baseline is §7.1. How
> to read O5, and O8, were resolved on 2026-12-09 (§9). PR-B builds the stage
> with its switch off; §4 describes it as built, and §4.9 lists what PR-B
> changed in the approved design, and why. PR-B is live with the switch off
> (release O1210). PR-C measured both arms on 2026-12-10: the bar is met
> (§7.2), so the switch is eligible. It stays off until the owner's yes (O9).
> Nothing is deployed or switched on without a separate yes.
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
- the panel's own (greedy) at-risk and required counts get no worse.

It repeats until no move helps or its budget runs out. A gain may cost student
gap, flexible seats or teacher idle within today's rules, as the tiered goal order
allows (§4.3). Every stage before it runs exactly as today. With the switch off,
which is the default, the optimiser is byte-identical to today.

## 2. Words used here

| Word | Meaning |
|---|---|
| **board** | One whole timetable of a scenario as the seating sees it: all its programme-term boards together, because students are seated scenario-wide. This is the exact modules' meaning. Here it never means one `DeliveryBoard`. |
| **greedy counts** | What the panel shows first. `assign_students_to_sections` builds one seating in priority order plus one repair pass, and `evaluate_assignability_lexicographic` scores it as the 9-tuple. |
| **exact counts** | `exact_seat_counts` / `best_single_moves`: the fewest unseated students and requests the board allows under the same seating rules. The goals are proven in order: `high_risk`, `t1`, `t2_over`, `total`. |
| **exact key** | `(high_risk, t1, t2_over)` of the exact counts, compared lexicographically: at-risk first, then T1, then T2 over tolerance, as `docs/TIMETABLE-CONSTRAINTS.md` §3 item 3 orders them. The stage (§4.3) and the bar (§7) both use it. "Required" (`t1 + t2_over`) is only reported. |
| **required block** | At-risk students (score position 0), T1 unseated (2) and T2 over tolerance (3). Position 1 (seated clashes) depends on the seating but is 0 except where a section overlaps itself, a data defect. |
| **flexible** | T3 plus T2 within tolerance: the greedy's position 5, and the exact `total` minus `required`. |
| **unknown** | The exact counts could not be proven: `too_large`, `out_of_time` or `not_proven`. Any other failure (the panel's `assessment_failed`) is an error, not an unknown (§4.6). |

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
- These were random moves, not the engine's gated moves. PR-A measured today's
  stages per call, not per move (§7.1): no greedy-judged stage call ended on a
  worse key. The moves inside a call were not proven one by one.

**An exact score is affordable** (prototype, this PC):
- 3–69 ms per candidate with HiGHS and an exact price screen.
- 21–106 ms per candidate with mathopt and GLOP.
- For comparison, the greedy evaluation costs 2.9 / 12.2 / 12.3 / 226 ms on
  663 / 665 / 666 / 669.

On the server (the M1208 release smoke), the product search of step 2
(`best_single_moves`, behind Suggest moves) timed as follows:
- prod board 71: 8.6 s for every single-meeting move (193 meetings, 5,191 moves,
  complete);
- board 70: 7.8 s;
- board 61: 3.6 s.

The proof of board 71 alone took 0.8 s (B1208).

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
- **It carries the state forward as the polish does.**
  - When it took moves, the optimiser overlays `current_eval`,
    `result["final_score"]`, `quality_score`, `unresolved_students` and
    `hotspot_result_fields` with the stage's board, once, at its end (nothing
    reads them in between).
  - The runner's student gate reads `score_before_instructor_passes`, which is
    copied from `final_score`. The S1 teacher re-pick scores the board that
    `search_persisted` points at. Both must therefore see the stage's board (§4.4).
- **It keeps two snapshots.**
  - The search, chain and polish change `SectionState`s in place, and persist
    writes the whole `sections_by_id`.
  - So, with the switch on only, the optimiser snapshots each section's object,
    time pattern, meetings and room twice: before Step 3 (the baseline board) and
    before Step 5b (the searched board). The stage keeps one more, of the board it
    was given, for its own restores.
  - The restores use them (§4.4, §4.6). A test pins the fields: a restore gives
    back the same board digest (the same objects, in order, every field a stage
    could change).
- **It runs only under the tiered objective** (production's layout). Under the
  legacy layout it is skipped with reason `legacy_layout`.
- **It runs wherever Optimise Current runs** once the switch is on:
  - in each attempt of the runner, including a second try;
  - in the `instructor_gap_report` command, which calls
    `optimise_current_timetable` directly.
- **The exact score enters nowhere else.**
  - Not in the candidate scoring of the local, chain or CP-SAT stages.
  - Not in the repairs, compaction, recovery or Generate.
  - Not in the runner's gates or the second try's choice.
  - Not in the panel, the previews or Suggest moves.

### 4.2 One iteration of the stage

1. **Build the candidates.**
   - They come from `generate_all_repattern_moves(sections_by_id, pattern_catalog,
     locked_section_ids=locked)`: the local search's own re-pattern moves, from
     the same pattern catalogue.
   - The same exclusions apply. Locked sections are out: any locked placement
     freezes the whole section's time (`build_locked_section_ids_for_scenario`).
     External shared sections are out, and so are online sections.
   - Each move becomes `Move(key=i, section_id=..., meetings=<the section's whole
     pattern after the move>, locked=False)`, where `i` is its index in the
     generated list. A pattern the course's meeting policy refuses
     (`PatternNotInCatalog`) is skipped, as the local search skips it.
   - A re-pattern may move several meetings at once, and that is still one `Move`:
     `best_single_moves` compares whole weekly patterns (`_candidate`), although
     `Move`'s docstring says "one meeting". PR-B corrects the docstring and adds a
     brute-force test of a two-meeting re-pattern.
   - Swap moves (two sections) are out, because the exact search handles one
     section per move.
2. **Prove the board and rank its moves in one call:** `best_single_moves(sections,
   profiles, tiers, moves, admissible=accept, keep=1, time_limit=<60 s, or the
   run's time left less a 2 s reserve if less>, max_weeks=EXACT_OPTIMISE_MAX_WEEKS,
   max_checked=<the iteration's work share, §4.5>, groups=("high_risk",
   "required"))`.
   - Its own base solve is the proof of the board in hand. It shares the
     iteration's time limit, because the function has one deadline.
   - After the first iteration, that proof must give the counts the move that
     made the board proved (per group, and the total). Both prove the same
     lexicographic optimum, whose counts are unique, so a difference is a defect
     (§4.6): the stage drops its moves rather than trust either proof.
   - `keep=1`: the stage takes only the top row of a group, and a group's top
     row does not depend on how many rows are kept. A smaller list also lets the
     search rule more moves out unproven.
   - `groups` (new in PR-B, default `None` = every group): the search weighs and
     lists only moves that could still enter the at-risk or required group, so
     no work goes to the flexible group, which the stage never reads.
3. **The acceptance rule runs inside `accept`.** `best_single_moves` asks
   `admissible` at most once per move, and only for a move that could still make a
   list.
   - `accept` builds the moved board and runs the local search's structural gates
     on it. It then runs one greedy evaluation and parts (a) and (b) of the
     acceptance rule (§4.3).
   - The structural gates are same-course overlap, section day-run (flag),
     teaching-time availability, the daily cap and instructor clash, all
     delta-scoped. They are the same functions the local search calls today. The
     block is moved into one shared helper that both stages call, so no rule is
     copied (the July review's "one rulebook" lesson).
   - Part (c) is the search's own ranking. A row is listed in the `high_risk` or
     `required` group only when its exact key is strictly better: a row's group is
     the first goal it changes, and only when that change is an improvement.
   - So every listed row can be taken, and no iteration has to run twice.
   - Each greedy evaluation counts against the work cap (§4.5).
   - `accept` decides by (a) and (b) alone. When it refuses, it names a cause for
     the report only: the first rule broken, in the order `structural`,
     `english_v`, `overload`, `availability`, `greedy_hard_worse`,
     `teacher_rules`, `baseline_veto`.
   - **No fallback.** The approved text allowed running the greedy part on the
     ranked rows only, and said both ways take the same move. They do not. The
     search keeps one row per section. Say section S has two moves, m1 (key 5,
     refused by the vetoes) and m2 (key 6, admitted), and section T has t1
     (key 7, admitted). With `accept` inside the search, S's row is m2, and the
     stage takes m2. Ranking first lists m1 for S and t1 for T, refuses m1 and
     takes t1, a worse key, although m2 was admissible. So PR-B builds `accept`
     inside the search, as designed, and the brute-force oracle test checks it.
4. **Take the top row.** That is the first row of the `high_risk` group's
   `unlocked` list or, when that list is empty, of the `required` group's.
   - Apply it in memory and carry the state forward (§4.1).
   - The `flexible` group is never read (decision O2).
   - Every candidate is unlocked, so the `best` and `unlocked` lists hold the same
     rows.
5. **Stop** when any of these happens:
   - both lists are empty and the search was `complete` (`converged`);
   - both lists are empty and some moved boards could not be proven
     (`incomplete`: a better move may exist, but none was proven);
   - the accepted-move limit is reached (`move_limit`);
   - a work cap is spent, or the run has less work left than an iteration needs
     (`work_limit`, §4.5);
   - a wall-clock ceiling ends the run or an iteration (`wall_ceiling`);
   - the base board turns unknown (`unknown_base`, §4.6);
   - an error happens (`error`, §4.6);
   - the board it ends on fails the boundary backstop (`dropped_at_boundary`,
     §4.4).

   Under the legacy layout the stage does not run at all (`skipped`).

### 4.3 The acceptance rule

A move from board *b* (the board in hand) to board *m* is taken only when all
three hold:

**(a) Today's vetoes, unchanged, per move and against the baseline.**
- Under the day-off policy (on in production), `DayOffPolicy.step`'s vetoes
  against *b*:
  - the hard positions (0–3) each no worse;
  - no rise in overloads or teaching-time violations;
  - the English access V veto (`refuse`);
  - complete teacher evidence: a board the day-off measure cannot read is refused;
  - no new day-off breach and no fifth day. The breach measure counts from the run
    start, so a day given up earlier must keep its student gain over the run-start
    score (`_student_gain`);
  - a working day given up only for a strictly better greedy score (R2);
  - no spare day paid in idle.
- Otherwise, `evaluation_is_better`'s vetoes against *b*: the V veto and, with
  instructor priority, the hard positions, overloads, availability, complete
  teacher evidence, and day and idle regressions.
- **Against the baseline too.** The vetoes of the stage boundary
  (`stage_is_better`: V not refused, then the veto part of `DayOffPolicy.core` or
  `evaluation_is_better`) must hold between *m* and the run's baseline board.
  - Each of these vetoes compares counts one by one, so they hold at the end if
    they held at every move.
  - Checking them per move makes §4.4's boundary check a backstop that should
    never fire.
- **The split.** The relations `evaluation_is_better`, `DayOffPolicy.step`,
  `DayOffPolicy.core` and `stage_is_better` are each split into "vetoes" and
  "ranking" with no change of behaviour.
  - Each keeps one body with a `rank` keyword. With `rank` it is the relation as
    today; without it (`evaluation_vetoes`, `step_vetoes`, `core_vetoes`,
    `stage_vetoes`) it returns after the last veto. One body per relation, so a
    veto cannot drift between the two.
  - The relations' recorded outputs (`test_english_access_relations.py`) are
    unchanged, and an oracle test (§6) checks each relation equals its vetoes and
    then its ranking.
  - The stage uses only the vetoes. Their ranking parts compare greedy keys, and
    (c) takes their place.

**(b) The panel's greedy required block is no worse.** Greedy positions 0–3 of
*m* must each be ≤ *b*'s. With instructor priority or the day-off policy this is
already part of (a). It is stated here because with priority off it is not.

**(c) The exact key is strictly better.** *m*'s exact key `(high_risk, t1,
t2_over)` must be lexicographically below *b*'s.
- A flexible-only gain is not a reason to take a move (decision O2).
- A move that improves the exact key may cost flexible seats, as the tiered order
  allows.

What follows from (a)–(c):
- **The runner's student gate can never fire because of the stage.**
  `optimiser_student_outcome_regression` blocks a run when a greedy position 0–3
  rises above the baseline. Every stage move keeps positions 0–3 ≤ the board in
  hand's, so any rise the gate sees was there without the stage.
- **The runner's other gates are not proven unreachable.**
  - They gate safety, instructor days and idle, teacher coverage, English access
    and teaching time.
  - They judge the stage's moves as they judge the local search's: through the
    same per-move vetoes.
  - The bar (§7, item 3) counts rollbacks and needs B ≤ A.
- **English access.** V never rises. Lowering V stays the English close pass's
  job (`docs/ENGLISH-ACCESS-DOR.md` D1–D4 unchanged).
- **The tiered goal order holds.**
  - The stage's key is item 3's order: at-risk, then T1, then T2 over tolerance.
  - Items 1, 2 and 2a outrank it through the vetoes
    (`docs/TIMETABLE-CONSTRAINTS.md` §3: items 1, 2 and 2a outrank 3, which
    outranks 4 and 5).
- **What may get worse.**
  - Greedy positions 4 and up may be worse on the saved board than on the
    baseline: student cost (gap ⟷ soft enrolment), the soft count, reserve,
    same-course spread, and teacher idle within the day-off allowances.
  - Today such a board is saved only when the greedy key improves
    (`stage_is_better`). With the stage on, a proven required gain is enough. That
    is item 3 outranking items 4 and 5.
  - The bench prints the price per seat, and decision O10 asks the owner about a
    cap.

### 4.4 Which board is saved

Today the search's board is saved when `stage_is_better(searched, baseline)`
holds; otherwise nothing is saved.

**Where the stage starts.** It starts from the board today's rule would save:
- the searched board, when that test holds;
- otherwise the baseline board, restored from the snapshot taken before Step 3
  (§4.1), as if the search had found nothing.

**When its result is saved.**
- If the stage took no move, the searched board is restored and today's decision
  stands, unchanged.
- If it took moves, its output is saved. `search_persisted` is set to true, even
  when `stage_is_better(searched, baseline)` was false, so persist, the S1 re-pick
  and the later passes see the stage's board.
- **The backstop.** A per-move relation does not compose across a stage (the
  comment on `stage_is_better` says so). So the output must also pass the
  stage-boundary vetoes against the baseline: the hard positions, overloads and
  teaching time, complete teacher evidence, V, day-off breaches and the fifth day.
- Every move already passed them (§4.3a), so a failure here means a defect. The
  stage then restores its input board from its snapshot, logs an error and reports
  `dropped_at_boundary`. The bar requires that this never happens (§7, item 2).

**The week-closure guard.** `run_stage_under_week_closure` keeps or drops the
whole persisted board.
- If the board with the stage's moves breaches the guard, its save is undone (the
  guard's savepoint), and the optimiser:
  - restores the board and the state it had before the stage: the searched board
    and its evaluation, as with the switch off (when the stage started from the
    baseline, this is the search's board that today's rule does not save);
  - puts back every report field the undone save wrote: the persist record, the
    rooming traces and telemetry, and the meeting sync;
  - then makes today's decision on them, unchanged. The searched board is saved
    under the guard when it beats the baseline, and a breach there is today's
    drop: back to the baseline, recorded as a dropped search, and a second try
    may follow, as today. Otherwise nothing is saved, as today.
- The stage's own breach is recorded under its own name (`exact_seats`), never as
  a dropped search, so it cannot start a second try: a second try needs a dropped
  `search` (`_search_dropped_after_run_start`).
- The stage reports the breach in `result["exact_stage"]["week_closure"]` (the
  breach, and which board was kept: `search` or `baseline`), and the bench counts
  it in `stages_dropped`.

**Rooms.** The stage moves times only and assigns no room. The save clears the
room of every placement whose time changed, and today's rooming pass after it
(`assign_rooms_to_board(respect_locked=True)`) assigns one, as for the search's
moves. Unroomed meetings are in the bar (§7, item 4).

The rooming, meeting sync and every later pass run exactly as today. With the
switch off, or when the stage takes no move, the decision is today's, unchanged.

### 4.5 Time and work budgets

The seating is scenario-wide, so there is no budget per programme-term board.

| Scope | Wall-clock ceiling | Deterministic work cap | Basis |
|---|---|---|---|
| **One iteration** (one `best_single_moves` call: the proof of the board in hand, then its moves) | 60 s, or the run's time left less a 2 s reserve if less | its work share: at most `ITERATION_MAX_WORK` (30) units, `max_checked` the same | The server ranked every single-meeting move of 71 (5,191 moves) in 8.6 s, of 70 in 7.8 s and of 61 in 3.6 s; the proof of 71 alone took 0.8 s. On 669 the stage spends 0.7 s per greedy evaluation and 2–3 s of proofs per iteration, so a full share takes about 25 s there (calibration below). |
| **One run** (the whole stage, per attempt) | 120 s | at most 20 accepted moves, and proven moves plus greedy evaluations ≤ `TIMETABLE_EXACT_OPTIMISE_MAX_WORK` (60, calibrated below) | Adds at most 2 minutes to an attempt that takes 4–7 minutes today (local, production flags). |

- **The caps were calibrated in PR-B on the bench boards (2026-12-09).** The
  target: on this machine, the stage ends on convergence or a work cap, never a
  ceiling, with at least 2× margin.
  - The provisional caps (300 units an iteration, 3,000 a run, a 20 s iteration
    ceiling) met it on 663, 665 and 666. There the stage converged in 0.6–3.6 s
    and at most 10 units (seeds 1 and 2, switch on, production flags).
  - On 669 they did not. Seed 1 converged in 10.0 s, but seed 2 stopped on the
    20 s iteration ceiling after one move.
  - Where the time went on 669, from a replay of the stage's captured inputs
    timed by part: one greedy evaluation takes 0.7 s, 19.7 of seed 2's 21.9 s.
    Each iteration's proof of the board in hand, bounds and clashes take 2–3 s.
    The move proofs and the structural checks take under 0.3 s in all. So 300
    units would take about 210 s there: on 669 the ceilings, not the work, ended
    the stage.
  - The share also charged a unit for each move the structural gates refused,
    which makes no greedy evaluation and takes about 0.25 ms. Seed 1's replay
    refused 274 moves that way in its two iterations (its bench run, 270), so a
    smaller share would have been spent on them. A structural refusal now costs
    no work.
  - So the caps are sized by 669: `ITERATION_MAX_WORK` 30 (a full share takes
    about 25 s there) and `TIMETABLE_EXACT_OPTIMISE_MAX_WORK` 60 (two full
    shares, about 50 s). The iteration ceiling is now 60 s, a backstop behind the
    share. The run ceiling (120 s) and the 20 moves stay (O4).
  - The replays use the stage's inputs captured from a fresh bench run of each
    seed. 669's search, chain and recovery stop on wall time (§7.1), so those
    boards differ a little from the first batch's.
  - On those inputs (quiet replay), seed 1 converged in 10.7 s and 14 units (its
    bench run: 10.0 s and 12), with the same move. Seed 2 converged in 33.8 s
    and 46 units with two moves: at-risk 4 → 0 and T1 4 → 0, where the
    provisional caps stopped after one move at at-risk 1. Its longest iteration
    took 20.9 s of its 60 s. A share of 40 and a cap of 80 took the same moves in
    40.8 s.
  - The margin on 669 is about 25 s of 60 s for a full share and about 50 s of
    120 s for a full run. The worst case the caps allow spends every unit in a
    separate cheap iteration (20 moves of 3 units). That adds 21 uncounted proofs:
    about 42 s + 63 s = 105 s, within the ceiling but without the 2× margin. The
    bench runs used at most 3 iterations.
  - Measured once, not pinned by a test: on the brute-force test's 24 random
    boards, the caps took the same 15 moves as 300 and 3,000. Five runs stopped
    on work instead of converging: their last iteration's share ran out while
    proving that no move was left.
  - The bench re-run on the final code (669, seeds 1 and 2, switch on, two runs
    at once): seed 1 converged in 11.1 s and 12 units with one move (at-risk
    1 → 0). Seed 2 stopped on its work cap in 46.6 s, 58 of its 60 units, after
    two moves (at-risk 4 → 0, T1 4 → 0); its board was not the replay's, which
    converged in 46 units. Neither stopped on a ceiling; 46.6 s is 2.6× inside
    the run's 120 s. On 669 the work cap can end the stage, as designed, and item
    5 counts `work_limit` as a pass (§7).
- **On the server the ceiling may bind.**
  - The server is slower than this machine. Twenty iterations of up to about 9 s
    each on a board like 71 would pass 120 s.
  - There the run ceiling may end the stage on the largest boards. Those runs
    report `repeatable: False`, as any stage ended by a ceiling does.
  - The release smoke measures the stage on 71, 61 and 70. Decision O4 then weighs
    a larger ceiling against fewer moves.
- **A second try runs a whole new attempt with its own stage.**
  - So the worst case per click is two stage budgets.
  - A second try is rare. It runs only when the week-closure guard drops the
    search after the run-start teacher re-pick changed who teaches what
    (`_search_dropped_after_run_start`).
- **Stopping on work keeps a seeded run repeatable**, as `timetable_work_budget`
  promises for every other search (#266).
  - The stage records its stop with `record_search_stop("exact_seats", ...)`.
  - When a ceiling ends it, the run reports `repeatable: False`, like every other
    stage.
- **What the work cap needs.** `best_single_moves` gains an optional
  `max_checked` (default `None` = today), and `groups` (§4.2). Those are its only
  API changes. Suggest moves passes neither and keeps its 30 s budget and
  behaviour.
- **How work is counted.** One unit per greedy evaluation (the stage's first
  board, each judged move, each move taken) and one per proven move (`checked`).
  A move the structural gates refuse makes no greedy evaluation, so it costs
  nothing. The proof of the board in hand is not counted: there is one per
  iteration, and the move cap bounds them.
  - An iteration starts only with at least 3 units left (`ITERATION_MIN_WORK`: a
    judged move, its proof, and the evaluation of the move taken); otherwise the
    stage stops with `work_limit`.
  - Its share is the smaller of 30 and the run's units left less 1, the one
    unit kept for the evaluation of the move taken. The share is also the
    search's `max_checked`.
  - `accept` judges a move only while its greedy evaluations, plus the moves it
    admitted (each will cost a proof), plus 2 fit the share. After that it
    refuses every move unjudged and the iteration stops with `work_limit`, never
    `converged`: a refusal by `admissible` does not clear `complete`, and a move
    refused this way was never judged.
  - So a run's work never passes its cap. A test runs every cap from 0 to past
    a full run's work.
- **The weeks guard.**
  - The stage passes `max_weeks=EXACT_OPTIMISE_MAX_WEEKS` (150,000), its own
    constant. Without it the function's default, 400,000, would apply.
  - The stage may not import the panel's quality module (§6). So a test pins the
    constant equal to `BEST_SEATS_MAX_WEEKS`, as `test_tw_move_suggestions.py`
    pins `SUGGESTIONS_MAX_WEEKS`.
- **One HiGHS thread.** The stage adds no solver call site of its own. It solves
  only through `timetable_exact_moves`' existing GLOP (`threads=1`) and HiGHS
  (`int_options["threads"] = 1`) paths.
- **A "none" of HiGHS is asked twice** (#524). Its presolve (OR-Tools 9.15) can call
  a set of weeks infeasible that holds an answer. In `_integer_step` that would
  raise the proven count by one, so the last search asks again with presolve off
  before the target goes up. Measured on the local timetables with seats taken
  away: 3 wrong in 8,272 questions with presolve, none without. Marking every
  variable as an integer does not help. The second question is asked only after a
  "none" of the last search and takes about twice as long as the first. On none of
  143,000 random boards did it come to that.

### 4.6 When the exact count is unknown, and errors

**The rule.** Unknown is never "better". It never blocks the rest of Optimise
Current, and it never fails, blocks or rolls back a run. Every move the stage has
already taken was proven better when it was taken, so it is kept.

| When | `too_large` (weeks > 150,000) | `out_of_time` | `not_proven` (solver trouble) |
|---|---|---|---|
| **The first base board** | Stage skipped (`unknown_base`). The run continues exactly as with the switch off. | Same | Same, and a warning is logged |
| **A moved board inside an iteration** | That move is not listed, and its new time is refused again at once (`ext_too_large`). The search goes on; the iteration is not complete. | That move is not listed and the iteration stops, as its time has passed. Rows proven before it may still be taken. | That move is not listed. The search goes on (step 2 already behaves this way); the iteration is not complete. |
| **A later base board** (after k accepted moves) | Stage stops and keeps its k moves (`unknown_base`) | Same | Same, and a warning is logged |

**Any other error.** This covers the panel's `assessment_failed` and any error in
the stage's own code, such as applying a move. Such an error escapes
`best_single_moves`, which catches only `ExactSeatingUnavailable`.
- The stage restores its input board from its snapshot and drops all its moves,
  because the moves of a defect are not trusted.
- It calls `logger.exception` and reports `stop: error`.
- The run goes on exactly as with the switch off.
- The bar counts `error` as a failure (§7).

**Cancellation.**
- The stage calls `checkpoint()` between iterations, outside its error handling.
  A cancel therefore waits at most one iteration: about 25 s on 669 (a full
  share), never past its 60 s ceiling. Today's local search, chain search,
  CP-SAT polish and secondary recovery never check for a cancel, so a cancel
  already waits for whichever stage is running. On 669 that is the chain search,
  which runs to the 600 s limit per chain call that production sets (the bench's
  production flags; the settings default, 0, sets no limit).
- Its `except` block calls `checkpoint()` first, as the runner does at its own
  catch, so a cancel that arrives with an error still wins.
- This matters because the planner's cancel signal (`_PlannerCancelled`) is a
  plain `Exception`, so a catch that skipped it would swallow a cancel.

The run reports the reason in `result["exact_stage"]["reason"]`. In the bench, an
after-board whose exact counts cannot be measured fails the bar; it is never a
dropped row (§7).

### 4.7 What the run reports

The run result gains `result["exact_stage"]`. It is absent when the switch is
off, so the result keys are byte-identical.
- `ran`, `reason`.
- `start`: `search` (the searched board) or `baseline` (§4.4). The search's
  report fields (`local_search_applied`, `chain_search_applied`,
  `cpsat_polish_applied`) keep today's meaning: those stages changed the board in
  memory. With `start: baseline`, the saved board carries none of their moves.
- `before` and `after`: the proven `high_risk`, `t1`, `t2_over`, `required`,
  `flexible` and `total` of the stage's input and output boards.
- `moves`: one entry per move taken, with the section, from and to pattern ids,
  and the proven counts after it.
- `iterations`, `checked`, `greedy_evaluations`, `seconds`; `work`, with
  `work_limit` and `move_limit` (the caps it ran under).
- `stop`: one of `converged`, `incomplete`, `move_limit`, `work_limit`,
  `wall_ceiling`, `unknown_base`, `error`, `dropped_at_boundary` or `skipped`.
- `dropped_moves`: present when an error or the backstop dropped the moves taken.
- `week_closure`: absent, or the breach and which board was kept.
- `refused`: counts by cause (`structural`, `greedy_hard_worse`, `english_v`,
  `teacher_rules`, `overload`, `availability`, `baseline_veto`).
  `greedy_hard_worse` is the evidence for decision O1.

PR-A's `--compare` also reads these, so the report must hold them
(`STAGE_REPORT_KEYS` in `core/services/timetable_bench_compare.py`):
- `ceiling_seconds`: the stage's own wall ceiling. Item 5 of §7 checks `seconds`
  against it.
- `greedy_before` and `greedy_after`: the greedy score tuple of the stage's input
  and output boards. Positions 0–3 must not rise (item 2).
- `rules_before` and `rules_after`: `english_v`, `overloads`, `availability`,
  `day_off_breaches` and `five_day_teachers` on those boards. None may rise
  (item 2).
- Each `moves` entry's `section`: item 2 checks it against the bench's own record
  of the frozen sections.

A stage that did not run (`ran` false) may leave the greedy and rule pairs None,
and must have taken no move.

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
| `TIMETABLE_EXACT_OPTIMISE_MAX_WORK` | `60` (calibrated in PR-B, §4.5) | The run's work cap |

The iteration ceiling (60 s) and its 2 s reserve, the iteration's work (30, at
least 3), `keep` (1), the groups read and the weeks guard
(`EXACT_OPTIMISE_MAX_WEEKS`, 150,000) are module constants, as the panel's are.

There is no migration and no new package: mathopt's GLOP and HiGHS come with the
pinned OR-Tools 9.15, and `highspy` stays tools-only.

### 4.9 What PR-B changed in the approved design, and why

| Approved text | As built | Why |
|---|---|---|
| `keep=5` | `keep=1` | The stage takes only a group's top row, which does not depend on `keep`; a shorter list lets the search rule more moves out unproven. |
| The search ranks every group | `groups=("high_risk", "required")`, a new `best_single_moves` argument (default: every group) | No work on the flexible group, which the stage never reads (O2). |
| A fallback that ranks first and judges after, "both ways take the same move" | Not built | The claim is false: ranking first can miss the best admissible move (§4.2, step 3). |
| Provisional work caps, N_iter 300 and N_run 3,000, and a 20 s iteration ceiling | N_iter 30 and N_run 60, and a 60 s iteration ceiling (§4.5's calibration). The work counted as §4.5 says, a structural refusal free; an iteration started only with 3 units left | On 669 a greedy evaluation takes 0.7 s, so the provisional caps let the ceilings end the stage there. A run's work never passes its cap, and no proof is spent on an iteration that cannot afford a move. |
| The state overlaid after each move | Once, at the stage's end | Nothing reads it in between. |
| The structural gates "moved into one shared helper" | The local search calls the existing `move_breaks_structural_rule`, which already held the same five gates in the same order | One rulebook without a new helper. Both of the helper's teacher checks return False with no teacher map, as the local search's own guards did, so the refactor changes nothing. |
| Three relations split into vetoes and ranking | Four (`stage_is_better` too), each one body with a `rank` keyword | The stage needs the boundary's vetoes per move (§4.3a); one body keeps a veto from drifting between the two forms. |
| Week closure: "persist is tried once more with the stage's input board" | Today's decision runs on the board and state the optimiser had before the stage (§4.4) | The same boards are saved, through today's code path, and the undone save's report fields are put back. |
| Stops and report | `skipped` added; `start`, `work`, `work_limit`, `move_limit` and `dropped_moves` added | Every outcome is named, and PR-C reads where the stage started and what it spent. |
| Rooms not discussed | The stage assigns none; the save clears and today's rooming assigns (§4.4) | As for the search's moves. |
| §5: flag-off digests on 2 seeds × 4 scenarios | 2 seeds × 3 scenarios (663, 665, 666), and a test pinning the incident board's run recorded from master. Measured: in the first batch, which ran beside other work, 5 of 6 equal §7.1's master runs at every stage. The sixth, 663 seed 2, first differed at the second try's recovery, whose room solves keep a wall-clock backstop; run alone, it equals its master run at every stage. | 669's search, chain and recovery stop on wall time (§7.1), so its boards depend on machine load. |

## 5. What must not change

| Rule | How this design keeps it | What holds it |
|---|---|---|
| **A lock freezes time only**; the room may change; external sections are fully frozen | Candidates come only from `generate_all_repattern_moves(..., locked_section_ids=locked)`, so locked, external and online sections never move. Rooms are re-assigned after persist by today's rooming pass (`respect_locked=True`), unchanged. | Tests: a section in the frozen set, or online, never moves even when its move is the best proven one, and moves once freed. The optimiser passes the frozen set it builds for the local search (locked and external shared sections, `build_locked_section_ids_for_scenario`). |
| **A manual move is never refused for any clash** | The stage is engine-only. The move, switch-pattern and create endpoints, the Move dialog, the previews and Suggest moves are not touched. | The guard (§6): only Optimise Current (the runner, and the `instructor_gap_report` command that calls it) and the bench can load the stage. The manual-move tests are unchanged. |
| **The English access rule** | V is vetoed on every move and against the baseline (§4.3a). English sections move only between their policy patterns (the same generator). The English close pass after the search is unchanged. English tolerance is 0 in the exact rules too (`_Rules.tolerance_of`). | Test: on a hand-made board whose only good move puts a co-course inside the English bundle (the exact key improves, V rises from 0), the stage refuses it as `english_v` with the rule on, and takes it with the rule off. |
| **The tiered goal order** | The stage's key and the bar's are the same exact key: at-risk, then T1, then T2 over. A flexible-only gain is never taken. The 9-tuple layout and its readers are unchanged. The legacy layout skips the stage. | Tests: the brute force on 24 random boards (every move taken is the best of its group by enumeration, at-risk before required, and strictly better by the key, so a flexible-only gain is never taken); a hand-made board where an at-risk gain is taken before three T1 seats; the legacy layout skips the stage. |
| **HiGHS always `threads=1`** (one HiGHS thread scheduler per process) | The stage adds no solver call site. | New repo-wide guard: every file under `core/` and `scheduler/` that names `SolverType.HIGHS` is on a reviewed list (today `timetable_exact_seating.py`, `timetable_exact_moves.py` and, for the pages' seating of a large timetable, `timetable_regular_first.py`), and each call site sets `int_options["threads"] = 1`. A runtime spy, like `test_every_solve_runs_on_one_thread`, covers the stage. |
| **Online saved exam timetables are untouched** | No exam module changes. Every measurement runs on local database copies (`bench_timetable` refuses the real `db.sqlite3` and anything that is not SQLite). Live checks stay read-only, in rolled-back transactions. | The PR file lists, checked at review |
| **Nothing on the MRI page** | Step 3 changes no template, JS or CSS at all. MRI: out of scope (owner). | The PR file lists |
| **Today's optimiser with the switch off** | Every new branch sits behind the switch, the snapshots included, and the stage module is not even imported. The relation split (§4.3a) and the structural gates' one helper are pure refactors. | Flag-off board digests identical to §7.1's master runs (§4.9); a test that runs Optimise on the incident board, with the real search and without, and finds the run recorded from master; the policy's existing tests; an oracle test (§6) |
| **The runner's rollback and safety gates; the second try's choice** | Not changed. §4.3 shows the stage cannot trip the student gate; the other gates judge its moves through today's per-move vetoes. The stage runs inside each attempt, and its own week-closure breach never starts a second try (§4.4). | Existing runner tests, plus a test that a stage-only run is never rolled back by the student gate; the bar counts every rollback (§7, item 3) |
| **A cancel, and a failure inside the stage** | A cancel propagates. An error in the stage restores its input board, and the run goes on (§4.6). | New tests: a cancel raised at the stage's checkpoint propagates; an injected error leaves the input board's digest and the run's other results. |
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
`TIMETABLE_EXACT_OPTIMISE`. The optimiser imports the stage lazily, and only when
the switch is on.
- No other engine path loads any family member. That covers Generate, the
  repairs, recovery, compaction, the split page's previews, Suggest moves, the
  scheduler, the planner, exports and exams.
- Display features still never write engine inputs.

| Test | Change |
|---|---|
| `test_tw_best_seats.py::test_no_engine_module_loads_the_exact_family` | `EXACT_FAMILY` gains `timetable_exact_optimise` (the new stage module). `EXACT_READERS` gains `core/services/timetable_optimizer_v2.py: {"timetable_exact_optimise"}`. The bench's entry becomes `{"timetable_exact_seating", "timetable_exact_optimise"}`, for its stage recorder. Both still import lazily, which the test already checks. |
| New: the stage is reachable only from Optimise Current | An AST check: in `timetable_optimizer_v2.py` the stage is imported and called only inside `_optimise_current_timetable` (never in Generate's `_optimise_scenario_timetable_v2`), under the switch. |
| New: the stage never loads the manual-move rules | `timetable_exact_optimise` imports neither `timetable_move_suggestions` nor `timetable_scenario_quality` nor the workspace previews. The manual-move semantics (clashes allowed) never become engine rules. |
| New: the stage's weeks guard equals the panel's | `EXACT_OPTIMISE_MAX_WEEKS == BEST_SEATS_MAX_WEEKS == 150_000`, asserted in the test, and a spy shows the stage passes it as `max_weeks`. |
| New: the stage writes nothing and reads nothing | Run on a small board, it issues 0 queries (`django_assert_num_queries(0)`), and its module imports no model. |
| New: with the switch off, Optimise never loads the stage and its run is today's | `test_timetable_exact_optimise_run.py`: with the stage module removed from `sys.modules`, Optimise Current on the bench's incident board never imports it, and its run (outcome, saved board, score, save, stages) is the one recorded from master `3b06326`, with the real search and with the search stood in for. The same file checks the wiring with the switch on: the stage's board is saved; a stage that keeps nothing leaves the run as with the switch off; the stage starts from the board today's rule would save; a week-closure breach of the stage's board is undone as §4.4 says, and when the searched board then breaches too, the run is the switch-off run whose search board breaches; the report fields an undone save wrote are put back; an external section (frozen by the optimiser's own set) never moves. |
| New: every HiGHS solve runs on one thread | The repo-wide guard of §5 |
| New: the relation split changes nothing | The relations' recorded outputs on their randomised corpus (`test_english_access_relations.py`) are unchanged. `test_optimisation_policy_vetoes.py` checks, on that corpus, its reversed pairs and each candidate against itself, that every relation equals its vetoes and then its ranking (an English verdict, else the order key), that an English refusal fails the vetoes, and that both halves are exercised. A move R2 or the spare day refuses never ranks better either, so a second test pins those two vetoes in their vetoes-only form, which the stage asks. |
| New: a snapshot restore is exact | Restoring the pre-search snapshot gives back the baseline board's digest; restoring the stage's input snapshot gives back its digest |
| New: the structural gates bind the stage | On hand-made boards whose one cure is three days in a row, or a time the section's teacher may not teach, the stage refuses the move as `structural` with the rule on and takes it with the rule off. Outside a run's teaching-time scope the greedy evaluation counts no availability breach, so the gate alone sees it there. |
| `test_tw_move_best.py::test_only_the_move_preview_endpoint_asks_...` | Unchanged: the repair still never asks `with_best` |
| `test_tw_move_suggestions.py` (writes nothing; never suggests what the Move dialog calls critical) | Unchanged: Suggest moves stays display only |
| `test_timetable_exact_moves.py` / `test_timetable_exact_seating.py` | Unchanged, plus new tests. For `max_checked`, every cap from 0 to past a full run: it proves and asks about at most that many moves, says `complete: False` when it cut the search, and with room enough the result is identical; every row shown is proven in full. For `groups`: the lists named equal the brute force's, the others are empty, the filter saves work on these boards, and an unknown name is refused. For whole re-patterns given as one `Move` (two meetings at once on most boards): brute force on 24 boards. |
| Docstrings | The "Display only" paragraphs of `timetable_exact_seating.py` and `timetable_exact_moves.py`, and the `EXACT_FAMILY` comment, say the one exception. `Move`'s docstring says a move may change several meetings of one section. `timetable_move_suggestions.py` keeps "Display only". |

## 7. How it is judged

**Two arms, on one build, in one session.**
- **A** is today's optimiser: the PR-B build with the switch off. Its boards are
  digest-identical to master's, as PR-B proves.
- **B** is the same build with `--set TIMETABLE_EXACT_OPTIMISE=true`.
- Both arms run in PR-C, on the same idle machine and in one session, alternating
  seed by seed: A then B for seed 1, then for seed 2, and so on. `--compare` pairs
  the runs by (scenario, seed).
- PR-A's run of today's optimiser on master is the baseline for headroom, phantom
  rates and calibration. It is not one of the compared arms.

**Runs.** For each arm, scenario `<s>` and seed `<k>` = 1 to 12: `python manage.py
bench_timetable --database <copy.sqlite3> --scenarios <s> --action
optimise_current --flags production <the five --set below> --seed <k> --repeats 1
--json <arm>-<s>-<k>.json`.
- Production flags apply. `--flags production` alone reads `render.yaml`, which
  does NOT reproduce the server. PR-A's `--check-flags`, run read-only against
  OVH's running release (M1208, 2026-12-08), found 5 settings that OVH's runtime
  env sets and `render.yaml` never had:
  - three engine settings: `TIMETABLE_GAP_REGULAR_STUDENTS_ONLY=true`,
    `TIMETABLE_INSTRUCTOR_COMPACTION_TIME_BUDGET_SECONDS=600.0` (the bench's
    default is 20) and `TIMETABLE_INSTRUCTOR_DAY_TRADE_ENABLED=true`;
  - two feedback-form flags the engine never reads:
    `TIMETABLE_FEEDBACK_ENABLED=true` and `TIMETABLE_FEEDBACK_ACCEPTING=true`.

  Every run adds all five as `--set`; with them the bench reads all 72 of the
  server's `TIMETABLE_*` settings. Before PR-C, `bench_timetable --check-flags
  <a fresh read-only dump> --set ...` is run again, and any difference is settled
  first.
- PR-C's arms run without `--stage-exact`, whose proofs add wall time. PR-A's
  baseline runs with it, for the per-stage verdicts (decision O8).
- Every run is rolled back, and runs go one at a time on an idle machine.
- 662 and 664 are left out because Optimise Current errors on their English
  patterns.

**Score.** Each run's after-board is scored by `measure_board`'s exact counts: the
exact key `(exact_high_risk, exact_t1, exact_t2_over)`, compared
lexicographically (PR-A adds the two T fields).
- `exact_required`, flexible and total are reported.
- Reported beside them, as median [min–max] over the seeds: the greedy counts,
  rule counts, gap, teacher days and idle, unroomed meetings and time.

**Pass bar, fixed now, before any measurement.** Every item must hold:

1. **Proven gain.**
   - Over all 48 (scenario, seed) pairs, B's exact key beats A's in significantly
     more pairs than it loses: a one-sided exact sign test over the non-tied
     pairs, p ≤ 0.05.
   - B is net-better (more B-better than B-worse pairs) on at least 2 of the 4
     scenarios, so no single board carries the bar.
   - No scenario has more B-worse pairs than B-better pairs.
   - If every pair ties, the bar fails: no gain.
2. **The stage keeps every rule, in every B run** (from its report, checked
   mechanically):
   - it never raises greedy positions 0–3, V, overloads or teaching-time
     violations;
   - it adds no day-off breach and no fifth day;
   - it never moves a locked, external or online section, by its own report or by
     the bench's before-and-after record of those sections (one that moved in B's
     run but not in A's run of the same seed fails);
   - it never ends on `error` or `dropped_at_boundary`;
   - no B run is rolled back by the student gate where A's run with the same
     seed was not.
3. **No rule regression at the end of the run.** For each of these counts, the
   number of B runs ending above their own stored board is ≤ A's:
   - hard clashes;
   - required sections missing;
   - overloads;
   - teaching-time violations;
   - English V;
   - five-day teachers.

   On every scenario, B's safety-gate rollbacks, week-closure drops and second
   tries are each ≤ A's.
4. **The panel's numbers are not worse.** Two one-sided sign tests at p ≤ 0.05
   must not find B worse:
   - the greedy required block (positions 0, 2, 3);
   - unroomed meetings.
5. **Time and repeatability.**
   - In every B run, the stage's own seconds are within its ceiling.
   - In at least 11 of 12 seeds per scenario, the stage ends without a
     wall-clock ceiling (on `converged`, `incomplete`, `move_limit` or
     `work_limit`).
   - One B seed run twice ends on the same board digest.
   - B's wall time minus A's for the same seed is reported (median and max) but
     not judged. CP-SAT and the chain search keep wall-clock limits, so it carries
     noise.
6. **Every run counts.**
   - All 96 runs end without an error outcome and have proven exact counts before
     and after.
   - `--compare` reads every row. It never uses `summarise`'s filter, which drops
     error rows.
   - An error or an unknown fails the bar; it is never dropped.
   - The run set is exactly the bar's: 663, 665, 666 and 669, seeds 1–12,
     Optimise Current. It is pinned in code (`BAR_SCENARIOS`, `BAR_SEEDS`,
     `BAR_ACTION`), so a run left out or added fails. A runs each seed once, and
     a file named twice is refused.
   - The two runs of a pair start from one board: equal score and exact key.
   - Both arms come from one clean build, with production flags and the same
     tuning, `--stage-exact` and Python. Their settings differ only in the
     switch.

**What the bar decides.**
- The comparison is computed by PR-A's `--compare` tool from the JSON files. The
  bar is in its code, so it cannot drift. It exits non-zero when the bar is not
  met, after writing its JSON.
- **When the set cannot pass.** PR-A may find fewer than 2 scenarios whose
  after-boards miss any at-risk or required seat by the exact count (663's
  required block is already 0).
  - Then item 1 cannot be met on this set. PR-A says so before PR-B starts.
  - Decision O5 (a copy of live 71) comes first.
  - PR-A found 3 such scenarios by this wording, but 1 by O5's wording read
    literally (§7.1). The first reading holds (§9, O5).
- **A miss** keeps the switch off and goes to the owner with the table. There is
  no tuning loop to chase the bar: at most one re-run after fixing a real defect,
  reported as such.
- **Meeting the bar** makes the switch **eligible**. Switching it on in production
  is still the owner's decision, made with the table.
  - The table includes the price per seat: the median student gap and teacher idle
    minutes per exact required seat gained (decision O10).
  - The table shows at-risk gains and required gains (T1 + T2 over) in separate
    columns. Its verdict line says whether any required seats were gained, before
    O9 is asked (O5's reading, §9).

**Cost.** PR-A's baseline took 4 h 27 min of machine time (§7.1). A run takes
1–3.5 min on 663/665/666, and about 14.3 min on 669, whose chain stops at its
600 s limit. PR-C's two arms need about 9–11 hours:
- A about 4.4 h, a little less than the baseline, which also ran the proofs of
  `--stage-exact`;
- B the same, plus up to 2 minutes for each of its 60 stage attempts (48 runs and
  663's 12 second tries, O4), plus item 5's repeat run.
- Measured (§7.2): 9 h 4 min in one session, with A 4.43 h and B 4.58 h of run
  time.

### 7.1 Baseline: today's optimiser, measured (PR-A, 2026-12-08)

**What ran.**
- Engine: master `50ee12a`, the live release M1208. Bench: PR-A at `6010da7`.
- 663, 665, 666 and 669, seeds 1–12, Optimise Current: 48 runs, one at a time,
  each rolled back. `--flags production` with the five `--set` of §7, plus
  `--stage-exact`. The database was a local copy made on 2026-12-08.
- The outputs stay outside the repo (`myUniproject-tools/exact-bench/`), so no
  student id enters it. `bench_timetable --compare --arm-a` read them.
- All 48 runs ended `kept`, with exact counts proven before and after, and the
  bar's run set was complete. No locked, external or online section moved. Each
  run was rolled back, so a scenario's 12 runs started from the same stored board
  (equal score and exact key, as item 6 checks). The 48 runs took 4 h 27 min.

**The after-boards**, median [min–max] over the 12 seeds:

| | 663 | 665 | 666 | 669 |
|---|---|---|---|---|
| Exact at-risk | 0 | 0 [0–1] | 1 [0–1] | 1 [0–5] |
| Exact T1 | 0 | 0 | 0 | 0 [0–5] |
| Exact T2 over | 0 | 0 | 0 | 2 [2–13] |
| Exact required | 0 | 0 | 0 | 3.5 [2–14] |
| Exact flexible | 1 [0–2] | 5.5 [3–30] | 5 [3–9] | 5.5 [4–16] |
| Exact total | 1 [0–2] | 5.5 [3–30] | 5 [3–9] | 9.5 [6–27] |
| Greedy unresolved students | 1 [0–2] | 13 [3–38] | 11.5 [5–18] | 33 [19–40] |
| Greedy at-risk (position 0) | 0 | 0 [0–1] | 1 [0–1] | 3 [0–6] |
| Greedy T1 (position 2) | 0 | 0 | 0 | 0 [0–5] |
| Greedy T2 over (position 3) | 0 | 1 [0–6] | 5 [0–5] | 14.5 [10–27] |
| Hard clashes | 0 [0–1] | 0 | 0 | 19 [16–20] |
| Required sections missing | 0 | 0 | 0 | 1 |
| English V | 0 | 0 | 0 | 0 [0–6] |
| Overloads, teaching-time violations, five-day teachers | 0 | 0 | 0 | 0 |
| Student gap minutes | 1,277.5 [1,070–1,655] | 64,670 [61,210–84,935] | 56,645 [52,140–79,295] | 168,475 [150,805–184,435] |
| Teacher working days | 19 | – | – | – |
| Teacher idle minutes | 480 [390–495] | – | – | – |
| Unroomed meetings | 2 [2–4] | 3 [3–4] | 4 [3–10] | 54 [44–59] |
| Wall seconds, with the proofs | 204 [192–212] | 119 [66–154] | 141 [125–163] | 859 [855–871] |

"–": the board has no teachers assigned.

**Headroom: item 1 is possible on this set, and one question for the owner (O5).**
- 3 of the 4 scenarios end with an exact key miss (at-risk, T1 or T2 over): 665 in
  3 of 12 seeds, 666 in 8 and 669 in all 12. 663 ends at (0, 0, 0) on every seed.
  Item 1 needs at least 2 such scenarios. A miss makes a gain possible, not
  certain: it may be capacity that no timetable can seat.
- 665's and 666's misses are at-risk students only. Their `exact_required`
  (T1 + T2 over) is 0 on every seed, so only 669 misses required seats (2–14).
- **How to read O5, resolved on 2026-12-09: the first reading** (§9). Any exact
  key miss counts (at-risk, T1 or T2 over), so PR-B starts on the local four. Resolved 2026-12-09 by the lead session under the owner's standing instruction to make technical choices; the owner was told and may override. The question as it was put:
  O5 says the 71 export comes first "if PR-A finds fewer than 2 of them with any
  exact required miss".
  - Read as §7 words it ("any at-risk or required seat", the exact key that item
    1 judges): 3 scenarios, so PR-B can start on the local four.
  - Read literally, as `exact_required` (§2): 1 scenario (669), so the 71 export
    comes first.
  - Recommended: the first reading. Item 1 judges the key, and at-risk comes
    first in it. Its cost: the bar could then be met by seating one at-risk
    student on 665 and 666, with required-seat gains shown on 669 alone. If the
    owner wants required-seat gains shown on 2 boards, take the second reading.
- The misses are not all capacity. On each of the three, some seeds reach a lower
  key (at-risk, T1, T2 over) than others, so a better board exists for 22 of their
  36 runs:
  - 665: (0, 0, 0) on 9 seeds, (1, 0, 0) on 3;
  - 666: (0, 0, 0) on 4 seeds, (1, 0, 0) on 8;
  - 669: its best seed ends at (0, 0, 2) and the other 11 above it, the worst at
    (5, 4, 2).
- The room is still small. On 665 and 666 a pair can only be won by one at-risk
  student. Item 1's sign test needs at least 5 B-better pairs when none is lost
  (p = 1/32), and every lost pair raises that number. On 669, PR-C's A runs may
  not end on these same keys, because its stages stop on wall time (below).
- 669 keeps one required section missing in every run. The required-section
  guarantee reinstates 31 of the 32 courses short a section, but CS112
  Programming I stays one section short (of 6). Part of 669's required block may
  be that capacity (§10).

**Per-stage verdicts: the evidence for O8.** `--stage-exact` proved the board
before and after each of the 900 stage calls it judges.
- 94 calls made the exact key better, 805 left it the same and 1 made it worse.
  - The 94 are 12 `reinstate_required` calls (all on 669), 36 search, 10 chain and
    36 `persist`. A `persist` call stores the in-memory board, so its gain repeats
    the search's and chain's: 58 of the 94 are separate gains.
  - The worse one is a repair, not a greedy search: on 669 seed 12,
    `clash_repair` took the key from (0, 0, 11) to (0, 0, 13).
- That is also the only run whose stored-board passes ended on a worse key than
  the in-memory stages (search, chain and polish) left: 1 of 48, counting each
  run's kept attempt. In the other 47, those passes left at most 1 more student
  unseated by the exact total (in 4 runs), and the median run seated 1 more.
- The greedy-judged stages (search, chain, CP-SAT polish) never ended a call on a
  worse key: 0 of 180.
- Their phantoms (the greedy score changed, the key did not) number 63: 663's
  search 24 and chain 24, 665's chain 5, 666's chain 8 and 669's chain 2. Most are
  not greedy artefacts.
  - 663's key is (0, 0, 0) from the start, so every change there counts as one.
    Its search seated 13–15 more students below the key in all 24 calls, and its
    chain 1–2 more in 16 of 24.
  - Across every same-key search and chain call, only 5 left more students
    unseated: 1 or 2 flexible seats each (665's chain 1, 666's 3, 669's 1).
- So on these boards a check at the greedy stages' boundaries (O8) would have
  stopped none of their calls if it judged by the exact key, and 5 chain calls
  (1 or 2 flexible seats each) if it judged by the exact total. **O8, resolved on
  2026-12-09: no stage-boundary check in step 3**, revisited only if PR-C shows
  erosion (§9). Resolved 2026-12-09 by the lead session under the owner's standing instruction to make technical choices; the owner was told and may override.

**The CP-SAT polish never ran.** All 60 of its calls stopped before solving: the
model grew past the production cap of 40,000 variables and constraints
(`TIMETABLE_CPSAT_MAX_MODEL_ELEMENTS`). Under production settings the polish
changes nothing on these boards.

**Stops and time, for PR-B's calibration.**
- 663, 665 and 666: no stage stops on a wall ceiling. The search stops on its work
  limit or completes, the chain completes, and the recovery stops on its work
  limit or completes.
- 669: the search (180 s), chain (600 s) and recovery (45 s) all stop on their
  wall ceilings in every run. Because those stops are by wall time, its results
  can vary with machine speed and load, and its pairs carry that noise.
- Item 3's counts for A, which B may not exceed on any scenario:
  - safety-gate rollbacks: none;
  - week-closure drops (`stages_dropped`, here `secondary_recovery`): 2 of 12
    runs on 663, none elsewhere;
  - second tries (`kept: second`): every 663 run, none elsewhere.
- O4 assumed a second try is rare. On 663 every run takes one, so B spends two
  stage budgets there (O4 gives a second try its own budget).
- Medians per run: 663 3.4 min (the search 179 s over its two tries), 665
  2.0 min, 666 2.3 min, 669 14.3 min (the chain 600 s, the search 181 s).
- The proofs of `--stage-exact` cost 0.6–8.6 s a run, outside every stage's
  timer.

### 7.2 PR-C: both arms, measured (2026-12-10)

**Verdict: the bar is met.** `bench_timetable --compare` passed all six items over
the 48 pairs and exited 0. The switch is therefore **eligible**. It stays off:
switching it on in production is the owner's decision (O9).
- **Required seats (T1 + T2 over): gained, 17 net.** B leaves fewer required
  requests unseated in 5 pairs, all on 669, and more in none. 16 of the 17 are the
  stage's own moves. The 17th comes from 669's wall-clock noise (seed 10, below).
- **At-risk seats: 27 net** (665: 3, 666: 5, 669: 19), in 18 pairs, and none
  lost. All 27 are the stage's own moves.
- **The price per required seat (O10):** student gap +335 minutes a seat (the
  median of the 5 pairs; pooled over the 17 seats, −250). Per pair it runs from
  −4,580 to +1,830 minutes a seat, and 4 of the 5 pairs carry 669's noise
  (below). No teacher is assigned on 669, so there is no idle price.

**What ran.**
- Engine: `adcc837`, master with PR-B, which is the live release O1210. All 97
  runs came from that one clean build. A ran with the switch off; B added
  `--set TIMETABLE_EXACT_OPTIMISE=true`. The comparison is this PR's `--compare`,
  at `67c4f98`.
- 663, 665, 666 and 669, seeds 1–12, Optimise Current: 96 runs, plus item 5's
  repeat, 97 in all.
  - The runs went one at a time, each rolled back, A then B for each scenario,
    seed by seed.
  - The repeat is B on 666 seed 2. It was chosen before any run: in PR-B's
    calibration its stage took one move, and 666 stops on no wall ceiling.
- The database was a copy of the local database made on 2026-12-10. All four
  scenarios start from the baseline's board (same score and exact key).
- Flags: `--flags production` with the five `--set` of §7.
  - `--check-flags` was run against a fresh read-only dump of O1210's runtime
    settings. It has 76 `TIMETABLE_*` keys: the 72 of §7 plus PR-B's four, with
    the switch off.
  - A matches all 76. B differs only in the switch.
  - No `--stage-exact`. Python 3.11.9 for every run.
- One session on 2026-12-10, 08:21Z to 17:25Z: 9 h 4 min. Run time was A 4.43 h
  and B 4.58 h.
- Every run ended `kept`. The CPU before each run was at 6% (median), at most 27%.
  - Before 3 runs, another project's Python was running (1, 1 and 2 processes, at
    2–6% CPU): `b-665-9`, `a-663-11` and the repeat.
  - None of the three shows an effect. 665 seed 9 and 663 seed 11 reach the stage
    on A's board, 663 seed 11 ends on A's digest, and the repeat ends on its
    pair's digest.
- As in §7.1, 669's required-section guarantee leaves CS112 Programming I one
  section short in every run of both arms.

**Item by item.**
1. **Proven gain.**
   - B is better by the exact key in 18 pairs and worse in 0 (one-sided sign
     test, p = 3.8 × 10⁻⁶).
   - By scenario (better / worse / tie): 665 3/0/9, 666 5/0/7, 669 10/0/2, so B
     is net-better on all three.
   - 663 ties all 12: its key is (0, 0, 0) in both arms.
2. **The stage keeps every rule**, in all 49 B runs (the repeat included).
3. **No rule regression.** No run of either arm ends with a rule count above its
   own stored board.
   - Rollbacks: none in either arm.
   - Week-closure drops: 2 and 2, both on 663.
   - Second tries: 12 and 12, on 663 only.
4. **The panel's numbers are not worse.**
   - Greedy required block: better in 17 pairs, worse in 1, tied in 30. The one
     worse pair is 669 seed 8 (below). The test for "B worse" gives p ≈ 1.0.
   - Unroomed meetings: better in 9, worse in 6 (by 1–4 meetings), tied in 33.
     The test for "B worse" gives p = 0.85.
5. **Time and repeatability.**
   - Every B run's stage stopped cleanly: 45 converged and 3 hit the work limit,
     all 3 on 669.
   - Its slowest run took 39.1 s of its 120 s ceiling.
   - The repeat ended on its pair's board digest.
   - B's wall time minus A's: median 4.2 s, max 39.7 s.
6. **Every run counts.**
   - 48 A runs and 49 B runs, each pair starting from one board.
   - One build, with settings that differ only in the switch.

**The gains table** (from `--compare`). Each cell is A's unseated minus B's,
summed over the pairs. In brackets: the pairs where B leaves fewer unseated / more
unseated.

| Scenario | Pairs | Key better / worse / tie | At-risk | Required (T1 + T2 over) | Flexible |
|---|---|---|---|---|---|
| 663 | 12 | 0 / 0 / 12 | 0 [0/0] | 0 [0/0] | 0 [0/0] |
| 665 | 12 | 3 / 0 / 9 | +3 [3/0] | 0 [0/0] | −1 [2/1] |
| 666 | 12 | 5 / 0 / 7 | +5 [5/0] | 0 [0/0] | +12 [4/0] |
| 669 | 12 | 10 / 0 / 2 | +19 [10/0] | +17 [5/0] | 0 [6/4] |
| All | 48 | 18 / 0 / 30 | +27 [18/0] | +17 [5/0] | +11 [12/5] |

**The after-boards**, A → B, as median [min–max] over the 12 seeds. One value
means the two arms are equal.

| | 663 | 665 | 666 | 669 |
|---|---|---|---|---|
| Exact at-risk | 0 | 0 [0–1] → 0 | 1 [0–1] → 0 [0–1] | 1 [0–5] → 0 [0–1] |
| Exact T1 | 0 | 0 | 0 | 0 [0–5] → 0 |
| Exact T2 over | 0 | 0 | 0 | 2 [2–13] |
| Exact required | 0 | 0 | 0 | 4 [2–14] → 2 [2–13] |
| Exact flexible | 1 [0–2] | 5.5 [3–30] → 5.5 [3–33] | 5 [3–9] → 4 [1–7] | 5 [4–14] → 6 [3–14] |
| Exact total | 1 [0–2] | 5.5 [3–30] → 5.5 [3–33] | 5 [3–9] → 4 [1–7] | 9.5 [6–27] → 8 [5–27] |
| Greedy unresolved students | 1 [0–2] | 13 [3–38] → 13 [3–36] | 11.5 [5–18] → 10.5 [3–13] | 30.5 [15–42] → 30 [20–39] |
| Greedy at-risk (position 0) | 0 | 0 [0–1] → 0 | 1 [0–1] → 0 [0–1] | 3 [0–6] → 2 [1–3] |
| Greedy T1 (position 2) | 0 | 0 | 0 | 1 [0–5] → 0 [0–4] |
| Greedy T2 over (position 3) | 0 | 1 [0–6] | 5 [0–5] | 15 [8–27] → 15 [7–27] |
| Hard clashes | 0 [0–1] | 0 | 0 | 19 [16–20] → 19 [18–20] |
| Required sections missing | 0 | 0 | 0 | 1 |
| English V | 0 | 0 | 0 | 0 [0–6] |
| Overloads, teaching-time violations, five-day teachers | 0 | 0 | 0 | 0 |
| Student gap minutes | 1,277.5 [1,070–1,655] | 64,670 [61,210–84,935] → 66,835 [61,210–82,940] | 56,645 [52,140–79,295] → 57,287.5 [52,265–74,845] | 170,872.5 [151,350–181,720] → 172,112.5 [151,015–190,180] |
| Teacher working days | 19 | – | – | – |
| Teacher idle minutes | 480 [390–495] | – | – | – |
| Unroomed meetings | 2 [2–4] | 3 [3–4] → 3 [3–5] | 4 [3–10] → 3.5 [3–8] | 52 [43–58] → 50 [45–57] |
| Wall seconds | 208 [189–234] → 205.6 [190–235] | 119.3 [58–163] → 122.6 [60–159] | 140.6 [120–154] → 146.2 [124–159] | 851.8 [848–863] → 868.7 [853–892] |

"–": the board has no teachers assigned.

**The stage in B.**
- It started from the searched board in all 48 runs, because the search beat the
  baseline every time.
- It took 21 moves in 18 runs:
  - 665: 3 moves, all of a DS3 elective section;
  - 666: 5 moves, a DS3 elective section in 3 and IS244 S1 in 2;
  - 669: 13 moves in 10 runs, at most 2 a run, on sections of DS331, AI236,
    IS124, DS1, CS289 and AI201.
- On 665 and 666, each move seated the board's one at-risk student. Both arms
  reach the stage on the same board there. Student gap B − A was mixed: median
  −1,425 minutes on 665's 3 runs and −535 on 666's 5 (sums +1,760 and +295).
- Stops: 45 converged, and 3 hit the work limit (on 669).
- On 663 every run keeps its second try, and the report and the times below are
  that try's. The first try's stage took no move either (0.6–0.8 s by the stage
  trace): B's first try saved the same board as A's in all 12 runs.

  | | 663 | 665 | 666 | 669 |
  |---|---|---|---|---|
  | Seconds | 0.7 [0.6–1.0] | 1.9 [1.6–3.8] | 2.1 [1.6–4.1] | 16 [2.9–39.1] |
  | Work (cap 60) | 1 | 1 [1–8] | 4 [1–17] | 19 [1–58] |
- Candidate moves the stage refused before their proof, by cause:
  - greedy block worse (O1's rule A): 109 (665: 5, 666: 32, 669: 72);
  - a structural gate: 623 (666: 10, 669: 613);
  - English V: 58 (669).
- Its board was never dropped: no week-closure breach, no boundary drop, no
  error.

**Erosion after the stage: the O8 trigger.**
- The stage reports the exact counts of the board it starts from and of the board
  it hands on. Persist, rooming, the teacher stages, compaction and recovery then
  run on the board it hands on.
- As in §7.1, a later pass erodes the stage's result when B's final board leaves
  more students unseated on a tier than that board did.

| | Pairs | Worse by the key | At-risk worse | Required worse | Flexible: worse / better |
|---|---|---|---|---|---|
| All B runs | 48 | 1 | 0 | 1 (+2 requests) | 4 (+4) / 29 (−191) |
| The 18 where the stage took moves | 18 | 0 | 0 | 0 | 2 (+1 each) / 11 (−118) |

- **No later pass undid an at-risk or required seat the stage took.** The O8
  revisit trigger is not met.
- The one required erosion in the 48 B runs is 669 seed 12, where the stage took
  no move.
  - A later pass took the key from (0, 0, 11) to (0, 0, 13) in both arms alike,
    with equal digests after every stage.
  - In §7.1 the same seed's `clash_repair` did exactly that.
- Flexible seats are not a stage goal (O2). After 2 of the 18 runs with moves
  (665 seed 3, 666 seed 5), later passes lost 1 flexible seat each. After 11,
  they seated more.
- **Did the stage start from A's board?** In 41 of the 48 pairs it did.
  - In those pairs, both arms reached the stage with equal stage-trace digests
    after every earlier stage of every try: the stored board after reinstate, and
    the greedy score after the search, the chain and the polish. That covers all
    of 663, 665 and 666, and 669 seeds 1, 2, 4, 5 and 12.
  - There, the stage's starting board is A's board at that point. All 29 of those
    pairs where the stage took no move end on A's board digest.
  - In the other 7 (669 seeds 3 and 6–11), the arms had already split at the
    search, which stops on its 180 s wall ceiling after different amounts of
    work. A's board at the stage's point was never measured there.
- Where B − A comes from, summed over the 48 pairs (+ means B leaves more
  unseated):

| Tier | B − A | The stage | + B's later passes | − A's later passes (41 shared pairs) | + split pairs: B's board at the stage minus A's final (7, all on 669) |
|---|---|---|---|---|---|
| At-risk | −27 | −27 | 0 | 0 | 0 |
| Required | −17 | −16 | +2 | +2 | −1 |
| Flexible | −11 | −84 | −187 | −164 | +96 |

  - Each row adds up as B − A = the stage + B's later passes − A's later
    passes + the split pairs. For flexible: −84 − 187 − (−164) + 96 = −11.
  - The at-risk and required seats are the stage's own and all survive to the
    end. Required's +2 and +2 are 669 seed 12 in both arms, and its −1 is 669
    seed 10.
  - On flexible seats, later passes seat many students in both arms. On the 41
    shared pairs, the stage seated 62, B's later passes 118 more, and A's later
    passes 164. So B ends 16 ahead there, and 11 ahead over all 48.

**669 seeds 7 and 8.**
- **Seed 8: B ties A on the key and ends 2 flexible seats behind** (0 at-risk,
  2 required, 9 in all, against A's 7). It is also item 4's one pair with a worse
  greedy block: A (0, 0, 8), B (1, 0, 13).
  - The arms split at the search. In its 180 s, A did 3,384,000 units of work and
    B 3,628,800, and their score digests differ from the search on.
  - B's stage received (0, 0, 2) with 7 flexible students unseated, (1, 0, 15) by
    the greedy count. It found no move and handed the board on unchanged.
  - B's later passes ended on exactly those exact counts.
  - So nothing eroded. Both the 2 flexible seats and the worse greedy block come
    from the split before the stage.
- **Seed 7: the stage's one move (IS124 F3) traded 1 flexible seat for 1 at-risk
  seat**, as the tiered order allows (at-risk ranks first).
  - B's later passes then seated 2 flexible students: B ends with 6 unseated, A
    with 4.
  - When the stage received it, B's board already had 7 flexible students
    unseated, against A's final 4. The arms had split at the search here too
    (different digests, and 3,052,800 against 3,182,400 units of work).

**A against the baseline** (PR-A's run of master `50ee12a`, §7.1).
- A ends on the baseline's exact key in all 36 runs of 663, 665 and 666.
- Its board digest is the same in all 24 runs of 665 and 666, and in 11 of 12 on
  663.
- 663 seed 2 is the exception.
  - Both tries matched stage by stage up to the second try's secondary recovery.
  - That recovery stopped on its work limit in both runs, but left a different
    board. The board has the same exact counts (0 at-risk, 0 required, 1
    flexible) and 25 more gap minutes (1,110 against 1,085).
  - So 663's secondary recovery does not always end on the same board from the
    same input, even when it stops on its work limit. A and B agree on all 12 of
    663's seeds, so the bar is not affected.
- On 669, A matches the baseline's digest on 1 of 12 seeds and its key on 10.
  669's wall-clock stops predict that.

**What it means.**
- The bar is met, so the switch is eligible. Switching it on in production is
  still the owner's decision (O9), asked as a plain yes or no.
- On these boards, the stage seats at-risk students in 18 of 48 runs (27 in all)
  and required requests on 669 in 5 of 12 runs (17 in all). It never leaves more
  of either unseated. 663 has nothing to gain.
- The cost here is time: a median of 4.2 s a run, at most 39.7 s.
  - Student gap is mixed.
  - Unroomed meetings are no worse by item 4's test: 1–4 more in 6 pairs, fewer
    in 9.
- O8 stays as decided: no later pass eroded a seat the stage gained.

## 8. PR plan

Each PR is cut from `origin/master`, merged with a merge commit after green CI and
one Sonnet reviewer. Auto-merge is armed only on the owner's word.

| PR | Contents | Behaviour change |
|---|---|---|
| **PR-A: measure first** (bench only) | In `timetable_benchmark.py`: `exact_t1`, `exact_t2_over`, `exact_flexible` and unroomed-meeting fields. Per-stage exact counts in `stage_trace` behind `--stage-exact`, which proves each stage's output board and so measures how often today's stages keep a board the exact count calls worse. For the in-memory stages (search, chain, polish) the probe proves the stage's output sections: the `sections_by_id` the stage changed in place, or the polisher's `improved_sections` overlaid on it. PR-A pins which, per stage, with a test. `bench_timetable --compare`, with this DoR's pass bar in code: it pairs runs by (scenario, seed) from any number of JSON files and reads every row. A read-only check that `render.yaml`'s `TIMETABLE_*` values (the bench's "production flags") match the OVH runtime env. Today's optimiser measured on master (scratch/tools folder: student ids never enter the repo), and this DoR updated with the baseline table. | None (measurement only) |
| **PR-B: the stage** (switch off) | (1) The vetoes split out of `evaluation_is_better`, `DayOffPolicy.step`, `DayOffPolicy.core` and `stage_is_better`, byte-identical (oracle test). (2) The local search's structural gates call the one shared helper, `move_breaks_structural_rule` (`timetable_constraints.py`, which the English access repair and the five-day repair already call), byte-identical. (3) `best_single_moves(..., max_checked=None, groups=None)`, and `Move`'s docstring. (4) New `core/services/timetable_exact_optimise.py` (the stage: its iterations, acceptance, backstop, error and cancel handling of §4.6, `result["exact_stage"]` and the search-stop record), and Step 5b in `_optimise_current_timetable` (its snapshots, state overlay, `search_persisted` and the week-closure handling of §4.4); the flags. (5) The guards of §6 and the bench's stage list. Work caps calibrated on the bench boards. Tests on small boards with a brute-force oracle (the stage's descent equals enumeration), covering every veto, every unknown reason, errors, cancel, repeatability and flag-off parity. Mutation-tested by the author; the full suite in 10 shards locally, then CI. | None with the switch off (proven by digests) |
| **PR-C: measured** (bench report + docs) | Both arms (§7), run on 2026-12-10, and the `--compare` verdict and tables folded into this DoR (§7.2). `--compare` gains a gains table (at-risk, required (T1 + T2 over) and flexible seats apart, per scenario), the verdict line on required seats, and a price line that labels boards with no teachers instead of printing 0 idle minutes a seat. Bench code only: tested and mutation-tested. | None |
| **Release** (owner's yes for each step) | Deploy PR-B with the switch off: no behaviour change. The read-only smoke runs the stage alone in a rolled-back transaction on prod boards 71, 61 and 70, and records its time there (§4.5). Only after PR-C, and only on the owner's go: set `TIMETABLE_EXACT_OPTIMISE=true` in the OVH runtime env and restart. Rollback: unset the switch and restart. | Only with the owner's go |

## 9. Decisions (settled by the owner, 2026-12-08; O5's reading and O8, 2026-12-09)

The owner was asked "Approve the step 3 plan as recommended and start PR-A?" and
answered "Yes, as recommended" (2026-12-08). Each decision below is settled at
the answer in its last column. Two were left open by PR-A's baseline, how to
read O5 and O8, and were resolved on 2026-12-09 as their rows say. Resolved 2026-12-09 by the lead session under the owner's standing instruction to make technical choices; the owner was told and may override.

| # | Decision | Decided (as recommended) |
|---|---|---|
| **O0** | Approve this DoR and start PR-A | Yes |
| **O1** | When the exact and greedy counts disagree. (A) **Both no worse**: take a move only when the exact key improves AND the panel's greedy block is no worse (§4.3). (B) **Exact leads**: take it on the exact count alone; then the runner's student gate must read the exact counts, and the panel's first number may rise after Optimise. | **A** for step 3. Every move B would refuse is counted (`refused.greedy_hard_worse`), so B can be decided later with evidence. |
| **O2** | Which goals the stage chases | At-risk and required only. Flexible seats keep the owner's bounded trade (gap + 120 × soft), which the exact model cannot price yet: that would need a least-idle goal in the product model. |
| **O3** | May a proven seat gain buy a teacher's spare day (R2) or idle (R3/R4)? | **No** in step 3. Today's vetoes apply as they are, and R2's "strictly better score" stays the greedy one. |
| **O4** | Budget: up to 2 more minutes per Optimise Current attempt (120 s ceiling, 20 moves). A second try, which is rare, gets its own budget. On the server the largest boards may reach the ceiling (§4.5). | Yes, with the caps calibrated in PR-B. Revisit with the release smoke's timing on 71. |
| **O5** | Bench set: local 663/665/666/669 only, or also a copy of live 71 (the largest gap: 59 vs 22)? No prod → local scenario copy exists today. | The local four for the bar. If PR-A finds fewer than 2 of them with any exact required miss, the bar cannot be met on them (§7). Then a one-scenario read-only export of 71 comes first, as its own small task. **How to read "any exact required miss" (2026-12-09):** any exact key miss counts (at-risk, T1 or T2 over), so PR-B starts on 663/665/666/669. PR-C's table shows at-risk gains and required gains (T1 + T2 over) in separate columns, and its verdict line says whether any required seats were gained, before O9. Resolved 2026-12-09 by the lead session under the owner's standing instruction to make technical choices; the owner was told and may override. |
| **O6** | Add the stage to Generate too | Not in step 3; decide after PR-C |
| **O7** | Show the stage's line ("exact seats: 3 moves, required 22 → 6") in the Optimise summary | Not in step 3. A follow-up UI PR (both languages, `?v` bumps) if wanted. |
| **O8** | Also stop the greedy stages keeping boards the exact count proves worse (a check at the stage boundaries) | Decide after PR-A measures how often it happens. **Decided 2026-12-09: no stage-boundary check in step 3.** By the exact key it would have stopped 0 of the 180 greedy-judged calls of §7.1; by the exact total, 5 chain calls of 1–2 flexible seats each. Revisit only if PR-C shows erosion. **PR-C (§7.2): no later pass undid an at-risk or required seat the stage took (0 of its 18 runs with moves), so the trigger is not met.** Resolved 2026-12-09 by the lead session under the owner's standing instruction to make technical choices; the owner was told and may override. |
| **O9** | Switch it on in production | Only after PR-C meets the bar, on the owner's go. **PR-C met the bar on 2026-12-10 (§7.2): the switch is eligible, and stays off until the owner's go.** |
| **O10** | Should the bar cap what a seat may cost (student gap, flexible seats, teacher idle)? | No cap in the bar. The tiered order ranks a required seat above gap and flexible seats (§3 items 3 > 4 > 5), and teacher days and idle are held per move by today's day-off rules (R2–R4). The table prints the price per seat, and the owner can still refuse O9 on it. §3's worst example (+10,005 idle minutes) had no proven gain, so the stage would never take it. |

## 10. Risks, and what is not verified at design time

- **Later passes may erode the stage's gain.** The instructor repairs, English
  close, compaction and secondary recovery are judged by the greedy counts.
  PR-A's per-stage trace measures this. If erosion is large, O8 or moving the
  stage later are follow-up decisions.
  - Measured (§7.1): the stored-board passes after the in-memory stages ended on
    a worse key in 1 of 48 runs (a clash repair on 669).
  - Measured in PR-C (§7.2): in the 18 B runs where the stage took moves, no
    later pass undid an at-risk or required seat it took, and 2 lost 1 flexible
    seat each. The only required erosion in the 48 B runs is 669 seed 12, where
    the stage took no move and A's run eroded the same.
  - O8 (no boundary check) is revisited only if PR-C shows erosion (§9). It
    shows none of the stage's gains eroded.
- **The "both no worse" rule may refuse many real gains.** The stage counts them
  (O1 evidence).
  - Measured in PR-C (§7.2): over the 48 B runs, the stage refused 109 candidate
    moves because the panel's greedy block would get worse (665: 5, 666: 32,
    669: 72), and still gained in 18 runs.
- **The budgets are calibrated on this machine, and the server is slower.**
  - PR-B sized the work caps by 669's greedy evaluation, 0.7 s here (§4.5).
  - On the server, step 2's search took 8.6 s on 71 (M1208). The greedy
    evaluation of 71 there is not measured. Where one takes more than 2 s, a full
    share passes the 60 s iteration ceiling, so the ceilings may end runs on the
    largest boards. Those runs are then not repeatable, as with every other stage
    stopped by a ceiling (§4.5). The release smoke measures it (O4).
- **The cost of `accept`.**
  - Each move that could make a list, and that the structural gates pass, costs
    one greedy evaluation before it is proven.
  - PR-B measured it in the stage, under production flags: 0.7 s on 669, three
    times the prototype's 226 ms (§3) and the same as the local search's own
    evaluations there. It is most of the stage's time on 669; the move proofs
    take under 0.3 s in all (§4.5).
  - PR-B keeps the judgement before the proof, because ranking first can miss the
    best admissible move (§4.2, step 3; §4.9). The caps are sized by its cost
    instead (§4.5).
- **The bench boards may have little headroom.**
  - 663's required block is already 0 by the exact count.
  - 669's misses are real capacity (698 = 698).
  - Item 1 needs gains on 2 scenarios (§7). A "no gain" result is possible and
    would be reported as such.
  - Measured (§7.1): 665, 666 and 669 end with key misses, and a better key
    exists on 22 of their 36 runs. On 665 and 666 the misses are one at-risk
    student; only 669 misses required seats. O5's reading was resolved on
    2026-12-09 (§9): the key counts, and PR-C reports required gains apart.
  - The 698 above is 669's stored board, before the required-section guarantee
    reinstates 31 of its 32 short courses. After it, every run starts the search
    at (7, 6, 11), 17 required, and ends at 2–14 required.
  - PR-C (§7.2): the stage gained on 665, 666 and 669, and required seats on 669
    only (5 of 12 runs, 17 seats).
- **The exact and greedy rules could drift.**
  - Any change to the greedy seating's rules must change the exact model too.
  - `test_never_worse_than_the_panels_greedy_seating...` (exact ≤ greedy on
    random boards) is the existing net.
  - PR-B names this in both modules' docstrings.
- **Load on the web process.**
  - The stage runs in the planner job's thread, as every Optimise stage does.
  - One proof's memory is bounded by the 150,000-week guard. `best_single_moves`
    also caches arrays per proven move (`ext_cache`), which the work cap bounds.
- **Phantom rate.** How often today's gated moves are greedy artefacts is unknown.
  The 7 of 17 above came from random moves; PR-A measures it on real runs.
  - Measured per stage call, not per move (§7.1): no greedy-judged call ended on
    a worse key (0 of 180), and 5 same-key calls left 1 or 2 more flexible
    students unseated.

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
