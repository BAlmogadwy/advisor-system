"""
core/services/timetable_cpsat_polisher.py
Global CP-SAT polisher for cross-board timetable optimisation.

Takes an existing timetable (after greedy + local search) and runs a
single CP-SAT pass across ALL boards simultaneously, with:
  - Cross-board student overlap penalties
  - Warm-start hints from current best
  - Same section set (no adding/removing sections)
  - Proxy objective → verified by full assignment evaluator

This is a POLISHER, not a rebuilder — it only accepts improvements
confirmed by the student-assignment evaluator.
"""

from __future__ import annotations

import functools
import logging
import time
from collections import defaultdict

from ortools.sat.python import cp_model

from core.models import DeliveryBoard
from core.services.cpsat_resources import BudgetedCpModel, ModelTooLarge, cpsat_workers
from core.services.instructor_availability import EMPTY_AVAILABILITY, InstructorAvailability
from core.services.timetable_assignment_models import (
    SectionMeeting,
    SectionState,
    StudentProfile,
    TimetableEvaluationResult,
)
from core.services.timetable_autoplace import (
    DEFAULT_LAB_SLOTS,
    DEFAULT_SLOTS,
    WEEKDAYS,
    placeable_slots,
)
from core.services.timetable_candidate_eval import evaluate_generated_timetable_candidate
from core.services.timetable_constraints import move_introduces_day_run
from core.services.timetable_course_policy import (
    get_course_meeting_policy,
    meeting_options_for_policy,
)
from core.services.timetable_decision_trace import DecisionTrace
from core.services.timetable_demand import load_scenario_course_demands
from core.services.timetable_flags import is_section_day_spread_enabled
from core.services.timetable_instructor_availability import (
    meetings_blocked,
    option_blocked,
    option_meetings,
    rule_ids,
)
from core.services.timetable_optimisation_policy import evaluation_is_better
from core.services.timetable_pr4_instructor import (
    get_instructor_daily_cap,
    is_instructor_clash_enabled,
    is_instructor_daily_cap_enabled,
)
from core.services.timetable_run_seed import seed_for
from core.services.timetable_section_holders import may_meet
from core.services.timetable_solver_codes import CPSAT_IMPROVED, is_stage_trace_enabled
from core.services.timetable_stage_telemetry import (
    is_stage_telemetry_enabled,
    record_stage_iterations,
    record_stage_ms,
)
from core.services.timetable_work_budget import deterministic_limit, record_cpsat_stop
from core.services.timetable_workspace import _time_mask, _to_minutes

logger = logging.getLogger(__name__)


def build_cross_board_overlap_matrix(
    scenario_id: int,
) -> dict[tuple[str, str], int]:
    """Build a student overlap matrix across ALL courses in the scenario.

    Returns {(course_a, course_b): shared_student_count} where
    course_a < course_b lexicographically.
    """
    course_students: dict[str, set[int]] = defaultdict(set)
    for demand in load_scenario_course_demands(scenario_id):
        if demand.course_key:
            course_students[demand.course_key].add(demand.student_id)

    overlap: dict[tuple[str, str], int] = {}
    codes = sorted(course_students.keys())
    for i, ca in enumerate(codes):
        sa = course_students[ca]
        for cb in codes[i + 1 :]:
            shared = len(sa & course_students[cb])
            if shared > 0:
                overlap[(ca, cb)] = shared

    logger.info(
        "Cross-board overlap matrix: %d courses, %d non-zero pairs",
        len(codes),
        len(overlap),
    )
    return overlap


def _shared_count(overlap: dict[tuple[str, str], int], a: str, b: str) -> int:
    key = (min(a, b), max(a, b))
    return overlap.get(key, 0)


def _not_run_when_model_too_large(fn):
    """A cross-board model past ``TIMETABLE_CPSAT_MAX_MODEL_ELEMENTS`` is not
    solved: the polisher answers "no improvement" and the board stays as the
    searches left it. On 2026-10-12 a 47-section polish model (119,540 penalty
    terms) peaked at 2.6 GB in its 60 s solve, five times the production host,
    and found nothing better. See ``core.services.cpsat_resources``."""

    @functools.wraps(fn)
    def inner(*args, **kwargs):
        try:
            return fn(*args, **kwargs)
        except ModelTooLarge as exc:
            logger.warning("CP-SAT polisher not run: %s", exc)
            return None

    return inner


