"""
core/services/timetable_load_balanced.py
Load-balanced timetable placement using iterative redistribution.

Unlike compact (minimize gaps) or optimal (minimize total idle), this
algorithm minimizes the MAXIMUM daily course load weighted by real student
overlap.

Algorithm:
  Phase 1: Greedy build (same as compact — gets a feasible solution)
  Phase 2: Iterative rebalancing
    - Find the day with the highest overlap-weighted meeting load
    - Move one meeting from the heaviest day to the lightest day
    - Only accept moves that don't violate hard constraints
      (same-course overlap or shared >= HARD_OVERLAP_THRESHOLD)
    - Repeat until max_daily_load can't be reduced further
  Phase 3: Gap minimization within the balanced constraint
"""

from __future__ import annotations

import random
import time
from collections import defaultdict

from django.conf import settings
from django.db import transaction

from core.models import (
    DeliveryBoard,
    SectionPlacement,
    TermSection,
    TermSectionMeeting,
)
from core.services.course_identity import course_display_code
from core.services.section_source_tags import AUTO_SECTION_SOURCE_TAG
from core.services.timetable_autoplace import (
    DEFAULT_LAB_SLOTS,
    DEFAULT_SLOTS,
    WEEKDAYS,
    _board_seed_scope,
    _time_mask,
    placeable_slots,
)
from core.services.timetable_board_persistence import (
    external_shared_section_ids,
    locked_physical_section_ids,
)
from core.services.timetable_course_policy import get_course_meeting_policy
from core.services.timetable_flags import is_section_day_spread_enabled
from core.services.timetable_instructor_availability import (
    availability_for,
    online_exempt_sections,
    prune_relocate_domains,
)
from core.services.timetable_local_search import (
    _apply_move,
    _capture_persist_guard,
    _check_hard_constraints,
    _course_identity,
    _generate_relocate_move,
    _instructor_quality,
    _original_schedule,
    _persist_guard_rejections,
    _policy_bundles,
    _reject_external_shared_candidate,
    _section_is_day_run,
    _serializable_sections,
    _undo_move,
)
from core.services.timetable_online import OnlineCourseLookup, normalise_course_code
from core.services.timetable_online_windows import (
    active_online_windows,
    online_window_relocate_domain,
)
from core.services.timetable_optimisation_policy import (
    instructor_schedule_regressions,
    is_instructor_priority_enabled,
)
from core.services.timetable_pr4_instructor import build_section_instructor_ids
from core.services.timetable_run_seed import seed_for
from core.services.timetable_same_course import (
    has_same_course_overlap as same_course_windows_overlap,
)
from core.services.timetable_same_course import (
    make_meeting_window,
    same_course_section_spread_penalty,
)
from core.services.timetable_work_budget import WorkBudget


def _to_min(t: str) -> int:
    h, m = t.split(":")
    return int(h) * 60 + int(m)


def _same_course_windows_by_course(schedule: dict[int, list[dict]], sections: list[dict]) -> dict:
    by_course = defaultdict(list)
    for idx, meetings in schedule.items():
        sec = sections[idx]
        code = _course_identity(sec)
        label = sec.get("label", str(idx))
        by_course[code].append(
            [make_meeting_window(code, m["day"], m["start"], m["end"], label) for m in meetings]
        )
    return by_course


def _same_course_spread_cost(schedule: dict[int, list[dict]], sections: list[dict]) -> int:
    return same_course_section_spread_penalty(_same_course_windows_by_course(schedule, sections))


def _has_same_course_overlap(schedule: dict[int, list[dict]], sections: list[dict]) -> bool:
    return any(
        same_course_windows_overlap([meeting for section in meetings for meeting in section])
        for meetings in _same_course_windows_by_course(schedule, sections).values()
    )


