# Timetable Workspace — Constraint Registry

The single source of truth for every constraint the Workspace planner applies.
One row per constraint: its **type**, where its **source of truth** lives, the
**stages** that enforce it, the **flag** that gates it (if any), and the
**default**. Keep this in sync when adding or changing a planner constraint.

The planner is a matheuristic: greedy construction → portfolio ranking → local
search (LS-v2 / chain) → CP-SAT polish, with per-strategy variants (compact,
morning, balanced, optimal, hybrid, load-balanced, adaptive). "All stages"
below means: greedy `auto_place_board`, per-board CP-SAT `timetable_solver`,
global polisher `timetable_cpsat_polisher`, load-balanced `timetable_load_balanced`,
old SA `timetable_local_search`, and the catalog-driven LS-v2 / chain.

## Hard constraints (violations never accepted)

| Constraint | Type | Source of truth | Enforced in | Flag | Default |
|---|---|---|---|---|---|
| One meeting per day per section | hard | meeting-pattern enumeration | greedy option-gen; CP-SAT all-different-days; SA/load-balanced/polisher domains | — | always |
| Weekly meeting pattern: credit default (3cr→2×75, 4cr→2×75+100, 2cr→1×100, 1cr→1×75), unless the scenario sets a 3-credit course to **2×100** (two 100-minute meetings on two days, in the 100-minute columns, in a **lecture** room); a new scenario's row takes the value its programmes agreed on (`ProgrammeRequirement.meeting_pattern`, set in Section Planning: copied by Generate, handed to the scheduler; a programme that set nothing does not count, any disagreement keeps the default, as does a course its programmes' rows teach at different credit hours); ENG101/ENG102 keep their fixed bundles | hard | `ScenarioSectionBudget.meeting_pattern` → `get_meeting_pattern(..., meeting_pattern=)` (`timetable_autoplace.py`; shapes in `timetable_meeting_shape.py`) | all stages (greedy, one-teacher guard, CP-SAT both builders, V2 catalog; movers keep placed lengths) | — (`""` = default) | always |
| Same-course sections never overlap (instructor double-booking); with `TIMETABLE_SAME_TIME_TEACHERS` only the sections of one person never do | hard | bitmask overlap | greedy hard-filter; CP-SAT/SA/load-balanced/polisher; **polisher also HARD vs fixed/locked siblings** | — | always |
| Real instructor clash (same named instructor, overlapping times) | hard | `TermSectionMeeting.instructor` | greedy scoring-loop filter | `TIMETABLE_PR4_INSTRUCTOR_CLASH_ENABLED` | true |
| **Blocked slots** (`scenario.blocked_slots` = `[{day,start}]`) — a true slot-domain exclusion | hard | `TimetableScenario.blocked_slots`; set via `blocked_slot_keys()` (`timetable_validation.py`) | **all stages, by construction** (greedy enumerator, CP-SAT slot build, SA/load-balanced `valid_options`, polisher slot build) | — | always (no-op when empty) |
| **Locks** (`SectionPlacement.is_locked`) — section time freeze, NOT a slot ban | hard | `is_locked` rows on the board (read directly per stage) | **all stages + all persist paths**: locked sections' days/times never moved/relocated; preserved through the `tw_auto` delete/recreate. Rooms stay assignable (a lock does not freeze the room); only externally owned sections keep their rooms | `TIMETABLE_ENFORCE_LOCKS` | **true** (latent until rows are locked) |

Note on locks vs blocked slots: a **blocked slot** removes a `(day,start)` cell
from every section's domain. A **lock** freezes one section in place and seeds
its occupancy — two *different* courses may still legally share a `(day,start)`
in different rooms with disjoint students, so locks are enforced as
"freeze + seed", never as a blanket cell ban.

## Soft constraints (penalised, not forbidden)

| Constraint | Where | Notes |
|---|---|---|
| Cross-course student overlap | greedy 6-tuple (semi-hard, pos. 3), CP-SAT/polisher penalty | weighted by shared-student count |
| Idle-gap minutes between on-campus meetings | greedy gap term; CP-SAT gap penalty | extra penalty for ≥60-min gaps crossing the 13:00 midday boundary |
| **Instructor daily idle gap** (per-instructor span) | greedy gap term (pos. 3, weight 1×); evaluator **position 6** (a 7th score element, strictly below every student + reserve term) | minimise idle minutes between an instructor's consecutive same-day classes; only counts courses with an assigned instructor; can never trade away a student outcome. Gated `TIMETABLE_INSTRUCTOR_GAP_PENALTY_ENABLED` (default OFF). Result payload carries `instructor_gap_metric` |
| Same-course back-to-back preference | `timetable_same_course.py` | miss = 5000; different-day = 1000; overlap = 10000 |
| Online-courses-late, time-consistency, day-spacing, slot-density | greedy 6-tuple + CP-SAT | scheduling-quality preferences |
| Quality policy v1 (`weak_slot`, `day_balance`, `spare_capacity`, `section_balance`, `room_change`, `student_day_overload`) | `timetable_quality.py` | ranks equal hard outcomes |