def _has_legal_option(
    availability: InstructorAvailability,
    ids: tuple[int, ...],
    sec: SectionState,
    get_options,
    scenario_obj,
    slot_config: list[dict],
    lab_slot_config: list[dict],
) -> bool:
    """Every meeting of a ruled section has an option on the polisher's grid its
    teacher may teach OTHER THAN ITS CURRENT SLOT (an English section: some bundle
    he may teach other than its current one). Design H6 / fix plan D-F: a section
    whose only legal cell is the one it sits in cannot move legally anyway, and a
    one-cell domain lets any other hard constraint on that cell (a pre-existing
    clash, all-different-days) make the whole model infeasible."""
    policy = get_course_meeting_policy(sec.course_code)
    if policy:
        current = sorted((m.day, m.start_min, m.end_min) for m in sec.meetings)
        return any(
            not option_blocked(availability, ids, bundle)
            and sorted(option_meetings(bundle)) != current
            for bundle in meeting_options_for_policy(
                policy,
                blocked_slots=scenario_obj.blocked_slots or [],
                slots=slot_config + lab_slot_config,
            )
        )
    return all(
        any(
            (opt[0], opt[6], opt[7]) != (meeting.day, meeting.start_min, meeting.end_min)
            and not meetings_blocked(availability, ids, [(opt[0], opt[6], opt[7])])
            for opt in get_options(meeting.end_min - meeting.start_min)
        )
        for meeting in sec.meetings
    )