def _build_schedule_from_db(
    board_id: int, slot_config: list[dict], lab_slot_config: list[dict] | None = None
) -> tuple:
    """Load current placements into an in-memory schedule structure."""
    lab_slots = placeable_slots(lab_slot_config or DEFAULT_LAB_SLOTS)
    placements = list(
        SectionPlacement.objects.filter(board_id=board_id)
        .select_related("term_section")
        .order_by("term_section__course_code", "term_section__section", "day")
    )

    board = DeliveryBoard.objects.select_related("scenario").get(id=board_id)
    online_codes = OnlineCourseLookup().codes_for_board(board)

    def _to_min(t: str) -> int:
        h, m = t.split(":")
        return int(h) * 60 + int(m)

    sections = []
    schedule: dict[int, list[dict]] = {}
    sec_map: dict[tuple[str, str], int] = {}

    protected_sections = locked_physical_section_ids(board.scenario_id)
    for p in placements:
        key = (p.term_section.course_key or p.term_section.course_code, p.term_section.section)
        if key not in sec_map:
            idx = len(sections)
            sec_map[key] = idx
            sec_label = p.term_section.section
            sec_num = (
                int(sec_label[1:]) if sec_label.startswith("S") and sec_label[1:].isdigit() else 1
            )
            sections.append(
                {
                    "code": course_display_code(
                        p.term_section.course_key,
                        p.term_section.course_code,
                        p.term_section.course_number,
                    ),
                    "course_key": p.term_section.course_key or p.term_section.course_code,
                    "sec_num": sec_num,
                    "label": sec_label,
                    "term_section_id": p.term_section_id,
                    "is_online": normalise_course_code(p.term_section.course_code) in online_codes,
                    "is_locked": False,
                    "meeting_policy": get_course_meeting_policy(
                        p.term_section.course_code,
                        p.term_section.course_key,
                        p.term_section.course_number,
                    ),
                }
            )
            schedule[idx] = []

        idx = sec_map[key]
        if p.is_locked or p.term_section_id in protected_sections:
            sections[idx]["is_locked"] = True
        # Find slot_idx: check lecture slots, then lab slots
        slot_idx = 0
        duration = _to_min(p.end_time) - _to_min(p.start_time)
        if duration <= 75:
            for si, s in enumerate(slot_config):
                if s["start"] == p.start_time:
                    slot_idx = si
                    break
        else:
            for si, s in enumerate(lab_slots):
                if s["start"] == p.start_time:
                    slot_idx = si
                    break

        schedule[idx].append(
            {
                "day": p.day,
                "slot_idx": slot_idx,
                "start": p.start_time,
                "end": p.end_time,
                "mask": _time_mask(p.day, p.start_time, p.end_time),
                "placement_id": p.id,
            }
        )

    resolved = build_section_instructor_ids(board.scenario)
    for section in sections:
        section["instructor_ids"] = resolved.get(
            f"{section['course_key']}|{section['label']}", set()
        )
    return sections, schedule, online_codes


def _daily_load(
    schedule: dict, sections: list, online_codes: set, overlap_matrix: dict | None = None
) -> dict[str, int]:
    """Count overlap-weighted campus courses per day."""
    from core.services.timetable_overlap import course_overlap_load as _col

    day_count: dict[str, int] = {d: 0 for d in WEEKDAYS}
    for i, meetings in schedule.items():
        sec = sections[i]
        if normalise_course_code(sec["code"]) in online_codes:
            continue
        load_w = max(1, _col(overlap_matrix, _course_identity(sec))) if overlap_matrix else 1
        for m in meetings:
            day_count[m["day"]] += load_w
    return day_count


def _compute_balance_score(
    schedule: dict, sections: list, online_codes: set, overlap_matrix: dict | None = None
) -> float:
    """Lower is better. Penalizes uneven daily loads + gaps."""
    loads = _daily_load(schedule, sections, online_codes, overlap_matrix)
    values = [v for v in loads.values() if v > 0]
    if not values:
        return 0.0

    max_load = max(values)
    min_load = min(values)
    imbalance = (max_load - min_load) * 100  # heavy penalty for imbalance

    # Secondary: overlap-weighted gap cost (same pattern as local search)
    from core.services.timetable_overlap import shared_student_count as _ssc

    course_day_times: dict[str, dict[str, list[tuple]]] = defaultdict(lambda: defaultdict(list))
    for i, meetings in schedule.items():
        sec = sections[i]
        if normalise_course_code(sec["code"]) in online_codes:
            continue
        for m in meetings:
            course_day_times[_course_identity(sec)][m["day"]].append(
                (_to_min(m["start"]), _to_min(m["end"]))
            )

    gap_total = 0.0
    codes = list(course_day_times.keys())
    for a_idx in range(len(codes)):
        for b_idx in range(a_idx, len(codes)):
            ca, cb = codes[a_idx], codes[b_idx]
            if ca == cb:
                continue  # same course: student takes ONE section, no inter-section gap
            elif overlap_matrix:
                shared = _ssc(overlap_matrix, ca, cb)
                if shared == 0:
                    continue
                w = min(shared, 30)
            else:
                w = 10
            for day in set(course_day_times[ca].keys()) & set(course_day_times[cb].keys()):
                times = sorted(course_day_times[ca][day] + course_day_times[cb][day])
                for j in range(len(times) - 1):
                    gap = times[j + 1][0] - times[j][1]
                    if gap > 0:
                        gap_total += gap * w

    return imbalance + gap_total + _same_course_spread_cost(schedule, sections)