## Room feasibility (rooming pass, PR2 oracle)

Checked in order, most-specific reason wins (`timetable_room_oracle.py`): **type**
(labs need lab rooms; "is lab" = duration ≥ 80 on a 4-credit course, so a 3-credit
2×100 course's 100-minute meetings are lectures in lecture rooms) → **gender**
→ **capacity** → **capacity buffer** (`demand × TIMETABLE_CAPACITY_BUFFER`, default
1.1) → **occupancy**. Gated by `TIMETABLE_PR2_ROOM_ORACLE_ENABLED` (true). Soft
room-stability preference keeps a section in the same room across its meetings.

## Prayer — grid-compliant by construction, NOT enforced in code

The planner uses **fixed slot grids** whose curated start times never fall
inside a prayer window, so prayer compliance holds by grid construction. There
is **no code that checks or enforces it** — the default `DEFAULT_SLOTS` /
`DEFAULT_LAB_SLOTS` simply omit those start times. (An earlier
`assert_slot_grid_prayer_compliant()` grid validator was never wired into the
pipeline and has been removed.) A hand-edited non-compliant `slot_config` is
therefore not caught by anything — grid curation is the sole safeguard. (Soft
idle-gap penalties around the 13:00 midday boundary are scheduling-quality,
unrelated to prayer.)

## Pipeline acceptance gates (meta-constraints)

| Gate | Where | Guarantee |
|---|---|---|
| Evaluator gate (CP-SAT polisher) | `timetable_cpsat_polisher.py` | persists only on a strict lexicographic improvement confirmed by the real student-assignment evaluator |
| **SA evaluator gate** | `optimize_and_persist_board` (`timetable_local_search.py`) | SA rolls back any strict regression of the canonical student-assignment score vs the greedy/CP-SAT baseline — it can never persist a worse student outcome by chasing its private gap-cost |
| Persist-what-you-evaluated | `optimise_scenario_timetable_v2` step 5 | the evaluated winner's sections are persisted verbatim (atomic), so the saved board cannot drift from the reported `final_score` |
| Safety-regression rollback | V2 view | snapshots placements and rolls back a candidate that worsens the student outcome or hard operational constraints |
| Publish readiness | `check_publish_readiness` (`timetable_workspace.py`) | blocks publish on: no boards / empty board / critical conflicts (overlap, instructor) / room clashes / `UNASSIGNED` rooms / **placements on blocked slots**; warns, never blocks, on a section at different times on two boards and a room two boards use at the same time |

## Flags (config/settings.py)

| Flag | Default | Effect |
|---|---|---|
| `TIMETABLE_ENFORCE_LOCKS` | true | enforce registrar locks across all stages + persist paths |
| `TIMETABLE_CAPACITY_BUFFER` | 1.1 | room-sizing multiplier |
| `TIMETABLE_PR2_ROOM_ORACLE_ENABLED` | true | typed room-feasibility reasons |
| `TIMETABLE_PR4_INSTRUCTOR_CLASH_ENABLED` | true | real instructor-clash hard filter |
| `TIMETABLE_INSTRUCTOR_LINKS_ENABLED` | true | source instructor identity from the lists of who may teach a course (`CourseTeacher`, per-person clash) instead of free-text |
| `TIMETABLE_ONE_TEACHER_PER_SECTION` | **false** | charge each section to ONE linked teacher (or "to be decided") instead of every linked teacher; needs the links flag; off → byte parity |
| `TIMETABLE_SAME_TIME_TEACHERS` | **false** | two sections of one course may stand at one time when different people teach them (`docs/TIMETABLE-CONSTRAINTS.md` §1.5); needs one teacher per section; off → byte parity |
| `TIMETABLE_DEPARTMENT_SECTIONS` | **false** | in a timetable of several departments each opens the sections of its own students and seats them there first (`docs/TIMETABLE-CONSTRAINTS.md` §1.6); needs the switch above; off → byte parity |
| `TIMETABLE_GROUP_WEEK` | **false** | Generate also plans whole weeks, group by group (`docs/TIMETABLE-CONSTRAINTS.md` §1.7); needs the switch above; off → byte parity |
| `TIMETABLE_INSTRUCTOR_GAP_PENALTY_ENABLED` | **false** | soft objective minimising instructor daily idle gaps; needs `TIMETABLE_INSTRUCTOR_LINKS_ENABLED`; off → 6-element score (byte parity) |
| `TIMETABLE_LAB_HEURISTIC_UNIFIED` | true | unified lab-room predicate |
| `TIMETABLE_PR3_WARM_START_ENABLED` / decision-trace / stage-telemetry / async (PR6/7/8) | true | observability + async shims |

Superseded: the flag-gated prayer-overlap runtime rule
(`TIMETABLE_ENFORCE_PRAYER_OVERLAP_RULE`, `TIMETABLE_PRAYER_WINDOWS`) is dormant
(absent from settings → off, no windows configured) and replaced by the
slot-grid compliance guard above. Its remaining helpers
(`prayer_overlap_rejection`, the `PRAYER_OVERLAP` sentinel) are slated for
deletion in a follow-up cleanup.
