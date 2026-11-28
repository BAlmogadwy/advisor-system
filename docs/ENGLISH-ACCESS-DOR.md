# English access: ENG101/ENG102 are never blocked by a co-course's hours
Owner order (2026-11-29): "Fix the engine so ENG102 never clashes like this; ENG101 should be the same as ENG102."
Incident: production scenario 63, board Term 2 (Generate then Optimise Current, no manual edits): both ENG102 sections PM 13:00-16:00; STAT103 S2 MON/WED 14:45-16:00 inside the English window; 27 ENG102 students could not take ENG102.
This design was produced by a read-only six-area engine map and a three-designer + judge round; it is the judge's final design (H-EA v2), kept verbatim below as the contract the implementation follows. Decisions taken by the lead on top of it:
- `TIMETABLE_ENGLISH_BUNDLE_BALANCE` (split English sections across AM/PM vs keep them in one bundle) is decided by the bench (both arms, paired seeds, judged on V and E_time), not assumed.
- Anything the bench shows trading non-English required seats for English seats (P8) is reported to the owner before production.

## Final design

FINAL DESIGN: H-EA v2, "English access". A sound structural rule that every automatic writer enforces. It ranks below every hard rule and above every student-score position. ENG101 and ENG102 are identical by construction.

A. THE RULE

1. Identity
- The English set is every course key k where get_course_meeting_policy(k) is ENGLISH_INTENSIVE_POLICY (timetable_course_policy.py:120-146).
- The bundles come from policy.patterns: AM = SUN/MON/WED/THU [540,720) and PM = the same days [780,960).
- No code is named and no tier is read anywhere, so ENG101 ≡ ENG102 (R2).

2. Inputs (nothing is seated)
- The scenario-wide SectionStates of build_section_states_for_scenario: one per TermSection, the union of its board copies, every meeting including online ones (the seating counts online meetings).
- seats(σ) = σ.max_capacity, which is budget.max_per_section with the reserve included.
- Demand: student → set of course keys. The evaluator takes it from StudentProfile.recommended_courses; every other caller takes it from load_scenario_course_demands, the same rows.

3. Section classes
- occ(σ) ⊆ {AM, PM}: b is in occ(σ) when some meeting of σ on a day of b intersects b's window, half-open. 16:00-17:15 touches nothing.
- For each placed course C: N_C, A_C (occ = {PM}), P_C (occ = {AM}) and X_C (both) are the seats per class. Free(C) = the bundles at least one section of C leaves free.
- A course with no placed section imposes nothing.

4. Per English course E with placed sections
- cap_E(b) is E's seats in bundle b; O_E = {b : cap_E(b) > 0}; d_E is E's demand.
- For each student i of E: G_i = ∩ over i's other courses C of Free(C), and F_i = O_E ∩ G_i. n_A, n_P and n_B count the students with F_i = {AM}, {PM} and {AM,PM}.
- seat_E = min(n_A+n_P+n_B, n_P+n_B+cap_AM, n_A+n_B+cap_PM, cap_AM+cap_PM). This is the exact 2-bundle max flow; I checked it against a max-flow oracle with 0 mismatches.
- T(E) = min(d_E, cap_AM+cap_PM) − seat_E. This term replaces A's H and B. It counts students with F_i = ∅ once, and it never counts pure capacity: 50 PM seats for 80 free students gives T = 0, where A's H gave 30.