def _check_constraints(schedule: dict, sections: list, overlap_matrix: dict | None = None) -> bool:
    """Use the shared SA hard rules, including full patterns and instructors."""
    return _check_hard_constraints(schedule, sections, overlap_matrix)


def rebalance_board(board_id: int, max_seconds: float = 8.0, seed: int = 42) -> dict:
    """Rebalance a board's timetable to equalize daily loads.

    Returns dict with balance metrics before and after.
    """
    try:
        board = DeliveryBoard.objects.select_related("scenario").get(id=board_id)
    except DeliveryBoard.DoesNotExist:
        return {"status": "error"}

    slot_config = placeable_slots(board.scenario.slot_config or DEFAULT_SLOTS)
    lab_slot_config = placeable_slots(board.scenario.lab_slot_config or DEFAULT_LAB_SLOTS)
    sections, schedule, online_codes = _build_schedule_from_db(
        board_id, slot_config, lab_slot_config
    )

    if not sections:
        return {"status": "empty"}

    # Real student-overlap matrix over the courses actually on this board,
    # keyed by planner identity like the demand rows it counts.
    from core.services.timetable_overlap import build_overlap_matrix as _bom

    overlap_matrix = _bom(board.scenario_id, {_course_identity(sec) for sec in sections})

    from core.services.timetable_validation import (
        blocked_slot_keys,
        is_lock_enforcement_enabled,
    )

    # Blocked cells are excluded from the move domain (always on); locked
    # sections are never chosen as a move target (flag-gated).
    blocked_set = blocked_slot_keys(board.scenario.blocked_slots)
    # TIMETABLE_ONLINE_EVENING_WINDOWS: an online section's meetings move only
    # between the online windows ([] with the flag off or no online course).
    online_windows = (
        active_online_windows(board.scenario.slot_config, board.scenario.lab_slot_config)
        if online_codes
        else []
    )
    locked_idx: set[int] = (
        {i for i, sec in enumerate(sections) if sec.get("is_locked")}
        if is_lock_enforcement_enabled()
        else set()
    )
    external_ids = external_shared_section_ids(board.scenario_id)
    locked_idx.update(i for i, sec in enumerate(sections) if sec["term_section_id"] in external_ids)

    rng = random.Random(seed_for(f"classic:load-balance:{_board_seed_scope(board)}", fallback=seed))
    score_before = _compute_balance_score(schedule, sections, online_codes, overlap_matrix)
    best_score = score_before
    teacher_before = _instructor_quality(schedule, sections)
    best_rank = (teacher_before["working_days"], teacher_before["idle_minutes"], score_before)
    best_schedule = {k: [m.copy() for m in v] for k, v in schedule.items()}

    # Build valid options per meeting
    valid_opts: dict[tuple[int, int], list[dict]] = {}
    for i, meetings in schedule.items():  # noqa: B007
        policy = sections[i].get("meeting_policy")
        if policy is not None:
            sections[i]["bundles"] = _policy_bundles(
                policy, board.scenario, [*slot_config, *lab_slot_config]
            )
            continue
        for m_idx, m in enumerate(meetings):
            if online_windows and sections[i]["is_online"]:
                valid_opts[(i, m_idx)] = online_window_relocate_domain(
                    online_windows, blocked_set, m["start"], m["end"]
                )
                continue
            duration = _to_min(m["end"]) - _to_min(m["start"])
            opts = []
            for day in WEEKDAYS:
                if duration <= 75:
                    for si, s in enumerate(slot_config):
                        if (day, s["start"]) in blocked_set:
                            continue
                        opts.append(
                            {
                                "day": day,
                                "slot_idx": si,
                                "start": s["start"],
                                "end": s["end"],
                                "mask": _time_mask(day, s["start"], s["end"]),
                            }
                        )
                else:
                    # Lab (100-min): use dedicated lab slot grid
                    for si, s in enumerate(lab_slot_config):
                        if (day, s["start"]) in blocked_set:
                            continue
                        opts.append(
                            {
                                "day": day,
                                "slot_idx": si,
                                "start": s["start"],
                                "end": s["end"],
                                "mask": _time_mask(day, s["start"], s["end"]),
                            }
                        )
            valid_opts[(i, m_idx)] = opts

    valid_options = {
        i: [valid_opts.get((i, m), []) for m in range(len(meetings))]
        for i, meetings in schedule.items()
    }
    # Teaching-time rules (TIMETABLE_INSTRUCTOR_AVAILABILITY): the relocate cells
    # and policy bundles a ruled charged teacher may not teach leave the domains,
    # before the first draw (every other section keeps its very list).
    availability = availability_for(board.scenario_id)
    if availability:
        prune_relocate_domains(
            availability,
            sections,
            valid_options,
            {f"{s['course_key']}|{s['label']}": s["instructor_ids"] for s in sections},
            exempt=online_exempt_sections(board.scenario_id),
        )

    # Iterative improvement
    current_score = score_before
    iterations = 0
    improvements = 0
    temperature = 300.0
    # TIMETABLE_SECTION_DAY_SPREAD: read once per run (never by manual moves).
    day_spread_on = is_section_day_spread_enabled()

    # Stops on a count of iterations (TIMETABLE_SA_MAX_ITERATIONS), the seconds being the ceiling.
    budget = WorkBudget(
        "load_balance",
        max_work=getattr(settings, "TIMETABLE_SA_MAX_ITERATIONS", 0),
        ceiling_seconds=max_seconds,
        clock=lambda: time.time(),  # this module's clock, so a test can step it
    )
    while not budget.exhausted():
        budget.spend()
        iterations += 1
        temperature *= 0.9995

        move = _generate_relocate_move(schedule, sections, valid_options, rng, locked_idx)
        if move is None:
            continue
        sec_idx, m_idx, new_opt = move
        was_day_run = day_spread_on and _section_is_day_run(schedule, sections, sec_idx)
        old = _apply_move(schedule, sec_idx, m_idx, new_opt)
        if day_spread_on and not was_day_run and _section_is_day_run(schedule, sections, sec_idx):
            # Section day-run reject (flag-gated): never create a new run.
            _undo_move(schedule, sec_idx, m_idx, old)
            continue
        if not _check_constraints(schedule, sections, overlap_matrix):
            _undo_move(schedule, sec_idx, m_idx, old)
            continue
        teacher_after = _instructor_quality(schedule, sections)
        if is_instructor_priority_enabled() and instructor_schedule_regressions(
            teacher_before, teacher_after
        ):
            _undo_move(schedule, sec_idx, m_idx, old)
            continue

        new_score = _compute_balance_score(schedule, sections, online_codes, overlap_matrix)
        delta = new_score - current_score

        import math

        rank = (teacher_after["working_days"], teacher_after["idle_minutes"], new_score)
        if (
            delta < 0
            or (is_instructor_priority_enabled() and rank < best_rank)
            or (temperature > 0.01 and rng.random() < math.exp(-delta / temperature))
        ):
            current_score = new_score
            if delta < 0:
                improvements += 1
            better = (
                rank < best_rank if is_instructor_priority_enabled() else new_score < best_score
            )
            if better:
                best_rank = rank
                best_score = new_score
                best_schedule = {k: [m.copy() for m in v] for k, v in schedule.items()}
        else:
            _undo_move(schedule, sec_idx, m_idx, old)

    budget.finish()
    # Compute final daily loads
    schedule.update(best_schedule)
    loads_after = _daily_load(schedule, sections, online_codes, overlap_matrix)

    return {
        "status": "optimized",
        "score_before": score_before,
        "score_after": best_score,
        "iterations": iterations,
        "improvements": improvements,
        "daily_loads": loads_after,
        "schedule": best_schedule,
        "sections": _serializable_sections(sections),
    }