@_not_run_when_model_too_large
def polish_scenario_with_cpsat(
    scenario_id: int,
    current_sections: list[SectionState],
    student_profiles: dict[str, StudentProfile],
    course_rigidity: dict[str, float],
    current_eval: TimetableEvaluationResult,
    time_limit_seconds: float = 60.0,
    hotspot_only: bool = False,
    stage_telemetry: dict[str, dict[str, int]] | None = None,
    locked_section_ids: set[str] | None = None,
    section_instructor_ids: dict[str, frozenset[int]] | None = None,
    course_tiers: dict[str, str] | None = None,
    *,
    instructor_availability: InstructorAvailability = EMPTY_AVAILABILITY,
) -> dict | None:
    """Run a global CP-SAT pass as a polisher on the current best timetable.

    ``instructor_availability`` (``TIMETABLE_INSTRUCTOR_AVAILABILITY``): a meeting
    of a section whose charged teacher has a rule may stay where it is or move
    only to a cell he may teach (an English section: a whole bundle he may
    teach). A ruled section with a meeting that has no option on the grid he
    may teach is held fixed, like a locked one, and the rest of the board is
    polished.

    Parameters
    ----------
    scenario_id : int
        Scenario PK.
    current_sections : list[SectionState]
        Current best timetable sections (with meetings, pattern info).
    student_profiles : dict[str, StudentProfile]
        Student assignment profiles.
    course_rigidity : dict[str, float]
        Per-course rigidity.
    current_eval : TimetableEvaluationResult
        Current evaluation result (used for hotspot filtering).
    time_limit_seconds : float
        CP-SAT solver time budget.
    hotspot_only : bool
        If True, only include hotspot courses + their overlap partners.
        Much faster for large scenarios.

    Returns
    -------
    TimetableEvaluationResult or None
        Improved result if CP-SAT found a strictly better solution
        (verified by full evaluator). None if no improvement.
    """
    scenario = DeliveryBoard.objects.filter(scenario_id=scenario_id).first()
    if not scenario:
        return None
    scenario_obj = scenario.scenario

    # Placement path: online-only windows are columns, not options.
    slot_config = placeable_slots(scenario_obj.slot_config or DEFAULT_SLOTS)
    lab_slot_config = placeable_slots(scenario_obj.lab_slot_config or DEFAULT_LAB_SLOTS)

    # Build cross-board overlap matrix
    overlap = build_cross_board_overlap_matrix(scenario_id)

    # Determine which sections to include in the model. Locked sections
    # remain fixed; otherwise the verified score could assume a move that
    # persistence later refuses to write.
    # This stage has campus slot domains. Keep remote sessions at their given
    # times until a modality-aware domain is supplied; never reclassify a remote
    # session simply to reduce the overlap proxy.
    locked = (locked_section_ids or set()) | {
        section.section_id
        for section in current_sections
        if section.is_online or getattr(section, "delivery_is_online", False)
    }
    if hotspot_only:
        hotspot_set = set(current_eval.hotspot_courses[:10])
        # Add overlap partners
        for code in list(hotspot_set):
            for (ca, cb), count in overlap.items():
                if ca == code and count >= 3:
                    hotspot_set.add(cb)
                elif cb == code and count >= 3:
                    hotspot_set.add(ca)
        sections_to_polish = [
            s
            for s in current_sections
            if s.course_code in hotspot_set and s.section_id not in locked
        ]
        fixed_sections = [
            s
            for s in current_sections
            if s.course_code not in hotspot_set or s.section_id in locked
        ]
    else:
        sections_to_polish = [s for s in current_sections if s.section_id not in locked]
        fixed_sections = [s for s in current_sections if s.section_id in locked]

    if not sections_to_polish:
        logger.info("CP-SAT polisher: no sections to polish")
        return None

    logger.info(
        "CP-SAT polisher: %d sections to optimise, %d fixed, time_limit=%.0fs",
        len(sections_to_polish),
        len(fixed_sections),
        time_limit_seconds,
    )

    # Build valid slot options per duration. Blocked cells are excluded by
    # construction (same raw (day,start) semantics as the greedy enumerator);
    # slot_idx stays the original enumerate index so the soft objective is
    # unchanged.
    from core.services.timetable_validation import blocked_slot_keys

    blocked_set = blocked_slot_keys(scenario_obj.blocked_slots)
    slots_75: list[tuple] = []
    slots_lab: list[tuple] = []
    for day_idx, day in enumerate(WEEKDAYS):
        for s_idx, s in enumerate(slot_config):
            if (day, s["start"]) in blocked_set:
                continue
            mask = _time_mask(day, s["start"], s["end"])
            start_min = _to_minutes(s["start"])
            end_min = _to_minutes(s["end"])
            slots_75.append((day_idx, s_idx, day, s["start"], s["end"], mask, start_min, end_min))

        for s_idx, s in enumerate(lab_slot_config):
            if (day, s["start"]) in blocked_set:
                continue
            mask = _time_mask(day, s["start"], s["end"])
            start_min = _to_minutes(s["start"])
            end_min = _to_minutes(s["end"])
            slots_lab.append((day_idx, s_idx, day, s["start"], s["end"], mask, start_min, end_min))

    def get_options(duration: int):
        # A custom grid can contain several durations. Polishing must preserve
        # contact time rather than substitute a longer or shorter session.
        slots = slots_75 if duration <= 75 else slots_lab
        return [opt for opt in slots if opt[7] - opt[6] == duration]

    # Teaching-time rules (H6): a ruled section with a meeting that has no option
    # on the grid its teacher may teach other than its current slot is held fixed
    # (as a locked section is) instead of being polished, so a forbidden meeting
    # can never empty a domain, nor a one-cell domain meet another hard
    # constraint, and abort the pass; it could not move legally anyway. The others
    # are polished with their forbidden cells closed below (the current slot
    # stays allowed, so an existing violation may stay, never grow).
    av_ids: dict[str, tuple[int, ...]] = {}
    if instructor_availability and section_instructor_ids:
        polishable: list[SectionState] = []
        for sec in sections_to_polish:
            ids = rule_ids(instructor_availability, section_instructor_ids.get(sec.section_id, ()))
            if ids and not _has_legal_option(
                instructor_availability,
                ids,
                sec,
                get_options,
                scenario_obj,
                slot_config,
                lab_slot_config,
            ):
                fixed_sections.append(sec)
                continue
            if ids:
                av_ids[sec.section_id] = ids
            polishable.append(sec)
        sections_to_polish = polishable
        if not sections_to_polish:
            logger.info("CP-SAT polisher: no sections to polish under the teaching-time rules")
            return None

    # ── Build CP-SAT model ───────────────────────────────────────
    model = BudgetedCpModel()

    # Compute meeting durations for each section
    sec_durations: list[list[int]] = []
    for sec in sections_to_polish:
        durations = [m.end_min - m.start_min for m in sec.meetings]
        sec_durations.append(durations)

    # Boolean vars: assign[sec_idx][meeting_idx][option_idx]
    assign: list[list[list]] = []
    sec_options: list[list[list[tuple]]] = []

    for i, _sec in enumerate(sections_to_polish):
        sec_assign = []
        sec_opts = []
        policy = get_course_meeting_policy(_sec.course_code)
        bundles = (
            meeting_options_for_policy(
                policy,
                blocked_slots=scenario_obj.blocked_slots or [],
                slots=slot_config + lab_slot_config,
            )
            if policy
            else []
        )
        if policy and not policy.accepts(_sec.meetings):
            raise ValueError("English polish requires a valid complete section pattern")
        for m_idx, duration in enumerate(sec_durations[i]):
            if policy:
                day = WEEKDAYS[_sec.meetings[m_idx].day]
                options = []
                for b_idx, bundle in enumerate(bundles):
                    meeting = next(m for m in bundle if m["day"] == day)
                    options.append(
                        (
                            _sec.meetings[m_idx].day,
                            b_idx,
                            day,
                            meeting["start"],
                            meeting["end"],
                            _time_mask(day, meeting["start"], meeting["end"]),
                            _to_minutes(meeting["start"]),
                            _to_minutes(meeting["end"]),
                        )
                    )
            else:
                options = get_options(duration)
            if not options:
                # A fully-blocked grid for this duration leaves no feasible
                # slot — abort the polish (keep the current timetable) rather
                # than build an unsatisfiable model.
                logger.warning("CP-SAT polisher: empty domain for duration %d; skipping", duration)
                return None
            m_assign = []
            for o_idx, _opt in enumerate(options):
                var = model.new_bool_var(f"a_{i}_{m_idx}_{o_idx}")
                m_assign.append(var)
            sec_assign.append(m_assign)
            sec_opts.append(list(options))

            # Exactly one option per meeting
            model.add_exactly_one(m_assign)

        if policy:
            # One bundle decision controls all four days; mixed AM/PM is illegal.
            for m_idx in range(1, len(sec_assign)):
                for o_idx in range(len(bundles)):
                    model.add(sec_assign[m_idx][o_idx] == sec_assign[0][o_idx])

        assign.append(sec_assign)
        sec_options.append(sec_opts)

    # ── Hard: all-different days per section ──────────────────────
    for i, _sec in enumerate(sections_to_polish):
        if len(sec_durations[i]) <= 1:
            continue
        for m_a in range(len(sec_durations[i])):
            for m_b in range(m_a + 1, len(sec_durations[i])):
                opts_a = sec_options[i][m_a]
                opts_b = sec_options[i][m_b]
                for oa, opt_a in enumerate(opts_a):
                    for ob, opt_b in enumerate(opts_b):
                        if opt_a[0] == opt_b[0]:  # same day_idx
                            model.add(assign[i][m_a][oa] + assign[i][m_b][ob] <= 1)

    # ── Hard: no same-course section overlap ─────────────────────
    course_groups: dict[str, list[int]] = defaultdict(list)
    for i, sec in enumerate(sections_to_polish):
        course_groups[sec.course_code].append(i)

    for _code, indices in course_groups.items():
        if get_course_meeting_policy(_code):
            continue
        if len(indices) < 2:
            continue
        for ia in range(len(indices)):
            for ib in range(ia + 1, len(indices)):
                i_a = indices[ia]
                i_b = indices[ib]
                if may_meet(sections_to_polish[i_a].section_id, sections_to_polish[i_b].section_id):
                    continue  # two teachers (same-time rule in force)
                for m_a in range(len(sec_durations[i_a])):
                    for m_b in range(len(sec_durations[i_b])):
                        opts_a = sec_options[i_a][m_a]
                        opts_b = sec_options[i_b][m_b]
                        for oa, opt_a in enumerate(opts_a):
                            for ob, opt_b in enumerate(opts_b):
                                if opt_a[0] == opt_b[0] and opt_a[5] & opt_b[5]:
                                    model.add(assign[i_a][m_a][oa] + assign[i_b][m_b][ob] <= 1)

    # ── Hard: a movable section must not overlap a SAME-COURSE fixed section.
    # Fixed sections (locked, and non-hotspot in hotspot mode) get no decision
    # vars, so the same-course hard loop above can't see them. The cross-course
    # fixed-overlap term below is only SOFT — without this a movable sibling
    # could legally land on a locked section's exact slot when their recorded
    # student overlap is zero. Hard-separate them, matching greedy + the solver.
    for fixed_sec in fixed_sections:
        if get_course_meeting_policy(fixed_sec.course_code):
            continue
        for i_a, sec_a in enumerate(sections_to_polish):
            if sec_a.course_code != fixed_sec.course_code:
                continue
            if may_meet(sec_a.section_id, fixed_sec.section_id):
                continue  # two teachers (same-time rule in force)
            for m_a in range(len(sec_durations[i_a])):
                opts_a = sec_options[i_a][m_a]
                for fixed_meeting in fixed_sec.meetings:
                    for oa, opt_a in enumerate(opts_a):
                        # Explicit (day, start, end) interval — NOT masks. opt_a[5]
                        # is a week-level mask (day baked in) while fixed_meeting.mask
                        # is day-independent, so AND-ing them was inert on every
                        # non-SUN day (the movable-vs-movable pair above is fine —
                        # both operands are opt[5]). opt_a[6]/[7] are start/end min.
                        if (
                            opt_a[0] == fixed_meeting.day
                            and opt_a[6] < fixed_meeting.end_min
                            and fixed_meeting.start_min < opt_a[7]
                        ):
                            model.add(assign[i_a][m_a][oa] == 0)

    # ── Hard: instructor daily-session cap (lectures + labs) ─────
    # An instructor may hold at most ``cap`` sessions per day. Movable sections
    # contribute decision vars; fixed/locked sections (no vars) contribute a
    # constant baseline that is subtracted from the bound — exactly like the
    # same-course fixed-separation above. A day already saturated by fixed
    # sessions forces the movable vars to 0 (keeps the model feasible vs UNSAT).
    if section_instructor_ids and is_instructor_daily_cap_enabled():
        _cap = get_instructor_daily_cap()
        _sec_instrs = [
            section_instructor_ids.get(sec.section_id, frozenset()) for sec in sections_to_polish
        ]
        movable_vars: dict[tuple[int, int], list] = defaultdict(list)
        for i, instrs in enumerate(_sec_instrs):
            if not instrs:
                continue
            for m_idx in range(len(sec_durations[i])):
                for o_idx, opt in enumerate(sec_options[i][m_idx]):
                    day_idx = opt[0]
                    for iid in instrs:
                        movable_vars[(iid, day_idx)].append(assign[i][m_idx][o_idx])
        fixed_day_counts: dict[tuple[int, int], int] = defaultdict(int)
        for fixed_sec in fixed_sections:
            f_instrs = section_instructor_ids.get(fixed_sec.section_id, frozenset())
            if not f_instrs:
                continue
            for fm in fixed_sec.meetings:
                for iid in f_instrs:
                    fixed_day_counts[(iid, fm.day)] += 1
        for (iid, day_idx), var_list in movable_vars.items():
            remaining = _cap - fixed_day_counts.get((iid, day_idx), 0)
            if remaining <= 0:
                for v in var_list:
                    model.add(v == 0)
            else:
                model.add(sum(var_list) <= remaining)

    # ── Hard: instructor clash — no two overlapping sessions per instructor ─
    # An instructor can't teach two sections whose times OVERLAP (interval, via
    # the time bitmask opt[5] — same mechanism the same-course constraint above
    # uses), not merely share a start minute. Two movable options of one
    # instructor that overlap on the same day are mutually exclusive; a movable
    # option overlapping one of that instructor's fixed/locked sessions is forced
    # to 0. Same-section option pairs are skipped — the all-different-days
    # constraint already keeps a section's own meetings apart.
    if section_instructor_ids and is_instructor_clash_enabled():
        clash_instrs = [
            section_instructor_ids.get(sec.section_id, frozenset()) for sec in sections_to_polish
        ]
        # Compare in explicit (day_idx, start_min, end_min) — NOT masks. The
        # movable option's mask (opt[5]) is a week-level mask (day baked in via
        # _time_mask) while a fixed meeting's mask is day-independent
        # (SectionMeeting.mask = start_min//slot), so AND-ing them is 0 on every
        # non-SUN day. opt[6]/opt[7] are the option's start/end minutes; day_idx
        # gates the comparison so time-of-day minutes are compared within a day.
        # instructor -> [(var, day_idx, start_min, end_min, section_idx)] movable
        movable_by_instr: dict[object, list[tuple]] = defaultdict(list)
        for i, instrs in enumerate(clash_instrs):
            if not instrs:
                continue
            for m_idx in range(len(sec_durations[i])):
                for o_idx, opt in enumerate(sec_options[i][m_idx]):
                    entry = (assign[i][m_idx][o_idx], opt[0], opt[6], opt[7], i)
                    for iid in instrs:
                        movable_by_instr[iid].append(entry)
        # instructor -> [(day_idx, start_min, end_min)] fixed/locked sessions
        fixed_by_instr: dict[object, list[tuple[int, int, int]]] = defaultdict(list)
        for fixed_sec in fixed_sections:
            for iid in section_instructor_ids.get(fixed_sec.section_id, frozenset()):
                for fm in fixed_sec.meetings:
                    fixed_by_instr[iid].append((fm.day, fm.start_min, fm.end_min))
        for iid, opts in movable_by_instr.items():
            for a in range(len(opts)):
                var_a, day_a, s_a, e_a, sec_a = opts[a]
                for b in range(a + 1, len(opts)):
                    var_b, day_b, s_b, e_b, sec_b = opts[b]
                    if sec_a != sec_b and day_a == day_b and s_a < e_b and s_b < e_a:
                        model.add(var_a + var_b <= 1)
            for f_day, f_s, f_e in fixed_by_instr.get(iid, ()):
                for var_a, day_a, s_a, e_a, _sec_a in opts:
                    if day_a == f_day and s_a < f_e and f_s < e_a:
                        model.add(var_a == 0)

    # ── Hard: teaching-time rules (never INTO a cell the teacher may not teach) ─
    # Its own block, not under the clash flag. Each meeting keeps its current
    # slot; every other option its teacher may not teach is closed. An English
    # section's meetings are linked to one bundle above, so closing a meeting
    # closes that whole bundle.
    for i, sec in enumerate(sections_to_polish):
        ids = av_ids.get(sec.section_id)
        if not ids:
            continue
        for m_idx, opts in enumerate(sec_options[i]):
            meeting = sec.meetings[m_idx]
            current_cell = (meeting.day, meeting.start_min, meeting.end_min)
            for o_idx, opt in enumerate(opts):
                cell = (opt[0], opt[6], opt[7])
                if cell != current_cell and meetings_blocked(instructor_availability, ids, [cell]):
                    model.add(assign[i][m_idx][o_idx] == 0)

    # ── Soft: cross-course student overlap penalty ───────────────
    penalties = []
    for i_a in range(len(sections_to_polish)):
        code_a = sections_to_polish[i_a].course_code
        for i_b in range(i_a + 1, len(sections_to_polish)):
            code_b = sections_to_polish[i_b].course_code
            if code_a == code_b:
                continue
            shared = _shared_count(overlap, code_a, code_b)
            if shared == 0:
                continue
            weight = shared * 5
            for m_a in range(len(sec_durations[i_a])):
                for m_b in range(len(sec_durations[i_b])):
                    opts_a = sec_options[i_a][m_a]
                    opts_b = sec_options[i_b][m_b]
                    for oa, opt_a in enumerate(opts_a):
                        for ob, opt_b in enumerate(opts_b):
                            if opt_a[0] == opt_b[0] and opt_a[5] & opt_b[5]:
                                penalties.append(
                                    (assign[i_a][m_a][oa], assign[i_b][m_b][ob], weight)
                                )

    # Also penalise overlap with FIXED sections (if hotspot_only mode)
    for fixed_sec in fixed_sections:
        for i_a in range(len(sections_to_polish)):
            code_a = sections_to_polish[i_a].course_code
            shared = _shared_count(overlap, code_a, fixed_sec.course_code)
            if shared == 0:
                continue
            weight = shared * 5
            for m_a in range(len(sec_durations[i_a])):
                opts_a = sec_options[i_a][m_a]
                for fixed_meeting in fixed_sec.meetings:
                    for oa, opt_a in enumerate(opts_a):
                        if (
                            opt_a[0] == fixed_meeting.day
                            and opt_a[6] < fixed_meeting.end_min
                            and fixed_meeting.start_min < opt_a[7]
                        ):
                            penalties.append((assign[i_a][m_a][oa], None, weight))

    # Build penalty objective
    penalty_vars = []
    for var_a, var_b, weight in penalties:
        if var_b is not None:
            p = model.new_bool_var(f"p_{len(penalty_vars)}")
            model.add(var_a + var_b - 1 <= p)
            penalty_vars.append((p, weight))
        else:
            # Fixed section overlap — penalty if var_a is 1
            penalty_vars.append((var_a, weight))

    if penalty_vars:
        model.minimize(sum(var * w for var, w in penalty_vars))

    # ── Warm-start hints from current placements ─────────────────
    # Tell the solver where each section currently sits. This gives it
    # a feasible starting point, so even if it times out it can return
    # a solution at least as good as the current one.
    hints_set = 0
    for i, sec in enumerate(sections_to_polish):
        for m_idx, meeting in enumerate(sec.meetings):
            opts = sec_options[i][m_idx]
            for o_idx, opt in enumerate(opts):
                if opt[0] == meeting.day and opt[6] == meeting.start_min:
                    model.add_hint(assign[i][m_idx][o_idx], 1)
                    hints_set += 1
                    break

    logger.info(
        "CP-SAT model: %d sections, %d penalty terms, %d hints, solving...",
        len(sections_to_polish),
        len(penalty_vars),
        hints_set,
    )

    # ── Solve ────────────────────────────────────────────────────
    solver = cp_model.CpSolver()
    solver.parameters.max_time_in_seconds = time_limit_seconds
    solver.parameters.num_workers = cpsat_workers()
    solver.parameters.random_seed = seed_for("classic:cpsat-polish")
    det_limit = deterministic_limit(
        solver, time_limit_seconds, "TIMETABLE_CPSAT_POLISH_DETERMINISTIC_PER_SECOND"
    )

    # PR6 commit 5 — stage-boundary timing. Guardrail: iterations==1 means
    # the polisher was actually invoked (solver.solve() reached), not
    # merely enabled by config. All early returns above this fence leave
    # cpsat telemetry at zero (short-circuit semantics per DoR §3).
    _telemetry_on = stage_telemetry is not None and is_stage_telemetry_enabled()
    _cpsat_t0 = time.perf_counter() if _telemetry_on else 0.0
    status = solver.solve(model)
    record_cpsat_stop(
        "cpsat_polish", status, solver, wall_limit=time_limit_seconds, det_limit=det_limit
    )
    if _telemetry_on:
        record_stage_ms(stage_telemetry, "cpsat", int((time.perf_counter() - _cpsat_t0) * 1000))
        record_stage_iterations(stage_telemetry, "cpsat", 1)
    status_name = solver.status_name(status)

    if status not in (cp_model.OPTIMAL, cp_model.FEASIBLE):
        logger.info("CP-SAT polisher: %s — no solution found", status_name)
        return None

    logger.info(
        "CP-SAT polisher: %s, objective=%d, wall_time=%.1fs",
        status_name,
        int(solver.objective_value),
        solver.wall_time,
    )

    # ── Extract solution → SectionState list ─────────────────────
    improved_sections: list[SectionState] = []

    for i, sec in enumerate(sections_to_polish):
        new_meetings: list[SectionMeeting] = []
        for m_idx in range(len(sec_durations[i])):
            opts = sec_options[i][m_idx]
            for o_idx, opt in enumerate(opts):
                if solver.value(assign[i][m_idx][o_idx]):
                    new_meetings.append(
                        SectionMeeting(
                            day=opt[0],
                            start_min=opt[6],
                            end_min=opt[7],
                        )
                    )
                    break

        policy = get_course_meeting_policy(sec.course_code)
        permitted = policy.pattern_for(new_meetings) if policy else None
        if policy and permitted is None:
            raise ValueError("CP-SAT returned an invalid English weekly pattern")
        improved_sections.append(
            SectionState(
                section_id=sec.section_id,
                course_code=sec.course_code,
                meetings=new_meetings,
                max_capacity=sec.max_capacity,
                reserve_capacity=sec.reserve_capacity,
                room_type_required=sec.room_type_required,
                demand_capacity=sec.demand_capacity,
                assigned_room_id=sec.assigned_room_id,
                pattern_family=sec.pattern_family,
                pattern_id=permitted.pattern_id if permitted else sec.pattern_id,
                # Carry the online marker through, or the polished board would be
                # rescored as if every online session were on campus.
                is_online=sec.is_online,
                delivery_is_online=sec.delivery_is_online,
                uses_shared_room=sec.uses_shared_room,
                # Likewise the programme mark, or the polished board would be
                # rescored as if no section were marked, and the department.
                preferred_programme=sec.preferred_programme,
                home=sec.home,
            )
        )

    # Add fixed sections back
    all_sections = improved_sections + fixed_sections

    # Section day-run reject (flag-gated, whole pass like the same-course check
    # below): the polished board must not leave a three-meeting section newly on
    # three consecutive days. A run the section already had may stay. Checked
    # before the expensive full evaluation.
    if is_section_day_spread_enabled() and move_introduces_day_run(
        {s.section_id: s for s in all_sections},
        {s.section_id: s.meetings for s in current_sections},
    ):
        logger.info("CP-SAT polisher rejected: a section newly sits on three consecutive days")
        return None

    # ── Build decision trace for changed sections ────────────────────
    decision_trace = {}
    if is_stage_trace_enabled():

        def minutes_to_hhmm(minutes: int) -> str:
            """Convert minutes to HH:MM format."""
            hours = minutes // 60
            mins = minutes % 60
            return f"{hours:02d}:{mins:02d}"

        # Compare original vs improved sections to find changes
        for i, original_sec in enumerate(sections_to_polish):
            improved_sec = improved_sections[i]

            # Compare signatures: (day, start_min, end_min) per meeting
            original_signature = tuple(
                (meeting.day, meeting.start_min, meeting.end_min)
                for meeting in original_sec.meetings
            )
            improved_signature = tuple(
                (meeting.day, meeting.start_min, meeting.end_min)
                for meeting in improved_sec.meetings
            )

            if original_signature != improved_signature:
                # Find first changed meeting
                first_changed_idx = next(
                    idx
                    for idx, (orig, new) in enumerate(
                        zip(original_signature, improved_signature, strict=False)
                    )
                    if orig != new
                )

                orig_meeting = original_sec.meetings[first_changed_idx]
                new_meeting = improved_sec.meetings[first_changed_idx]

                # Strip the course_code prefix from section_id ("CS101_S1" → "S1")
                # so section_code matches the "{course}|{label}" convention used
                # by the greedy / SA / chain / rooming traces.
                section_label = original_sec.section_id
                prefix = f"{original_sec.course_code}_"
                if section_label.startswith(prefix):
                    section_label = section_label[len(prefix) :]
                section_code = f"{original_sec.course_code}|{section_label}"

                orig_day_name = WEEKDAYS[orig_meeting.day]
                new_day_name = WEEKDAYS[new_meeting.day]

                trace_entry = DecisionTrace(
                    section_code=section_code,
                    course_code=original_sec.course_code,
                    chosen_day=new_day_name,
                    chosen_start_time=minutes_to_hhmm(new_meeting.start_min),
                    chosen_end_time=minutes_to_hhmm(new_meeting.end_min),
                    chosen_room="",
                    alternatives=(),
                    stage_origin="cpsat",
                    stage_context={
                        "code": CPSAT_IMPROVED,
                        "previous_slot": f"{orig_day_name} {minutes_to_hhmm(orig_meeting.start_min)}-{minutes_to_hhmm(orig_meeting.end_min)}",
                        "new_slot": f"{new_day_name} {minutes_to_hhmm(new_meeting.start_min)}-{minutes_to_hhmm(new_meeting.end_min)}",
                    },
                )
                decision_trace[section_code] = trace_entry.to_dict()

    # ── Verify with full evaluator ───────────────────────────────
    # CRITICAL: The CP-SAT objective is a PROXY (weighted overlap
    # penalties). It doesn't model the full student assignment with
    # capacity limits, reserve logic, and gap calculations. We must
    # verify any "improvement" with the real evaluator before accepting.
    polished_eval = evaluate_generated_timetable_candidate(
        candidate_id="cpsat_polish",
        generated_sections=all_sections,
        student_profiles=student_profiles,
        course_rigidity=course_rigidity,
        section_instructor_ids=section_instructor_ids,
        course_tiers=course_tiers,
    )

    # Hard-reject if the CP-SAT result violates the same-course
    # instructor-clash rule — two sections of the same course whose times
    # overlap (interval overlap, not just identical start) are never valid
    # regardless of score.
    polished_sections_by_id = {s.section_id: s for s in all_sections}
    from core.services.timetable_constraints import has_same_course_overlap

    if has_same_course_overlap(polished_sections_by_id):
        logger.info("CP-SAT polisher rejected: same-course instructor clash in polished result")
        return None

    if evaluation_is_better(polished_eval, current_eval):
        logger.info(
            "CP-SAT polisher IMPROVED: %s -> %s",
            current_eval.lexicographic_score,
            polished_eval.lexicographic_score,
        )
        return {
            "eval": polished_eval,
            "improved_sections": improved_sections,
            "decision_trace": decision_trace,
        }
    else:
        logger.info(
            "CP-SAT polisher: no improvement (current %s, polished %s)",
            current_eval.lexicographic_score,
            polished_eval.lexicographic_score,
        )
        return None