5. Per pair (E, C), C ≠ E
- s' = the students who need both and have F_i ≠ ∅, split into s_A, s_P and s_B.
- alpha = min(cap_AM, N+A, s_A+s_B)
- pi = min(cap_PM, N+P, s_P+s_B)
- flow = min(alpha+pi, N+A+P, s')
- need = min(s', cap_AM+cap_PM, N+A+P+X)
- S(E,C) = need − flow, which is always ≥ 0. The closed form is exact; I checked it on 20,000 cases.
- When C is also English, the unordered pair is counted once.

6. The measure and the rule
- V = Σ_E T(E) + Σ_pairs S. RULE: V = 0.
- Reported but never part of V:
  - B = #{(i, E) : F_i = ∅}
  - capacity_short(E) = max(0, d_E − cap_E)
  - E_time, the seating effect. It counts (student, English course) pairs left unresolved with reason all_clash or mixed_blockers. It also counts (student, C) pairs where the student is seated in English section e, C is unresolved with reason all_clash, and some section of C overlaps e.

7. Properties
- Sound: every positive term proves that at least one student who needs English loses English or a co-course on this board, beyond pure capacity.
- Capacity-excluding and monotone (placing sections or narrowing F never lowers V).
- Necessary, not sufficient: seat competition across 3 or more courses and the greedy seat order are left to the evaluator. That is why E_time exists.

8. Priority
- Below every hard rule: instructor clash, daily cap, teaching-time availability, same course, day-run, blocked slots, rooms, locks and external sections, English pattern validity, and the 5th working day or last day off.
- Above every student-score position.

9. Incident
- ENG102 is 2×50, both PM.
- STAT103 S1 is MON/WED 16:00-17:15 (class N, 50 seats); S2 is 14:45-16:00 (class A, 50 seats).
- If s' = 77: pi = 50 and S = 27, which is exactly the incident's 27. T = 0.
- Flipping one ENG102 section to AM, or moving S2 to MON/WED 09:00 or 10:30, gives V = 0.

B. SCORE (flag on; tuple length stays 9)

10. Tier pin
- classify_course_tier returns 'T2' for policy courses, before the prefix rules.
- ENGL103 stays T3.
- The scheduler intake uses the same function.

11. English tolerance 0
- In the tiered assembly (student_assignment.py:1742-1748), the per-course tolerance is 0 when the course is English and the global value otherwise.
- Every English failure therefore counts in pos3 and in 'Required unseated'.
- The [:4] slices, _HARD, the JS decoders that key on length 9, and stored-score layouts are untouched.

C. EVALUATOR AND RELATIONS

12. Side band
- evaluate_generated_timetable_candidate (candidate_eval.py, after the availability block at ~117) sets quality_score['english_access'] = {violations: V, blocked_students: B, time_unseated: E_time, by_course, pairs}.
- It is set only when the flag is on and an English section exists.
- Demand is indexed from the profiles object with a one-entry identity cache that checks `is`.
- It is the only TimetableEvaluationResult constructor (verified), so all evaluations are consistent.
- The accessor english_access_violation_count(evaluation) returns 0 when the band is absent.

13. evaluation_is_better
- First line, before the day-off delegation at :285: return False when V(candidate) > V(feasibility_ceilings or incumbent).
- The final comparisons become V-first: (V,)+lex in the priority-off '<' at :290, and (V,)+evaluation_order_key at :332.

14. stage_is_better
- The same veto first.
- DayOffPolicy.core and step compare ((V,)+_key) at their final return (:694, :724). _key itself is unchanged.
- Verified: core and step have no other callers.

15. Paths that bypass evaluation_is_better
- secondary_recovery._student_safety_ok (:69-78) and the persisted check in secondary_recovery_runner (:438-449) add V no-rise.
- _capture_persist_guard records V. _persist_guard_rejections gains a check_english_access keyword, passed as True only by V1 SA (local_search.py:1328) and load_balanced (load_balanced.py:579), whose guard_before is the full greedy board. It is never passed by solve_board (solver.py:1259), whose guard_before is a reset board.
- The fixed-pattern keep path `repair_clashes and clashes < old_clashes` stays as it is, because the instructor rule wins. Its V rise is recorded in raised_by_mandatory_repairs.
- Compaction is covered by its evaluation_is_better calls.

16. Candidate ranking
- rank_timetable_candidates sorts by (V, evaluation_order_key, penalty, id) (:226-232).

D. MANDATORY REPAIRS (the hard rule still wins)

17. Least-harm keys become (V,)+lex in three places:
- cap repair (cap_repair.py:519-521, including the `sc <= baseline` early break)
- clash fallback (:1180-1186)
- availability single-session (:1606-1613)

18. Clash _safe_choices (:996-1004) also requires V no worse.

19. The availability bundle mode (fixed_pattern_search.py:228-276) breaks equal broken-meeting counts by V.

20. Any V rise that remains is recorded per stage in result['english_access']['raised_by_mandatory_repairs']. It is never rolled back.

E. GREEDY (auto_place_board)
Covers compact, morning and balanced; the greedy phase of hybrid, adaptive and load_balanced; the optimal strategy's compact fallback; the winner re-placement; reinstatement; and the full_rebuild and compact jobs.

21. Ledger
- An incremental EnglishAccessLedger is seeded at the start of each auto_place_board call from the DB: placements on all boards, budgets for the projection, and demand from load_scenario_course_demands.
- Each unplaced planned section counts as N seats at max_per_section, and unplaced English seats may sit in either bundle, so the empty board has V = 0.
- ledger.apply() runs at the commit site (:2928-2930).
- An option's delta depends only on the option's class (4 values per course state), so it is cached per (course, class) and computed incrementally, with the from-scratch function as the test oracle.

22. English-first order
- The `for sec_round` / course_data_sorted header (:2198-2218) becomes one precomputed sequence: every section of every policy course first (by -students, then section index), then the unchanged round robin.
- strat, gap_base and slot_pref move out of the loop; they do not depend on the round.

23. Balance
- For policy courses, raw_score[1] (zeroed today, :2491-2492) becomes |seats_AM − seats_PM| of that course after the option.
- It sits behind the sub-flag TIMETABLE_ENGLISH_BUNDLE_BALANCE, default true. Without it, English-first puts every section in AM.

24. Guard
- ENGLISH_ACCESS_GUARD_RANK = 1000 × min(delta, 999) is added to score[0] next to guard_rank (:2566-2582).
- It is always below DAY_RUN_GUARD_RANK (10**6), the teacher guard (10**9) and availability (10**12).
- Because it is in score[0], it still outranks the different-day (1000) and adjacency (5000) terms that pulled STAT103 S2 to 14:45.
- It is a rank, never a filter, so no section is ever unplaced for it.
- result['english_access'] reports the greedy's V.

F. STEERING (no change to acceptance)

25. The LS v2 priority set (local_search_v2.py:301-308), chain focused_courses (chains.py:210) and the CP-SAT hotspot set (cpsat_polisher.py:236-237) put first the English courses with E_time > 0 and the courses of residual pairs.
- LS v2 stable-sorts all_moves so moves of those sections come first.

26. Cheap structural pre-filters skip the full evaluation when V would rise:
- LS v2, before the evaluate at ~463
- chain, after 536
- five-day _breaks_a_hard_rule
- the secondary structural chain (309-338)

G. CLOSING REPAIR PASS (EAR)
New module core/services/timetable_english_access_repair.py: repair_english_access(scenario_id, result, profiles, rigidity, teachers, tiers, *, mode).

27. When V = 0, it returns at once: no evaluation, no write.

28. Phase A (English bundles)
- For each group of English courses linked by a shared teacher, enumerate the AM count per course jointly (n+1 per course; equal capacities make counts sufficient).
- Assign sections with the fewest switches.
- Filter: count_instructor_clashes and count_instructor_daily_overloads must not rise; move_adds_availability_violation must be false; the pattern must be available (meeting_options_for_policy with blocked slots). Days are unchanged and English needs no room.
- Run a full evaluation on at most 4 survivors.

29. Phase B, only while V > 0
- Targets:
  - for each residual pair, the unlocked, non-external, non-online sections of C in the binding class (the class that caps alpha or pi, plus X);
  - for T > 0, the sections that empty G_i.
- Moves:
  - generate_all_repattern_moves(priority_sections=targets)
  - generate_swap_moves(hotspot_courses=...)
  - joint moves, at most 5×5: a target plus its teacher partner (_find_instructor_partners) or a same-teacher sibling, tried only when the single move fails only on instructor clash. The incident's STAT103 S1/S2 is this case.
- Each move must pass, in this order:
  - move_breaks_structural_rule: five_day_repair._breaks_a_hard_rule promoted to timetable_constraints, covering same course, day-run, availability, daily cap and instructor clash;
  - locks, external and online;
  - structural V strictly lower;
  - the room evaluator (build_recovery_room_evaluator) shows no shortage rise.
- Run a full evaluation on the 5 lowest-V survivors, then repeat, with Phase A re-run once.

30. Vetoes on every full evaluation
- Overloads and availability no rise.
- E_time no rise.
- Week-neutral in both modes: instructor_schedule_regressions(board in hand, candidate) is empty, no 5th day, and DayOffPolicy.keeps_breaches holds.
- [:4] may rise, because English ranks above students. It is reported as score_before and score_after.
- Choice: min (V, E_time, evaluation_order_key).

31. Persist
- Phase A only: persist_section_states_to_scenario, as fixed_pattern_search does.
- Phase B: secondary-runner style _persist_exact_room_result plus _sync_recovered_meetings inside transaction.atomic. The persisted re-check requires:
  - V persisted = V candidate < V0;
  - E_time no rise;
  - optimiser_safety_regression empty;
  - instructor regressions empty;
  - availability, rooms and week_closure no worse;
  - else set_rollback, with reason 'rooms' or 'persist'.

32. Budget and report
- Budget: TIMETABLE_ENGLISH_ACCESS_REPAIR_MAX_EVALUATIONS = 60 and TIMETABLE_ENGLISH_ACCESS_REPAIR_SECONDS = 30, using WorkBudget and checkpoint().
- Report: before and after (V, B, E_time); pairs with shared/need/flow/classes/binding sections and a reason (locked, instructor_rule, teacher_week, rooms, english_time, budget, no_legal_move); moves; evaluations; seconds; stop_reason.

H. WIRING

33. Full mode (optimizer_v2.py)
- Call EAR after repair_instructor_availability (~2269) and before capture_instructor_schedule_after_hard_repairs, so compaction and secondary recovery run on its board under the V veto.
- Add ('english_access_repair', ('moves',)) to _changed_keys in refresh_final_score_after_instructor_passes (:603). score_before_instructor_passes then stays the search's own score, so the student gate never judges EAR's cost.
- In the reinstatement branch (:2314-2323), re-run EAR when V > 0, before refresh_final_score_after_required_section_repair. G5 changes teachers only.

34. Optimise Current
- Call EAR after repair_instructor_availability (~2926), inside run_stage_under_week_closure, recording a dropped stage on a breach.
- Store baseline_english_access next to baseline_score (:2554), and english_access_before_instructor_passes in the refresh helper.

35. Runner (v2_runner.py)
- optimiser_english_access_regression: a like-for-like backstop (V before the instructor passes against the baseline V, current mode only) joins the blocking regressions (:1389-1414).
- result['english_access'] summarises the final evaluation.
- After any restore_scenario, re-measure into run_end.

36. planner_job_runner._execute_engine
- After MODE_SCHEDULER_BUILD, MODE_FULL_REBUILD and the compact branch, call enforce_english_access_after_build(scenario_id, result), which runs EAR week-neutral and attaches the report.
- The bench's _run_engine calls it for scheduler_generate as well.

37. Workspace (R4: never refuse, always show)
- build_scenario_quality copies quality_score['english_access'] into its payload at no extra cost.
- An Issues row per residual pair, "English access · ENG102 × STAT103 · 27", beside registrationRows (~6840).
- 'Required unseated' now includes every English failure.
- check_publish_readiness adds the WARNING item english_access_blocked through warn(), next to the cross-board item (:6359-6374). It is not a blocker; text goes in READINESS_ITEM_TEXT in English and Arabic.
- _apply_bulk_safe_time_moves (:4945-5049) builds the ledger once and skips any candidate with delta > 0, English switches included, with reason english_access.
- The manual move, switch and create views are unchanged. H15 is unchanged. No MRI-page file is touched.

I. FLAGS AND SAFETY

38. Flags
- TIMETABLE_ENGLISH_ACCESS_RULE: default true in code. Off = byte-identical: no band, no ordering change, tolerance 3, no pin, no pass.
- TIMETABLE_ENGLISH_BUNDLE_BALANCE: default true.
- The two budgets.
- All are read from settings at call time, as in timetable_flags, so bench --set works.

39. No silent breakage
- The tuple stays at 9 and no slice is edited.
- Absent bands read as 0, and all bands are produced by one constructor.
- pos3's English meaning changes only with the flag on, and consistently within a run.

ORDER OF WORK
- 1: pure module plus rule tests.
- 2: flags, tier pin and tolerance.
- 3: side band, relations, bypass paths and ranking. Then a bench A/B.
- 4: mandatory repairs.
- 5: greedy.
- 6: EAR plus wiring and runner.
- 7: planner jobs.
- 8: workspace and JS.
- 9: bench fields and the fixture command.
- 10: docs.
- Mutation-test each new test as it is written.

## Files, in order of work

- `core/services/timetable_english_access.py (NEW, pure, no DB at import)`: Contents:
- ENGLISH_BUNDLES from ENGLISH_INTENSIVE_POLICY.patterns.
- is_english_course(key) (lru_cache).
- occ_class(meetings): half-open, 2 bits, online meetings included.
- pair_flow / pair_shortfall: the closed form.
- english_seat_bound and t_term: the corrected T, which replaces A's H and B.
- EnglishDemand.from_profiles (one-entry identity cache) and from_demand_rows.
- english_access_report(sections, demand): V, B, by_course with capacity_short, pairs with N/A/P/X and the binding sections.
- english_time_unseated(states, sections_by_id).
- EnglishAccessLedger: from_db(scenario_id), project_unplaced, delta(course, class) cached per class, apply.
The from-scratch report is the oracle for the ledger.
- `config/settings.py + core/services/timetable_flags.py`: Add:
- TIMETABLE_ENGLISH_ACCESS_RULE (default 'true'), with is_english_access_rule_enabled()
- TIMETABLE_ENGLISH_BUNDLE_BALANCE (default 'true')
- TIMETABLE_ENGLISH_ACCESS_REPAIR_MAX_EVALUATIONS (60)
- TIMETABLE_ENGLISH_ACCESS_REPAIR_SECONDS (30)
Follow the TIMETABLE_SECTION_DAY_SPREAD pattern (settings.py:1102).
- `core/services/timetable_course_tier.py`: classify_course_tier (:42-59): when the flag is on and the code resolves to ENGLISH_INTENSIVE_POLICY, return 'T2' before the prefix rules. ENGL103, ENG103, ENG1010 and ENG102A are unaffected.
- `core/services/timetable_student_assignment.py`: Tiered assembly (:1742-1748): iterate t2_unresolved_by_course.items() with a per-course tolerance (0 for English when the flag is on, else the global value). The seating block (:152-662) is untouched, so the parity test stays green.
- `core/services/timetable_candidate_eval.py`: - After the availability block (~:117), add quality_score['english_access'] (only with the flag on and an English section present).
- rank_timetable_candidates (:226-232) sorts by (V, evaluation_order_key, penalty, id).
- `core/services/timetable_optimisation_policy.py`: - Add english_access_violation_count(evaluation) next to availability_violation_count (:256).
- evaluation_is_better: V veto as the first statement, before the day-off delegation at :285. V-first in the priority-off '<' (:290) and in the final key comparison (:332).
- stage_is_better (:1067): V veto first.
- DayOffPolicy.core and step: compare ((V,)+_key) at their final returns (:694, :724). _key, _HARD and evaluation_order_key stay unchanged.
- `core/services/timetable_constraints.py + core/services/timetable_five_day_repair.py`: - Promote five_day_repair._breaks_a_hard_rule (:282-306) to constraints.move_breaks_structural_rule, a pure move with an alias kept.
- Add english_access_violations(sections_by_id, demand) and move_raises_english_access(sections_by_id, demand, v_before).
- Five-day repair gains a demand parameter for the pre-filter.
- `core/services/timetable_secondary_recovery.py + timetable_secondary_recovery_runner.py`: - _student_safety_ok (:69-78) also requires V no rise.
- Structural pre-filter in the gate chain (:309-338).
- The persisted check (:438-449) adds a V no-rise row.
- `core/services/timetable_local_search.py + core/services/timetable_load_balanced.py`: - _capture_persist_guard records english_access from its evaluation.
- _persist_guard_rejections(board, before, *, preserve_teacher_quality=True, check_english_access=False) adds the reason 'English access shortfall increased'.
- Pass check_english_access=True only at local_search.py:1328 (SA) and load_balanced.py:579. Never at solver.py:1259, whose guard_before is the reset board.
- `core/services/timetable_instructor_cap_repair.py + core/services/timetable_fixed_pattern_search.py`: - Least-harm keys become (V,)+lex at cap_repair.py:519-521, 1180-1186 and 1606-1613; the early break compares the same key against the baseline.
- _safe_choices (:996-1004) adds V no-worse.
- The availability bundle mode (fixed_pattern_search.py:228-276) breaks ties by V.
- The repair_clashes keep path (:159) is unchanged; record its V delta.
- Each repair's report gains english_access_delta.
- `core/services/timetable_autoplace.py`: - Seed EnglishAccessLedger.from_db at the start of auto_place_board.
- Precomputed English-first sequence replaces the loop header (:2198-2218).
- Balance term in raw_score[1] for policy courses (:2491-2492), behind the BALANCE flag.
- ENGLISH_ACCESS_GUARD_RANK = 1000 × min(delta, 999) added to score[0] (:2581), always < DAY_RUN_GUARD_RANK.
- ledger.apply at the commit site (:2928-2930).
- result['english_access'].
- If warm start is on, the retained baseline option must not carry a higher English rank (:2620-2636).
- `core/services/timetable_local_search_v2.py + timetable_local_search_chains.py + timetable_cpsat_polisher.py`: Steering, behind the flag:
- English-focus courses (E_time > 0 courses and residual-pair courses) are prepended to the LS v2 priority set (:301-308), chain focused_courses (:210) and the CP-SAT hotspot set (:236-237).
- LS v2 stable-sorts all_moves so the focus moves come first.
- Structural V pre-filters before the evaluate calls (LS v2 ~:463, chain after :536).
- `core/services/timetable_english_access_repair.py (NEW)`: repair_english_access(...), as G.27-32 of the design:
- Phase A: joint English bundle counts per teacher-linked group.
- Phase B: binding-class targets with repattern, swap and joint teacher-partner moves.
- move_breaks_structural_rule, the room evaluator, the full-evaluation vetoes (E_time, week-neutral, overload, availability, day-off ratchet).
- Secondary-runner-style savepoint persist and persisted re-check.
- Budget and report.
Also enforce_english_access_after_build(scenario_id, result) for writers outside V2.
- `core/services/timetable_optimizer_v2.py`: Full mode:
- Call EAR after repair_instructor_availability (~:2269), before capture_instructor_schedule_after_hard_repairs.
- Re-run it when V > 0 inside the reinstatement branch (:2314-2323), before its refresh.
Current mode:
- Call EAR after repair_instructor_availability (~:2926) under run_stage_under_week_closure.
Both modes:
- Add ('english_access_repair', ('moves',)) to _changed_keys in refresh_final_score_after_instructor_passes (:603).
- Store baseline_english_access (:2554) and english_access_before_instructor_passes.
- Attach result['english_access'] in the refresh helpers (:577, :655).
- `core/services/timetable_v2_runner.py`: - optimiser_english_access_regression: like-for-like (V before the instructor passes against baseline V, current mode only), wired into blocking_regressions (:1389-1414) with a label.
- Re-measure run_end after restore_scenario (:1418-1425).
- `core/services/planner_job_runner.py`: _execute_engine (:465-512): call enforce_english_access_after_build after build_into_scenario, after the full_rebuild (adaptive) branch and after the compact branch.
- `core/services/timetable_scenario_quality.py + core/services/timetable_workspace.py`: - The quality payload copies quality_score['english_access'] (:352-366).
- check_publish_readiness: WARNING item english_access_blocked per residual pair through warn(), near :6359-6374. It is never a blocker and uses collect mode for broken English.
- _apply_bulk_safe_time_moves (:4945-5049): one ledger; skip delta > 0 with reason 'english_access', English switches included.
- No change to manual views, H15 or validate_placement.
- `static/js/page-timetable-workspace.js`: - READINESS_ITEM_TEXT.english_access_blocked in English and Arabic (IS_AR idiom, bdi or isolatedText for codes; :2103-2131).
- Issues rows from quality.english_access.pairs beside registrationRows (~:6840), tone 'registration'.
- No decoder change (length 9 untouched).
- No MRI files.
- `core/services/timetable_benchmark.py + core/management/commands/bench_english_fixture.py (NEW)`: - measure_board (:221) adds english_access_violations, english_blocked_students, english_time_unseated, english_unresolved_by_course, english_capacity_short, instructor_overloads and availability_violations.
- Add them to the delta keys (:643), _SPREAD_KEYS (:668) and render_table (:774).
- _result_fields copies english_access and english_access_repair.
- New STAGE_FUNCTIONS entry for repair_english_access (probe 'board').
- _run_engine scheduler path calls enforce_english_access_after_build.
- New copy-only fixture command, using the same refusal as bench_timetable.py:45-67. It mutates a copy of 666 in place into INC (ENG102 2×50 both PM; STAT103 2×50 with one teacher at MON/WED 16:00-17:15 and 14:45-16:00). With --rename ENG101 it makes INC101 on a second copy.
- `docs/TIMETABLE-CONSTRAINTS.md + docs/TIMETABLE-ENGLISH-PATTERNS-VALIDATION.md + docs/SCHEDULER-BLUEPRINT.md`: - New H-EA row: definition, priority (:133-139) and enforcement table (:325-336).
- English contract text (:14).
- English tolerance 0 and tier pin noted at :96.
- D19 note: today's policy is AM or PM per section; the bundle balance is default and is decided by the bench arm.

## Tests

- Unless noted, every test is parametrised over ENG101 and ENG102 with identical expected numbers. Each test names the code it pins, which is the mutation that must turn it red.
- Rule test test_incident_pair_shortfall_27 (tests/test_timetable_english_access_rule.py): ENG 2×50 both PM; STAT103 S1 MON/WED 16:00-17:15 (50) and S2 MON/WED 14:45-16:00 (50); 77 shared. Expect S = 27, T = 0, B = 0, V = 27. Mutation: drop the N+P cap in pi, and the test goes red.
- Rule tests test_flip_one_english_section_clears and test_move_stat103_s2_to_1030_clears: V = 0 in both.
- Rule test test_half_open_boundary: 16:00-17:15 has class ∅ and 15:55-17:10 has class {PM}. Mutation: a closed interval.
- Rule test test_single_bundle_capacity_not_counted, the regression for design A's H flaw: 1×50 PM, 80 students, co-courses free. Expect V = 0 and capacity_short = 30. Mutation: A's H term gives 30.
- Rule test test_combination_block: C1 has a single AM-window section, C2 a single PM-window section, English is in both bundles, and one student takes all three. Expect F = ∅, B = 1, T = 1, V ≥ 1. H15 says clash-free. Mutation: drop the G_i intersection.
- Rule test test_closed_forms_match_oracle: seeded random instances, with the pair flow and seat_E compared against timetable_pair_feasibility._bfs_augment. Mutation: remove the N+A+P cap.
- Rule test test_identity_and_scope: ENG101×ENG102 counted once; a cross-board co-course and a visitor are counted; an online meeting occupies; a course with no placed section is ignored; ENGL103, ENG103, ENG1010 and ENG102A have no rule.
- Rule test test_ledger_delta_equals_recompute: telescoping from an empty board with projection, every delta is ≥ 0 and the deltas sum to the final V.
- Relation test (tests/test_english_access_relations.py): the band is present only with the flag on and an English section. With the flag off, tuples and rank order match master on pinned evaluations.
- Relation test: evaluation_is_better refuses a candidate with lower lex and higher V with priority on, with priority off, and inside day_off_scope (policy.step). stage_is_better refuses it under policy.core and plain. Mutation: delete the top-of-function veto.
- Relation test: V-first accepts lower V with equal [:4] and a worse order key. rank_timetable_candidates puts V = 0 first. _student_safety_ok refuses a V rise.
- Relation test: the persist guard gives 'English access shortfall increased' on the SA and load_balanced paths. solve_board from a reset board whose result raises V against that reset board is kept. Mutation: enable the check for the solver.
- Score test: one unresolved ENG102 student adds 1 to pos3 while a non-English T2 course still tolerates 3. Both English codes are pinned T2 with plan counts 1 and 12. ENGL103 is T3. test_student_assignment_parity stays green.
- Repair test (tests/test_english_access_repairs.py): cap repair picks the V-neutral relocation over a lower-lex one that raises V. When every relocation raises V, it picks the smallest rise and reports it.
- Repair test: clash _safe_choices refuses a V rise. The fixed-pattern repair_clashes keep path keeps an instructor-clash fix that raises V and records it in raised_by_mandatory_repairs, because the instructor rule wins. The availability bundle mode breaks ties by V.
- Greedy test (tests/test_english_access_greedy.py, DB): English sections are placed before every other section, read from the placement_results order.
- Greedy test: on an empty board, 2 English sections split AM and PM. With BALANCE=false both go to AM.
- Greedy test: incident budgets with English forced PM by a teaching-time rule. STAT103 S2 is not inside 13:00-16:00 SUN/MON/WED/THU, V = 0, and no instructor clash is added. Mutation: zero the guard, and S2 lands at 14:45 with V = 27.
- Greedy test, rank order: a day-run option beats an English-blocking option is never true; the English-blocking option wins. A fixed teacher's forbidden option (10**12) never beats an English-costly one.
- Greedy test, rank not filter: with every non-PM STAT103 slot blocked, S2 is still placed and result['english_access'] reports 27. Reinstatement places a missing STAT103 section outside the English window.
- Pass test (tests/test_english_access_repair_pass.py): the incident board is persisted. repair_english_access(mode='current') flips one English section, V goes from 27 to 0, there is no new instructor clash, overload or availability violation, and teacher days and idle are unchanged.
- Pass test: English sections locked. Phase B relocates STAT103 S2, jointly with S1 when only an instructor clash blocks the single move. Rooms are reassigned and V = 0. Mutation: drop the joint moves.
- Pass test: everything locked gives no change and reason 'locked'. If the only fix raises a teacher's idle, there is no change and reason 'teacher_week'. A V-lowering move that raises E_time is refused. V = 0 means no evaluation and an unchanged board digest. A forced rooming failure undoes the savepoint with reason 'rooms'.
- Pipeline test (tests/test_english_access_pipeline.py): run_v2_optimisation_guarded full on the incident scaffold gives final V = 0, required_sections_missing = 0, and unchanged hard clash counts.
- Pipeline test: mode='current' on the incident board is kept, not rolled back. V goes from 27 to 0, the student gate does not fire, and score_before_instructor_passes equals the search score. Mutation: remove the _changed_keys entry.
- Pipeline test: a forced residual (teacher rules force English PM, and STAT103's legal slots are only in PM) leaves V minimal and above 0, nothing unplaced, and the pair reported with its reason.
- Pipeline test: _execute_engine in scheduler mode with a stubbed build_into_scenario that writes the incident board runs the post-build pass and reports it.
- Workspace test (tests/test_english_access_workspace.py): a manual move of STAT103 S2 into PM is saved (200). The quality payload shows english_access V = 27. Readiness has the warning english_access_blocked and stays not blocked.
- Workspace test: switch-pattern is never refused. The bulk safe-move fixer skips a V-raising candidate with reason 'english_access' and applies the others.
- Frontend test: READINESS_ITEM_TEXT.english_access_blocked renders in English and Arabic, and the Issues row renders from quality.english_access.pairs.
- Unchanged suites: test_timetable_h15_blocked_overlap_severity.py, test_tw_slot_verdict.py and test_pr3_decision_trace.py run as they are.
- Bench test (tests/test_bench_timetable.py): measure_board has the english_* fields plus overload and availability counts; the delta and spread keys include them; _result_fields copies english_access; the fixture command refuses the repo DB.
- Flag-off byte identity: on pinned English fixtures, greedy boards, evaluation tuples and candidate order with TIMETABLE_ENGLISH_ACCESS_RULE=false equal those recorded from master.

## Measurement

Everything runs on local SQLite copies only. bench_timetable refuses the repo DB (bench_timetable.py:45-67). No online scenario and no MRI page is involved.

1. Copies
- Checkpoint the WAL, then copy C:/Users/user/myUniproject/db.sqlite3 three times into the scratchpad: base.sqlite3, inc.sqlite3 and inc101.sqlite3. The DB is at 0086 = head, so no migrate is needed.
- Run `python manage.py bench_english_fixture --database <inc.sqlite3> --from 666 --shape incident`.
- Run the same on inc101.sqlite3 with `--rename ENG101`.
- Note the printed scenario ids: --scenarios takes integers, so the INC and INC101 names are placeholders.

2. Flags
- '--flags production' reads the retired render.yaml.
- Take the TIMETABLE_* values read-only from the VPS private/advisor-runtime.env and pass them with --set on every run.

3. Paired runs, 12 seeds, for each arm in {false, true}
- `python manage.py bench_timetable --database <base> --scenarios 663 665 666 669 --action both --repeats 12 --vary-seed --seed 1 --set TIMETABLE_ENGLISH_ACCESS_RULE=<arm> <VPS sets> --json base-<arm>.json`
- The same on inc.sqlite3 and inc101.sqlite3 with their scenario id.
- `--action generate` only on 664 (legacy English rows: Generate only).
- `--action scheduler_generate --repeats 3` on 665 and INC.
- Extra arm, rule on: `--set TIMETABLE_ENGLISH_BUNDLE_BALANCE=false`. This is the D19 evidence: split versus same bundle.
- If the VPS has the day-off policy on, repeat the true arm with it on and off.

4. Parity
- Master checkout against the branch with the flag off, on 663 and 665, seeds 1-3: identical board digests.
- Branch flag on against flag off on 663 (no English): identical digests on all 12 seeds.

5. Metrics
- New: english_access_violations (V), english_blocked_students (B), english_time_unseated (E_time), english_unresolved_by_course, english_capacity_short, and the EAR fields (moves, evaluations, seconds, stop_reason, raised_by_mandatory_repairs).
- Existing: unresolved_students, score[0..3], hard_clashes, required_sections_missing, instructor_overloads, availability_violations, teacher_working_days, teacher_idle_minutes, teachers_on_five_days, meetings_moved, outcome, wall_seconds, stage seconds.
- Compare English through V and E_time, not through raw score[3]: tolerance 0 changes pos3 by construction between the arms.

6. Pass criteria, judged per paired seed. Report min, median and max and wins/losses/ties, never a median alone.
- P1 (INC and INC101): V after = 0 on 12/12 seeds for generate and for optimise_current. E_time and English unresolved after are at most the control on every seed.
- P2 (R2): INC against INC101 gives equal V, B and E_time on every seed, and equal digests after renaming. Any difference must be explained (determinism across the rename is unverified).
- P3 (665/666): V after = 0 on 12/12. E_time and ENG102 unresolved are at most the control on at least 10/12 seeds, with median at most the control. This is non-regression: the multi-course residual is documented, not a failure.
- P4 (669): every residual pair carries a reason, capacity_short is reported, and required_sections_missing = 0.
- P5 (663): identical digests across the arms.
- P6 (R5): on no paired seed do hard_clashes, overloads, availability violations, required_sections_missing or teachers_on_five_days exceed the control. No new rolled_back outcome.
- P7 (cost): median wall time at most +10% for generate and +15% for optimise_current; max at most 1.25× control; EAR within budget, and 0 s whenever it starts at V = 0.
- P8 (student cost, review trigger): report the Σ score[0..3] and unresolved_students deltas. Any seed where non-English required-unseated rises by more than the English students freed goes to the owner as an exchange-rate decision before the flag is enabled in production.

## Deferred

- An exact joint check over several courses per English course (CP-SAT or ILP), to close the gap where V = 0 still leaves students blocked.
- E_time as a veto in every stage, or English seating priority over T1 students (an exchange rate). Owner decision, informed by bench P8.
- Encoding V or English proxy weights in the CP-SAT polisher, solve_board and scheduler/solve.py, and ranking the scheduler's portfolio finalists by V. v1 relies on vetoes, ranking and the closing pass.
- A per-move V delta inside the V1 SA and load_balanced move loops. The persist guard and candidate ranking are enough in v1.
- Showing the V delta in the Move-dialog slot verdict and on the English AM/PM chooser, and a decision-trace sentinel ENGLISH_ACCESS (test_pr3_decision_trace.py known set).
- Making english_access_blocked a publish blocker, and making H15 capacity-aware. Owner decisions; H15 and its tests stay pinned.
- Letting the pass spend teacher idle or a spare day in Generate, and any relaxation of Optimise Current's saved week for English. v1 is week-neutral in both modes; owner decision.
- The D19 choice between balanced and same-bundle English sections. The BALANCE flag defaults to true; the bench arm gives the evidence and the owner decides.
- Human-approved writers (apply_global_repair_plan, manual import, board Copy): not gated, but the board shows the result.
- Turning the flag on in production. A merge deploys nothing, and deploying needs the owner's yes. The MRI page and its assets, and online saved exam timetables, are never touched.

## Unverified at design time

- Prod scenario 63: the ENG102×STAT103 shared count (s'=77 is borrowed from local 665), the 2×50 seats, the single STAT103 teacher and the slot config. S = 27 is a hypothesis.
- Whether the final STAT103, CS112 and CS163 times in scenario 63 came from the greedy or from later stages or Optimise Current.
- Prod TIMETABLE_* values in the VPS private/advisor-runtime.env (day-spread, day-off policy, tiered tolerance, instructor priority), and whether render.yaml still matches them.
- ENG101's plan count and tier in production. The tier pin removes the dependence but changes ENG101's tier if it was T1.
- Cost: V from scratch is estimated at about 1-2 ms per evaluation and the ledger delta at about 0.1 ms per decision; the full evaluation cost and the EAR wall time were not measured.
- That the seating counts online meetings as occupying (the map cites student_assignment.py:199-201). The rule mirrors this.
- That the demand course_key and SectionState.course_code (ts.course_key or ts.course_code) match everywhere. This is the same assumption the seating makes.
- That the V values on 665, 666 and 669 under the corrected T term match design A's prototype (0, 0 and 14). A's H flaw does not trigger there because both bundles are open, but the numbers were not recomputed.
- That the ENG101 twin's demand can be renamed in place on a copy (the source behind load_scenario_course_demands was not traced), and that boards are digest-identical across the rename.
- That auto_place_board persists each board before the next one, so the ledger can be reseeded from the DB per board.
- That the TIMETABLE_PR3_WARM_START flag is off in prod. If it is on, warm-start retention must respect the English rank.
- That scheduler validate() can be re-run after the post-build pass. It needs a scheduler Snapshot and Board; no loader was found.
- That cap repair's _score() return value has no consumer other than the least-harm comparisons, which matters for prefixing V.
- That Phase B's neighbourhood (single, swap, and joint teacher-partner moves) fixes the case where English is locked in the incident geometry.
- That the workspace quality read and the Issues list refresh after every manual move, and that computing V in check_publish_readiness is fast enough for every readiness refresh.