@transaction.atomic
def rebalance_and_persist_board(
    board_id: int,
    max_seconds: float = 8.0,
    verify_instructor_clashes: bool = True,
) -> dict:
    """Rebalance and persist to database.

    The instructor-clash backstop is a whole-SCENARIO scan, so
    ``rebalance_scenario`` — which loops every board — passes
    ``verify_instructor_clashes=False`` and runs it once at the end instead of
    once per board. Otherwise a per-board operation would do O(boards x scenario)
    work to re-derive a number that only settles after the last board is written.
    """
    result = rebalance_board(board_id, max_seconds=max_seconds)
    if result["status"] != "optimized":
        return result

    schedule = result["schedule"]
    sections = result["sections"]

    try:
        board = DeliveryBoard.objects.get(id=board_id)
    except DeliveryBoard.DoesNotExist:
        return result

    guard_before = _capture_persist_guard(board)
    original_schedule = _original_schedule(board, sections)
    if _reject_external_shared_candidate(board, result, original_schedule):
        return result

    # The rebalancer models rooms and student overlap but carries no instructor
    # constraint, so it can move a section onto a slot where its instructor is
    # already teaching.
    from core.services.timetable_instructor_backstop import verify_persisted_scenario

    # Delete and recreate. When lock enforcement is on, locked sections are
    # preserved untouched (never deleted, never re-persisted) so a registrar
    # lock survives a rebalance.
    from core.services.timetable_validation import is_lock_enforcement_enabled

    locks_on = is_lock_enforcement_enabled()
    locked_ts_ids: set[int] = external_shared_section_ids(board.scenario_id)
    if locks_on:
        locked_ts_ids |= locked_physical_section_ids(board.scenario_id)

    auto = SectionPlacement.objects.filter(
        board=board, term_section__source_tag=AUTO_SECTION_SOURCE_TAG
    )
    if locked_ts_ids:
        auto = auto.exclude(term_section_id__in=locked_ts_ids)
    ts_ids = set(auto.values_list("term_section_id", flat=True))
    auto.delete()
    for ts_id in ts_ids:
        TermSectionMeeting.objects.filter(term_section_id=ts_id).delete()

    from core.services.course_instructor_assignment import apply_primary_instructor

    for i, meetings in schedule.items():
        sec = sections[i]
        if sec["term_section_id"] in locked_ts_ids:
            continue
        try:
            ts = TermSection.objects.get(id=sec["term_section_id"])
        except TermSection.DoesNotExist:
            continue
        for m in meetings:
            TermSectionMeeting.objects.get_or_create(
                term_section=ts,
                day=m["day"],
                start_time=m["start"],
                end_time=m["end"],
                defaults={"room": "", "instructor": ""},
            )
            SectionPlacement.objects.get_or_create(
                board=board,
                term_section=ts,
                day=m["day"],
                start_time=m["start"],
                defaults={"end_time": m["end"]},
            )

        # Re-fan the primary instructor onto the recreated meeting rows so the
        # rebalance does not drop the greedy write-through (blank Instructors
        # export sheet otherwise).
        apply_primary_instructor(
            ts,
            board.scenario,
            board,
            course_display_code(ts.course_key, ts.course_code, ts.course_number),
        )

    # Assign rooms after re-persisting
    from core.services.timetable_rooming import assign_rooms_to_board

    assign_rooms_to_board(board_id, respect_locked=locks_on)

    # guard_before is the full board the rebalance started from: V may not rise.
    rejections = _persist_guard_rejections(board, guard_before, check_english_access=True)
    if rejections:
        transaction.set_rollback(True)
        result["attempted_schedule"] = result["schedule"]
        result["schedule"] = original_schedule
        result.update(
            persist_rolled_back=True,
            rollback_reasons=rejections,
            attempted_score_after=result["score_after"],
            score_after=result["score_before"],
            improvements=0,
        )
        return result
    if verify_instructor_clashes:
        result["instructor_clash_backstop"] = verify_persisted_scenario(
            board.scenario_id, context="load_balanced_rebalance"
        )

    return result


def rebalance_scenario(scenario_id: int, max_seconds_per_board: float = 5.0) -> dict:
    """Rebalance all boards in a scenario."""
    boards = DeliveryBoard.objects.filter(scenario_id=scenario_id).order_by("display_order")
    results = {}
    for board in boards:
        r = rebalance_and_persist_board(
            board.id,
            max_seconds=max_seconds_per_board,
            verify_instructor_clashes=False,
        )
        results[board.label] = r

    from core.services.timetable_instructor_backstop import verify_persisted_scenario

    return {
        "boards": results,
        # One scan over the finished scenario rather than one per board.
        "instructor_clash_backstop": verify_persisted_scenario(
            scenario_id, context="load_balanced_rebalance_scenario"
        ),
    }
