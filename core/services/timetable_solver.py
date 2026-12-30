"""
core/services/timetable_solver.py
OR-Tools CP-SAT constraint programming solver for timetable placement.

Finds the globally optimal section-to-slot assignment by considering ALL
sections simultaneously, unlike the greedy auto-placer which assigns one
at a time.

Model:
  - Boolean variable per (section, meeting, day, slot): is this meeting here?
  - Hard: exactly 1 assignment per meeting, all-different days per section
  - Hard: no same-course overlap (instructor double-booking)
  - Soft: cross-course student overlap weighted by shared_student_count
  - Soft: minimize gaps, prefer early/consistent slots, online late
"""

from __future__ import annotations

import functools
import logging
from collections import defaultdict

from django.db import transaction
from ortools.sat.python import cp_model

from core.models import (
    DeliveryBoard,
    ScenarioSectionBudget,
    SectionPlacement,
    TermSection,
    TermSectionMeeting,
)
from core.services.cpsat_resources import (
    BudgetedCpModel,
    ModelTooLarge,
    cpsat_workers,
    tighter_model_limit,
)
from core.services.instructor_availability import EMPTY_AVAILABILITY
from core.services.section_names import board_names_to_place
from core.services.section_source_tags import AUTO_SECTION_SOURCE_TAG
from core.services.timetable_autoplace import (
    DEFAULT_LAB_SLOTS,
    DEFAULT_SLOTS,
    WEEKDAYS,
    _board_seed_scope,
    _forbidden_meetings,
    _time_mask,
    availability_complete_options,
    availability_section_options,
    get_meeting_pattern,
    placeable_slots,
)
from core.services.timetable_board_persistence import locked_physical_section_ids
from core.services.timetable_course_policy import (
    get_course_meeting_policy,
    meeting_options_for_policy,
)
from core.services.timetable_english_plan import restrict_to_plan
from core.services.timetable_flags import (
    get_section_day_spread_weight,
    is_section_day_spread_enabled,
)
from core.services.timetable_instructor_availability import (
    availability_for,
    fixed_section_keys,
    meetings_blocked,
    online_exemption,
    option_blocked,
    rule_ids,
)
from core.services.timetable_meeting_shape import shape_for
from core.services.timetable_online import (
    OnlineCourseLookup,
    normalise_course_code,
    programmes_for_board,
)
from core.services.timetable_online_windows import active_online_windows, online_window_cells
from core.services.timetable_run_seed import seed_for
from core.services.timetable_same_course import (
    SAME_COURSE_DIFFERENT_DAY_PENALTY,
    SAME_COURSE_MISSING_ADJACENT_PAIR_PENALTY,
    SAME_COURSE_OVERLAP_PENALTY,
    is_back_to_back_gap,
    make_meeting_window,
    meeting_distance,
    same_day_gap_penalty,
)
from core.services.timetable_section_holders import (
    SectionHolders,
    holders_in_force,
    may_meet,
)
from core.services.timetable_work_budget import deterministic_limit, record_cpsat_stop

logger = logging.getLogger(__name__)


# Cost of one consecutive-day pair of a section's own meetings (uniform, no S1
# priority). ``TIMETABLE_SECTION_DAY_SPREAD`` raises it for 2- and 3-meeting sections.
CONSECUTIVE_DAY_WEIGHT = 5


def _consecutive_day_weight(sec: dict, spread_weight: int) -> int:
    """The coefficient of a section's ``consec_*`` variables.

    ``spread_weight`` is 0 with the flag OFF, so every section keeps the legacy 5.
    Only a section with TWO or THREE meetings and no meeting policy (ENG intensive)
    takes the heavier weight; 1 and 4+ meetings keep 5. The model stays per-pair, so
    SUN+MON+TUE costs 2w, SUN+MON+WED w and SUN+TUE+THU 0. The greedy placer adds a
    further w for three in a row (a different, accepted difference: another variable
    per triple would grow the model past the 40000-element production budget).
    """
    if spread_weight and len(sec["pattern"]) in (2, 3) and sec.get("meeting_policy") is None:
        return spread_weight
    return CONSECUTIVE_DAY_WEIGHT


# Cost of a three-meeting section sitting on three consecutive weekdays, under
# ``TIMETABLE_SECTION_DAY_SPREAD``. Prohibitive next to every other objective term
# (gap x shared-student terms stay in the thousands) but not a hard constraint, so
# a board whose options force a run (blocked slots, locked siblings) still solves
# and places the section instead of coming back infeasible.
DAY_RUN_PENALTY = 10**6


def _consistent_meetings(sec: dict) -> list[int]:
    """The meetings whose slot indices objective 3b keeps equal.

    By default the meetings of 75 minutes or less: a 4-credit section's 100-minute
    lab sits on the lab grid, whose indices are other times. A configured weekly
    shape (2 x 100 min, ``consistent_meetings``) holds lectures that all sit on the
    100-minute grid, so all of them are compared. Never read from durations or
    option lengths: ENG bundles (4 x 180) and online sections (a 75-minute pattern
    placed in 100-minute windows) keep today's terms.
    """
    configured = sec.get("consistent_meetings")
    if configured is not None:
        return list(configured)
    return [m for m in range(len(sec["pattern"])) if sec["pattern"][m] <= 75]


def _add_day_run_penalties(model, sections, sec_options, assign, penalties) -> None:
    """Forbid (at ``DAY_RUN_PENALTY``) three meetings on three consecutive days.

    One boolean and one linear constraint per three-day window of each policy-free
    three-meeting section, over the EXISTING assign variables: the meetings sit on
    distinct days (hard constraint above), so the assign variables whose day falls in
    a window sum to 3 exactly when all three meetings are in that window, i.e. the
    section sits SUN-MON-TUE, MON-TUE-WED or TUE-WED-THU.
    """
    for i, sec in enumerate(sections):
        if len(sec["pattern"]) != 3 or sec.get("meeting_policy") is not None:
            continue
        for first in range(len(WEEKDAYS) - 2):
            window = range(first, first + 3)
            in_window = [
                assign[i][m][o]
                for m in range(3)
                for o, opt in enumerate(sec_options[i][m])
                if opt[0] in window
            ]
            if len(in_window) < 3:
                continue
            run = model.new_bool_var(f"day_run_{i}_{first}")
            model.add(sum(in_window) - 2 <= run)
            penalties.append(run * DAY_RUN_PENALTY)


#: The size past which the "optimal" strategy does not build a placement model: production's own
#: ``TIMETABLE_CPSAT_MAX_MODEL_ELEMENTS`` (render.yaml; a test holds the two equal). Measured
#: 2026-11-23: every uncapped ``solve_board`` of the strategy (models of 63,000 to 100,000
#: elements, limits of 1.5 s in the V2 sweep and 5 s in the winner's re-placement) answered
#: UNKNOWN having searched nothing, so a workstation with no cap paid 40-70 s of every Generate
#: to land on the compact board production gets in 0.2 s a board. The V2 flow asks for it
#: (``cap_placement_model``); a standalone "optimal" run does not get it, since a small board over
#: the ceiling does solve on a workstation (tests/test_instructor_availability_engine_build.py).
OPTIMAL_PLACEMENT_MAX_MODEL_ELEMENTS = 40_000


def _within_model_budget(**extra):
    """Answer a model that outgrew ``TIMETABLE_CPSAT_MAX_MODEL_ELEMENTS`` the way
    a solve that ran out of time is answered: no placements, so nothing is
    persisted and every caller keeps or falls back to its greedy placement.
    ``limit`` says which budget it was. See ``core.services.cpsat_resources``."""

    def wrap(fn):
        @functools.wraps(fn)
        def inner(board_id, *args, **kwargs):
            try:
                return fn(board_id, *args, **kwargs)
            except ModelTooLarge as exc:
                logger.warning("CP-SAT not run for board %s: %s", board_id, exc)
                return {
                    "status": "timeout",
                    "placed": 0,
                    "placements": [],
                    "objective": 0,
                    "limit": "model_size",
                    **extra,
                }

        return inner

    return wrap


def _to_min(t: str) -> int:
    h, m = t.split(":")
    return int(h) * 60 + int(m)


MIDDAY_BOUNDARY = 13 * 60


def _online_window_options(scenario, online_codes, blocked_set) -> tuple:
    """The CP-SAT option tuples of the online evening windows for this board.

    ``(day_idx, window_idx, day, start, end, mask, start_min)`` per weekday x
    window cell that is not blocked, like the ordinary grids' tuples. Empty with
    ``TIMETABLE_ONLINE_EVENING_WINDOWS`` off, when the board has no online
    course, or when the scenario's columns have no drawable window.
    """
    if not online_codes:
        return ()
    windows = active_online_windows(scenario.slot_config, scenario.lab_slot_config)
    return tuple(
        (
            WEEKDAYS.index(cell["day"]),
            cell["slot_idx"],
            cell["day"],
            cell["start"],
            cell["end"],
            _time_mask(cell["day"], cell["start"], cell["end"]),
            _to_min(cell["start"]),
        )
        for cell in online_window_cells(windows, blocked_set)
    )


def _scoped_meeting_options(section, meeting_index, ordinary_options):
    if section.get("online_windows"):
        # TIMETABLE_ONLINE_EVENING_WINDOWS: an online section meets only in the
        # online windows, whatever its meetings' lengths.
        return list(section["online_windows"])
    if section.get("meeting_policy") is None:
        return ordinary_options
    return [
        (
            WEEKDAYS.index(row["day"]),
            row["slot_idx"],
            row["day"],
            row["start"],
            row["end"],
            _time_mask(row["day"], row["start"], row["end"]),
            _to_min(row["start"]),
        )
        for bundle in section["bundles"]
        for row in (bundle[meeting_index],)
    ]


def _link_weekly_bundles(model, sections, assign):
    for i, section in enumerate(sections):
        if section.get("meeting_policy") is None:
            continue
        # Each indexed meeting has one option per surviving whole bundle, in
        # the same order. One section-level decision links all four weekdays.
        for meeting in assign[i][1:]:
            for chosen, first in zip(meeting, assign[i][0], strict=True):
                model.add(chosen == first)


def _instructor_ids_for_sections(board, sections):
    from core.services.timetable_flags import is_one_teacher_active
    from core.services.timetable_pr4_instructor import (
        build_section_instructor_ids,
        section_instructor_resolver,
    )

    resolved = build_section_instructor_ids(board.scenario)
    if is_one_teacher_active():
        # The one-teacher map already covers every budget label, placed or not
        # (its stored or closure teacher); a section absent from it has no
        # teacher to charge. Never fall back to the course's whole link set.
        return [set(resolved.get(f"{s['code']}|{s['label']}", ())) for s in sections]
    # Sections not generated yet (a fresh "optimal"/adaptive build) have no
    # TermSection, so they resolve here — through the same course identity, not
    # the display code alone, or PROGRAMMING II borrows PROGRAMMING I's lecturers.
    fallback = section_instructor_resolver(
        [*(board.scenario.programs or []), *programmes_for_board(board)],
        board.scenario.gender,
    )
    return [
        resolved.get(f"{s['code']}|{s['label']}") or fallback(s["code"], s["display_code"])
        for s in sections
    ]


def _add_instructor_constraints(model, board, sections, options, assign):
    from core.services.timetable_pr4_instructor import (
        build_section_instructor_ids,
        get_instructor_daily_cap,
        is_instructor_clash_enabled,
        is_instructor_daily_cap_enabled,
    )

    clash_on, cap_on = is_instructor_clash_enabled(), is_instructor_daily_cap_enabled()
    if not (clash_on or cap_on):
        return
    ids = _instructor_ids_for_sections(board, sections)
    if clash_on:
        for a in range(len(sections)):
            for b in range(a + 1, len(sections)):
                if not ids[a] & ids[b]:
                    continue
                for ma, choices_a in enumerate(options[a]):
                    for mb, choices_b in enumerate(options[b]):
                        for oa, first in enumerate(choices_a):
                            for ob, second in enumerate(choices_b):
                                if first[5] & second[5]:
                                    model.add(assign[a][ma][oa] + assign[b][mb][ob] <= 1)
    # Existing sections, including other boards and locks, remain fixed. Dedup
    # board copies so one physical meeting consumes one instructor session.
    resolved = build_section_instructor_ids(board.scenario)
    fixed = defaultdict(set)
    for row in SectionPlacement.objects.filter(board__scenario=board.scenario).select_related(
        "term_section"
    ):
        key = f"{row.term_section.course_key or row.term_section.course_code}|{row.term_section.section}"
        for instructor in resolved.get(key, ()):
            fixed[instructor].add((row.term_section_id, row.day, row.start_time, row.end_time))
    day_terms = defaultdict(list)
    for i, section_ids in enumerate(ids):
        for m, choices in enumerate(options[i]):
            for o, choice in enumerate(choices):
                for instructor in section_ids:
                    day_terms[(instructor, choice[2])].append(assign[i][m][o])
                    if clash_on and any(
                        day == choice[2]
                        and choice[6] < _to_min(end)
                        and _to_min(start) < _to_min(choice[4])
                        for _ts, day, start, end in fixed.get(instructor, ())
                    ):
                        model.add(assign[i][m][o] == 0)
    if cap_on:
        cap = get_instructor_daily_cap()
        for (instructor, day), terms in day_terms.items():
            existing = sum(
                row_day == day for _ts, row_day, _start, _end in fixed.get(instructor, ())
            )
            model.add(sum(terms) + existing <= cap)


def _option_end_min(option: tuple) -> int:
    return option[7] if len(option) > 7 else _to_min(option[4])


def _availability_domains(scenario, sections, budgets, slot_config, lab_slot_config):
    """Teaching-time rules (``TIMETABLE_INSTRUCTOR_AVAILABILITY``) as CP-SAT domains,
    pruned BEFORE any variable exists (fewer model elements, never an
    ``assign == 0`` per forbidden option; not inside ``_add_instructor_constraints``,
    whose clash-or-cap early return would drop it).

    Returns ``(availability, restrict, least)``: ``restrict[i]`` holds the ruled
    teachers whose forbidden cells leave section ``i``'s meeting domains. A
    meeting-policy section's ``bundles`` are replaced (in ``sections``, never the
    budget's shared list) by the bundles its teacher may teach. Exempt (fix plan
    D-A, ``section_online_exempt``): a section online on this board, on every
    board it already sits on and on every board of its course's term. A FIXED
    teacher (pin or teacher-frozen) with no legal week is held to his FEWEST
    forbidden meetings (fix plan D-M): ``least[i] = (teachers, k)`` caps the
    forbidden meetings of section ``i`` at ``k``, the fewest any week of its
    course has; a meeting-policy section keeps only its bundles with the fewest
    (``k`` None: nothing more to cap).
    The section is still placed, and reported (``_availability_report``). An
    engine section left no option makes the model infeasible, and the caller
    keeps the greedy board, as for any infeasible board.
    """
    availability = availability_for(scenario.id)
    restrict: dict[int, tuple[int, ...]] = {}
    least: dict[int, tuple[tuple[int, ...], int | None]] = {}
    if not availability:
        return availability, restrict, least
    from core.services.section_teacher_assignment import load_assignment

    assignment = load_assignment(scenario.id, release_unteachable=True)  # pinned inside runs
    charged, fixed = assignment.pr4_map(), fixed_section_keys(assignment)
    budgets_by_code = {b.course_key or b.course_code: b for b in budgets}
    exemption = placed_online = None
    for i, sec in enumerate(sections):
        key = f"{sec['code']}|{sec['label']}"
        ids = rule_ids(availability, charged.get(key, ()))
        if not ids:
            continue
        if sec["is_online"]:
            if exemption is None or placed_online is None:
                exemption = online_exemption(scenario.id)
                placed_online = exemption.placed_by_section()
            here_and_placed = (True, *placed_online.get((sec["code"], sec["label"]), ()))
            if exemption.exempt(sec["code"], here_and_placed):
                continue
        if sec["meeting_policy"] is not None:
            bundles = sec["bundles"] or []
            legal = [b for b in bundles if not option_blocked(availability, ids, b)]
            if legal or key not in fixed:
                sections[i] = {**sec, "bundles": legal}
            elif bundles:
                counts = [_forbidden_meetings(availability, ids, b) for b in bundles]
                sections[i] = {
                    **sec,
                    "bundles": [
                        b for b, n in zip(bundles, counts, strict=True) if n == min(counts)
                    ],
                }
                least[i] = (ids, None)  # the bundles above are the whole cap
        elif key not in fixed or _has_legal_week(
            availability,
            ids,
            sec,
            budgets_by_code.get(sec["code"]),
            scenario,
            slot_config,
            lab_slot_config,
        ):
            restrict[i] = ids
        else:
            fewest = _fewest_forbidden(
                availability,
                ids,
                sec,
                budgets_by_code.get(sec["code"]),
                scenario,
                slot_config,
                lab_slot_config,
            )
            if fewest is not None:
                least[i] = (ids, fewest)
    return availability, restrict, least


def _fewest_forbidden(
    availability, ids, sec, budget, scenario, slot_config, lab_slot_config
) -> int | None:
    """The fewest forbidden meetings any weekly option of ``sec`` has for ``ids``
    (fix plan D-M): over the course's complete set of weeks on this builder's
    grids (an online-window section: the meetings beyond its days with a window
    cell they may teach). None without a budget (left unconstrained)."""
    if sec.get("online_windows"):
        days = {
            cell[0]
            for cell in sec["online_windows"]
            if not meetings_blocked(availability, ids, [(cell[0], cell[6], _option_end_min(cell))])
        }
        return max(0, len(sec["pattern"]) - len(days))
    if budget is None:
        return None
    weeks = availability_complete_options(
        EMPTY_AVAILABILITY,
        (),
        sec["display_code"],
        budget.credit_hours or 3,
        slot_config,
        lab_slot_config,
        scenario.blocked_slots or [],
        course_key=sec["code"],
        meeting_pattern=budget.meeting_pattern,
        course_options=[],
    )
    return min((_forbidden_meetings(availability, ids, week) for week in weeks), default=None)


def _add_fewest_forbidden(model, availability, least, sec_options, assign) -> None:
    """Fix plan D-M: section ``i`` of ``least`` takes at most ``k`` meetings its
    fixed teachers may not teach."""
    for i, (ids, fewest) in least.items():
        if fewest is None:  # a meeting-policy section: its bundles are already pruned
            continue
        forbidden = [
            var
            for options, variables in zip(sec_options[i], assign[i], strict=True)
            for option, var in zip(options, variables, strict=True)
            if meetings_blocked(
                availability, ids, [(option[0], option[6], _option_end_min(option))]
            )
        ]
        if forbidden:
            model.add(sum(forbidden) <= fewest)


def _availability_report(availability, least, sections, placements) -> dict:
    """The board's ``instructor_availability`` key, as the greedy's (only while a
    rule binds a teacher of the scenario): each section of a fixed teacher with
    no legal week placed at a time he may not teach ("rule cannot be met")."""
    if not availability:
        return {}
    ranked_last = []
    for i, (ids, _fewest) in sorted(least.items()):
        sec = sections[i]
        placed = next(
            (
                p
                for p in placements
                if (p["course_code"], p["section"]) == (sec["code"], sec["label"])
            ),
            None,
        )
        if placed is not None and option_blocked(availability, ids, placed["meetings"]):
            ranked_last.append(
                {
                    "section": f"{sec['code']}|{sec['label']}",
                    "instructor_ids": list(ids),
                    "reason": "rule_cannot_be_met",
                }
            )
    return {"instructor_availability": {"ranked_last": ranked_last, "unplaced": [], "released": []}}


def _has_legal_week(availability, ids, sec, budget, scenario, slot_config, lab_slot_config) -> bool:
    """A weekly option exists that none of ``ids`` is forbidden to teach: the
    placer's per-teacher option source on this builder's grids (an online-window
    section: enough distinct days with a window cell they may teach)."""
    if sec.get("online_windows"):
        days = {
            cell[0]
            for cell in sec["online_windows"]
            if not meetings_blocked(availability, ids, [(cell[0], cell[6], _option_end_min(cell))])
        }
        return len(days) >= len(sec["pattern"])
    if budget is None:
        return True
    return bool(
        availability_section_options(
            availability,
            ids,
            sec["display_code"],
            budget.credit_hours or 3,
            slot_config,
            lab_slot_config,
            scenario.blocked_slots or [],
            course_key=sec["code"],
            meeting_pattern=budget.meeting_pattern,
            course_options=[],
        )
    )


def _same_course_option_penalty(option_a: tuple, option_b: tuple) -> int:
    if option_a[0] != option_b[0]:
        return SAME_COURSE_DIFFERENT_DAY_PENALTY
    start_a, end_a = option_a[6], _option_end_min(option_a)
    start_b, end_b = option_b[6], _option_end_min(option_b)
    if start_a < end_b and start_b < end_a:
        return SAME_COURSE_OVERLAP_PENALTY
    gap = start_b - end_a if end_a <= start_b else start_a - end_b
    return 0 if is_back_to_back_gap(gap) else same_day_gap_penalty(gap)


def _section_id(sec: dict) -> str:
    """The V2 section id of a section of the model."""
    return f"{sec['code']}_{sec['label']}"


#: With the same-time rule in force: what two sections of different people at one
#: time cost. Small, so they meet when it makes the better week, not by accident.
SAME_TIME_PRICE = 30


def _forbid_same_course_overlaps(
    model: cp_model.CpModel, assign: list, sec_options: list, sections: list[dict]
) -> None:
    """HARD: two sections of one course never overlap (the ENG intensive policy
    fixes its own week), except, with the same-time rule in force, the sections
    of different people."""
    by_course: dict[str, list[int]] = defaultdict(list)
    for i, sec in enumerate(sections):
        if sec.get("meeting_policy") is None:
            by_course[sec["code"]].append(i)

    for indices in by_course.values():
        for a_pos in range(len(indices)):
            for b_pos in range(a_pos + 1, len(indices)):
                i_a, i_b = indices[a_pos], indices[b_pos]
                if may_meet(_section_id(sections[i_a]), _section_id(sections[i_b])):
                    continue
                for m_a in range(len(sections[i_a]["pattern"])):
                    for m_b in range(len(sections[i_b]["pattern"])):
                        for oa, opt_a in enumerate(sec_options[i_a][m_a]):
                            for ob, opt_b in enumerate(sec_options[i_b][m_b]):
                                if opt_a[5] & opt_b[5]:
                                    model.add(assign[i_a][m_a][oa] + assign[i_b][m_b][ob] <= 1)


def _add_same_person_adjacency_penalties(
    model: cp_model.CpModel,
    penalties: list,
    assign: list,
    sec_options: list,
    sections: list[dict],
    holders: SectionHolders,
) -> None:
    """:func:`_add_same_course_adjacency_penalties` under the same-time rule: the
    sections of one person want to stand back to back (at least one pair of them),
    two sections of different people only pay a little for standing at one time."""
    by_course: dict[str, list[int]] = defaultdict(list)
    for idx, sec in enumerate(sections):
        if sec.get("meeting_policy") is None:
            by_course[sec["code"]].append(idx)

    for indices in by_course.values():
        adjacent_pairs: dict[object, list] = defaultdict(list)  # person -> pairs of his
        for pos_a, i_a in enumerate(indices):
            for i_b in indices[pos_a + 1 :]:
                id_a, id_b = _section_id(sections[i_a]), _section_id(sections[i_b])
                together = holders.one_person(id_a, id_b)
                if not together and not holders.may_meet(id_a, id_b):
                    continue
                adjacent_terms = []
                for m_a, options_a in enumerate(sec_options[i_a]):
                    for m_b, options_b in enumerate(sec_options[i_b]):
                        for o_a, opt_a in enumerate(options_a):
                            for o_b, opt_b in enumerate(options_b):
                                if together:
                                    price, adjacent = meeting_distance(
                                        make_meeting_window(
                                            "", opt_a[0], opt_a[6], _option_end_min(opt_a), id_a
                                        ),
                                        make_meeting_window(
                                            "", opt_b[0], opt_b[6], _option_end_min(opt_b), id_b
                                        ),
                                        holders,
                                    )
                                elif opt_a[5] & opt_b[5]:
                                    price, adjacent = SAME_TIME_PRICE, False
                                else:
                                    continue
                                both = model.new_bool_var(
                                    f"same_course_{i_a}_{m_a}_{o_a}_{i_b}_{m_b}_{o_b}"
                                )
                                model.add(assign[i_a][m_a][o_a] + assign[i_b][m_b][o_b] - 1 <= both)
                                if adjacent:
                                    model.add(both <= assign[i_a][m_a][o_a])
                                    model.add(both <= assign[i_b][m_b][o_b])
                                    adjacent_terms.append(both)
                                if price:
                                    penalties.append(both * price)
                if together:
                    pair_adjacent = model.new_bool_var(f"same_course_pair_adjacent_{i_a}_{i_b}")
                    model.add_max_equality(pair_adjacent, [*adjacent_terms, 0])
                    for person in holders.team[id_a] & holders.team[id_b]:
                        adjacent_pairs[person].append(pair_adjacent)

        for number, pairs in enumerate(adjacent_pairs.values()):
            has_pair = model.new_bool_var(f"same_person_pair_{indices[0]}_{number}")
            model.add_max_equality(has_pair, pairs)
            penalties.append((1 - has_pair) * SAME_COURSE_MISSING_ADJACENT_PAIR_PENALTY)


def _add_same_course_adjacency_penalties(
    model: cp_model.CpModel,
    penalties: list,
    assign: list,
    sec_options: list,
    sections: list[dict],
) -> None:
    holders = holders_in_force()
    if holders is not None:
        _add_same_person_adjacency_penalties(
            model, penalties, assign, sec_options, sections, holders
        )
        return
    by_course: dict[str, list[int]] = defaultdict(list)
    for idx, sec in enumerate(sections):
        if sec.get("meeting_policy") is None:
            by_course[sec["code"]].append(idx)

    for _code, indices in by_course.items():
        if len(indices) < 2:
            continue
        pair_has_adjacent_term = []
        for pos_a in range(len(indices)):
            for pos_b in range(pos_a + 1, len(indices)):
                i_a, i_b = indices[pos_a], indices[pos_b]
                adjacent_terms = []
                for m_a in range(len(sec_options[i_a])):
                    for m_b in range(len(sec_options[i_b])):
                        for o_a, opt_a in enumerate(sec_options[i_a][m_a]):
                            for o_b, opt_b in enumerate(sec_options[i_b][m_b]):
                                weight = _same_course_option_penalty(opt_a, opt_b)
                                both = model.new_bool_var(
                                    f"same_course_{i_a}_{m_a}_{o_a}_{i_b}_{m_b}_{o_b}"
                                )
                                model.add(assign[i_a][m_a][o_a] + assign[i_b][m_b][o_b] - 1 <= both)
                                model.add(both <= assign[i_a][m_a][o_a])
                                model.add(both <= assign[i_b][m_b][o_b])
                                if weight:
                                    penalties.append(both * weight)
                                else:
                                    adjacent_terms.append(both)
                if adjacent_terms:
                    pair_adjacent = model.new_bool_var(f"same_course_pair_adjacent_{i_a}_{i_b}")
                    model.add_max_equality(pair_adjacent, adjacent_terms)
                    pair_has_adjacent_term.append(pair_adjacent)

        if pair_has_adjacent_term:
            has_required_pair = model.new_bool_var(f"same_course_required_pair_{_code}")
            model.add_max_equality(has_required_pair, pair_has_adjacent_term)
            penalties.append((1 - has_required_pair) * SAME_COURSE_MISSING_ADJACENT_PAIR_PENALTY)


def _board_fixed_locked_meetings(board) -> list[dict]:
    """Locked-section meetings on a board, as fixed CP-SAT occupancy.

    Flag-gated by ``TIMETABLE_ENFORCE_LOCKS`` — returns ``[]`` when off so the
    model is byte-identical to the pre-lock build. Each entry is
    ``{course_code(key), section_id, day_idx, mask}``. Locked sections are excluded from the
    decision ``sections`` (``board_names_to_place``), so these records add their
    occupancy back into the model as constants.
    """
    from core.services.timetable_validation import is_lock_enforcement_enabled

    if not is_lock_enforcement_enabled():
        return []
    fixed: list[dict] = []
    rows = SectionPlacement.objects.filter(
        board=board, term_section_id__in=locked_physical_section_ids(board.scenario_id)
    ).select_related("term_section")
    for lp in rows:
        try:
            day_idx = WEEKDAYS.index((lp.day or "").upper())
        except ValueError:
            continue
        course = lp.term_section.course_key or lp.term_section.course_code
        fixed.append(
            {
                "course_code": course,
                "section_id": f"{course}_{lp.term_section.section}",
                "day_idx": day_idx,
                "mask": _time_mask(lp.day, lp.start_time, lp.end_time),
            }
        )
    return fixed


def _add_locked_reservations(
    model, sections, sec_options, assign, fixed_meetings, overlap_matrix, penalties
) -> None:
    """Reserve locked-section occupancy in a per-board CP-SAT model.

    A regenerated section of the SAME course must not overlap a locked sibling
    (HARD); cross-course sections are softly pushed off a locked section's slot
    proportional to shared students (SOFT). No-op when ``fixed_meetings`` empty,
    so a flag-off build adds neither constraints nor penalty terms.
    """
    if not fixed_meetings:
        return
    from core.services.timetable_overlap import shared_student_count as _ssc

    for i, sec in enumerate(sections):
        code = sec["code"]
        for fm in fixed_meetings:
            same_course = fm["course_code"] == code
            if same_course and sec.get("meeting_policy") is not None:
                continue  # institutional siblings may share the complete bundle
            if same_course and may_meet(_section_id(sec), fm.get("section_id", "")):
                continue  # another teacher's section (same-time rule in force)
            shared = 0 if same_course else _ssc(overlap_matrix, code, fm["course_code"])
            if not same_course and shared <= 0:
                continue
            for m_a in range(len(sec["pattern"])):
                for oa, opt_a in enumerate(sec_options[i][m_a]):
                    if opt_a[0] == fm["day_idx"] and (opt_a[5] & fm["mask"]):
                        if same_course:
                            model.add(assign[i][m_a][oa] == 0)
                        else:
                            penalties.append(assign[i][m_a][oa] * (shared * 5))


@_within_model_budget()
def solve_board(
    board_id: int, time_limit_seconds: float = 10.0, max_model_elements: int | None = None
) -> dict:
    """Find optimal placement using CP-SAT solver.

    ``max_model_elements`` tightens the configured model-size cap for this solve (see
    ``OPTIMAL_PLACEMENT_MAX_MODEL_ELEMENTS``); a model past it is answered as a solve that
    ran out of time, nothing placed.
    """
    try:
        board = DeliveryBoard.objects.select_related("scenario").get(id=board_id)
    except DeliveryBoard.DoesNotExist:
        return {"status": "error", "placed": 0, "placements": [], "objective": 0}

    scenario = board.scenario
    # placeable_slots: the three evening windows exist so an ONLINE class can be drawn on the grid; they consume no room. Every AUTOMATIC placer must filter them out or it will book a room at 15:50/17:40/19:30 (manual placement is deliberately still allowed).
    slot_config = placeable_slots(scenario.slot_config or DEFAULT_SLOTS)
    lab_slot_config = placeable_slots(scenario.lab_slot_config or DEFAULT_LAB_SLOTS)

    budgets = list(
        ScenarioSectionBudget.objects.filter(
            scenario=scenario,
            programme_term=board.nominal_term,
        ).order_by("-total_demand")
    )
    if not budgets:
        return {"status": "optimal", "placed": 0, "placements": [], "objective": 0}

    online_codes = OnlineCourseLookup().codes_for_board(board)

    # Build valid slot options per duration. Blocked cells (scenario.blocked_slots)
    # are excluded from the domain by construction; slot_idx stays the original
    # enumerate index so the soft objective's slot-position terms are unchanged.
    from core.services.timetable_validation import blocked_slot_keys

    blocked_set = blocked_slot_keys(scenario.blocked_slots)
    slots_75 = []  # (day_idx, slot_idx, day, start, end, mask, start_min)
    slots_lab = []  # dedicated lab time grid for 100-min meetings
    for day_idx, day in enumerate(WEEKDAYS):
        for s_idx, s in enumerate(slot_config):
            if (day, s["start"]) in blocked_set:
                continue
            mask = _time_mask(day, s["start"], s["end"])
            start_min = _to_min(s["start"])
            slots_75.append((day_idx, s_idx, day, s["start"], s["end"], mask, start_min))

        for s_idx, s in enumerate(lab_slot_config):
            if (day, s["start"]) in blocked_set:
                continue
            mask = _time_mask(day, s["start"], s["end"])
            start_min = _to_min(s["start"])
            slots_lab.append((day_idx, s_idx, day, s["start"], s["end"], mask, start_min))

    def get_options(duration: int):
        return slots_75 if duration <= 75 else slots_lab

    # TIMETABLE_ONLINE_EVENING_WINDOWS: an online section's only options ([] with
    # the flag off or without an online course; a scenario without a drawable
    # window keeps today's options).
    window_opts = _online_window_options(scenario, online_codes, blocked_set)

    # Build sections to place
    sections: list[dict] = []
    for budget in budgets:
        code = budget.course_key or budget.course_code
        display_code = budget.course_code
        cr = budget.credit_hours or 3
        policy = get_course_meeting_policy(display_code, code)
        pattern = get_meeting_pattern(cr, code, meeting_pattern=budget.meeting_pattern)
        # A meeting policy wins over a configured weekly shape, as in the pattern.
        shape = None if policy is not None else shape_for(budget.meeting_pattern, cr)
        bundles = (
            meeting_options_for_policy(
                policy,
                blocked_slots=scenario.blocked_slots or [],
                slots=[*slot_config, *lab_slot_config],
            )
            if policy is not None
            else None
        )
        labels = board_names_to_place(board, code, budget.planned_sections)
        for position, label in enumerate(labels):
            sections.append(
                {
                    "code": code,
                    "display_code": display_code,
                    "course_name": budget.course_name or display_code,
                    "label": label,
                    "pattern": pattern,
                    "meeting_policy": policy,
                    # English bundle plan (D19): a planned English section's
                    # bundles narrow to its planned one (timetable_english_plan).
                    "bundles": (
                        bundles if bundles is None else restrict_to_plan(code, position, bundles)
                    ),
                    "is_online": normalise_course_code(display_code) in online_codes,
                    "online_windows": (
                        window_opts
                        if window_opts
                        and policy is None
                        and normalise_course_code(display_code) in online_codes
                        else None
                    ),
                    "capacity": budget.max_per_section,
                    # Objective 3b's meetings for a configured shape: all of them
                    # (None keeps the default rule, see _consistent_meetings).
                    "consistent_meetings": tuple(range(len(pattern))) if shape else None,
                }
            )

    if not sections:
        return {"status": "optimal", "placed": 0, "placements": [], "objective": 0}

    availability, restrict, least = _availability_domains(
        scenario, sections, budgets, slot_config, lab_slot_config
    )

    num_slots = len(slot_config)

    # ── Build CP-SAT model ───────────────────────────────────────

    model = BudgetedCpModel(tighter_model_limit(max_model_elements))

    # Boolean vars: assign[sec_idx][meeting_idx][option_idx] = 1 if assigned
    assign = []
    sec_options = []  # sec_options[i][m] = list of option tuples

    for i, sec in enumerate(sections):
        sec_assign = []
        sec_opts = []
        for m_idx, duration in enumerate(sec["pattern"]):
            options = _scoped_meeting_options(sec, m_idx, get_options(duration))
            if i in restrict:
                options = [
                    o
                    for o in options
                    if not meetings_blocked(
                        availability, restrict[i], [(o[0], o[6], _option_end_min(o))]
                    )
                ]
            if not options:
                # A fully-blocked grid for this duration leaves no feasible
                # slot — report infeasible rather than build an unsatisfiable
                # add_exactly_one over an empty domain.
                return {"status": "infeasible", "placed": 0, "placements": [], "objective": 0}
            m_assign = []
            for o_idx, _opt in enumerate(options):
                var = model.new_bool_var(f"a_{i}_{m_idx}_{o_idx}")
                m_assign.append(var)
            sec_assign.append(m_assign)
            sec_opts.append(options)

            # Exactly one option per meeting
            model.add_exactly_one(m_assign)

        assign.append(sec_assign)
        sec_options.append(sec_opts)

    _link_weekly_bundles(model, sections, assign)
    _add_instructor_constraints(model, board, sections, sec_options, assign)
    _add_fewest_forbidden(model, availability, least, sec_options, assign)

    # ── Hard: all-different days per section ──────────────────────
    for i, sec in enumerate(sections):
        if len(sec["pattern"]) <= 1:
            continue
        for m_a in range(len(sec["pattern"])):
            for m_b in range(m_a + 1, len(sec["pattern"])):
                opts_a = sec_options[i][m_a]
                opts_b = sec_options[i][m_b]
                # For each pair of options on the same day, forbid both
                for oa, opt_a in enumerate(opts_a):
                    for ob, opt_b in enumerate(opts_b):
                        if opt_a[0] == opt_b[0]:  # same day_idx
                            model.add(assign[i][m_a][oa] + assign[i][m_b][ob] <= 1)

    # ── Build overlap matrix (used for soft penalties, NOT hard constraints) ──
    from core.services.timetable_overlap import (
        build_overlap_matrix as _bom,
    )
    from core.services.timetable_overlap import (
        shared_student_count as _ssc,
    )

    board_courses = {sec["code"] for sec in sections}
    overlap_matrix = _bom(scenario.id, board_courses)

    # NOTE: Student overlap between different courses is SOFT, not hard.
    # Only same-course overlap (below) and instructor overlap are hard.
    # The soft student-overlap penalty is added in the objective section.

    # ── Hard: same course different sections don't overlap ────────
    _forbid_same_course_overlaps(model, assign, sec_options, sections)

    # ── Soft objective: directly model idle gaps ───────────────────
    #
    # For each pair of sections in the same student group, if their meetings
    # land on the same day, the idle gap (start_b - end_a) is penalized.
    # This is the ACTUAL gap students experience, not a slot-index proxy.
    #
    # We use indicator variables: for each pair (meeting_a at option_oa,
    # meeting_b at option_ob), if both are chosen AND on the same day,
    # the gap in minutes is added to the penalty.

    penalties = []
    _add_same_course_adjacency_penalties(model, penalties, assign, sec_options, sections)

    # Pre-compute slot end times in minutes for gap calculation
    slot_end_min = {}
    for s_idx, s in enumerate(slot_config):
        slot_end_min[s_idx] = _to_min(s["end"])
    # Lab slot end times (keyed by ("lab", idx) to avoid collisions)
    for s_idx, s in enumerate(lab_slot_config):
        slot_end_min[("lab", s_idx)] = _to_min(s["end"])

    # (0b) SOFT student-overlap penalty: penalize time conflicts proportional to shared students
    student_overlap_penalties = []
    for a_pos in range(len(sections)):
        for b_pos in range(a_pos + 1, len(sections)):
            code_a, code_b = sections[a_pos]["code"], sections[b_pos]["code"]
            if code_a == code_b:
                continue
            shared = _ssc(overlap_matrix, code_a, code_b)
            if shared == 0:
                continue
            # Penalize time overlap proportional to shared students
            w_overlap = shared * 5  # strong but not infinite
            for m_a in range(len(sections[a_pos]["pattern"])):
                for m_b in range(len(sections[b_pos]["pattern"])):
                    opts_a = sec_options[a_pos][m_a]
                    opts_b = sec_options[b_pos][m_b]
                    for oa, opt_a in enumerate(opts_a):
                        for ob, opt_b in enumerate(opts_b):
                            if opt_a[5] & opt_b[5]:
                                both = model.new_bool_var(
                                    f"so_{a_pos}_{m_a}_{oa}_{b_pos}_{m_b}_{ob}"
                                )
                                model.add(
                                    assign[a_pos][m_a][oa] + assign[b_pos][m_b][ob] - 1 <= both
                                )
                                model.add(both <= assign[a_pos][m_a][oa])
                                model.add(both <= assign[b_pos][m_b][ob])
                                student_overlap_penalties.append(both * w_overlap)

    penalties.extend(student_overlap_penalties)

    # Reserve locked-section occupancy (flag-gated). Locked sections are not in
    # `sections` (``board_names_to_place``), so add their occupancy back:
    # same-course siblings cannot overlap a locked section (HARD); cross-course
    # sections are softly pushed off its slot (SOFT).
    _add_locked_reservations(
        model,
        sections,
        sec_options,
        assign,
        _board_fixed_locked_meetings(board),
        overlap_matrix,
        penalties,
    )

    # (1) REAL GAP PENALTIES between section pairs sharing students
    for a_pos in range(len(sections)):
        for b_pos in range(a_pos + 1, len(sections)):
            code_a, code_b = sections[a_pos]["code"], sections[b_pos]["code"]
            if code_a == code_b:
                continue
            shared = _ssc(overlap_matrix, code_a, code_b)
            if shared == 0:
                continue
            if sections[a_pos]["is_online"] or sections[b_pos]["is_online"]:
                continue

            w = min(shared, 30)  # weight by shared students, capped

            for m_a in range(len(sections[a_pos]["pattern"])):
                for m_b in range(len(sections[b_pos]["pattern"])):
                    opts_a = sec_options[a_pos][m_a]
                    opts_b = sec_options[b_pos][m_b]

                    day_pairs: dict[int, list[tuple]] = defaultdict(list)
                    for oa, opt_a in enumerate(opts_a):
                        day_pairs[opt_a[0]].append(("a", oa, opt_a))
                    for ob, opt_b in enumerate(opts_b):
                        day_pairs[opt_b[0]].append(("b", ob, opt_b))

                    for _day_idx, entries in day_pairs.items():
                        a_entries = [(oa, opt) for side, oa, opt in entries if side == "a"]
                        b_entries = [(ob, opt) for side, ob, opt in entries if side == "b"]
                        for oa, opt_a in a_entries:
                            for ob, opt_b in b_entries:
                                start_a, end_a = opt_a[6], _to_min(opt_a[4])
                                start_b, end_b = opt_b[6], _to_min(opt_b[4])
                                gap = (start_b - end_a) if start_a < start_b else (start_a - end_b)

                                if gap <= 15:
                                    continue

                                crosses = (end_a <= MIDDAY_BOUNDARY < start_b) or (
                                    end_b <= MIDDAY_BOUNDARY < start_a
                                )
                                if crosses:
                                    gap = int(gap * 1.5)

                                both = model.new_bool_var(
                                    f"g_{a_pos}_{m_a}_{oa}_{b_pos}_{m_b}_{ob}"
                                )
                                model.add(
                                    assign[a_pos][m_a][oa] + assign[b_pos][m_b][ob] - 1 <= both
                                )
                                model.add(both <= assign[a_pos][m_a][oa])
                                model.add(both <= assign[b_pos][m_b][ob])

                                penalties.append(both * gap * w)

    # (2) Online courses: prefer late slots (not when their options are the
    # evening windows: all are after campus hours, the nudge would only make the
    # last window win every tie)
    for i, sec in enumerate(sections):
        if not sec["is_online"] or sec.get("online_windows"):
            continue
        for m_idx in range(len(sec["pattern"])):
            options = sec_options[i][m_idx]
            for o_idx, opt in enumerate(options):
                slot_idx = opt[1]
                # Reward late slots (penalize early)
                early_penalty = max(0, (num_slots - 1 - slot_idx)) * 5
                penalties.append(assign[i][m_idx][o_idx] * early_penalty)

    # (3) Time consistency: prefer same slot_idx across meetings
    # 3a: slight preference for earlier slots
    for i, sec in enumerate(sections):
        if len(sec["pattern"]) <= 1:
            continue
        w = 2  # uniform (no S1 priority)
        for m_idx in range(len(sec["pattern"])):
            options = sec_options[i][m_idx]
            for o_idx, opt in enumerate(options):
                penalties.append(assign[i][m_idx][o_idx] * opt[1] * w)

    # 3b: heavy penalty for meetings at DIFFERENT slot indices
    # (only compare lecture meetings — lab uses different slot grid; a configured
    # 2 x 100 shape's lectures share the 100-minute grid: _consistent_meetings)
    for i, sec in enumerate(sections):
        lecture_meetings = _consistent_meetings(sec)
        if len(lecture_meetings) <= 1:
            continue
        w = 10  # uniform (no S1 priority)
        for a_pos in range(len(lecture_meetings)):
            for b_pos in range(a_pos + 1, len(lecture_meetings)):
                m_a = lecture_meetings[a_pos]
                m_b = lecture_meetings[b_pos]
                opts_a = sec_options[i][m_a]
                opts_b = sec_options[i][m_b]
                for oa, opt_a in enumerate(opts_a):
                    for ob, opt_b in enumerate(opts_b):
                        if opt_a[1] != opt_b[1]:  # different slot_idx
                            diff = abs(opt_a[1] - opt_b[1])
                            both = model.new_bool_var(f"tdiff_{i}_{m_a}_{oa}_{m_b}_{ob}")
                            model.add(assign[i][m_a][oa] + assign[i][m_b][ob] - 1 <= both)
                            model.add(both <= assign[i][m_a][oa])
                            model.add(both <= assign[i][m_b][ob])
                            penalties.append(both * diff * w)

    # (4) Day spacing: penalize consecutive-day meetings for the same section
    # Prefer at least 1 gap day between meetings (e.g. SUN+TUE over SUN+MON)
    spread_weight = get_section_day_spread_weight() if is_section_day_spread_enabled() else 0
    for i, sec in enumerate(sections):
        if len(sec["pattern"]) <= 1:
            continue
        w = _consecutive_day_weight(sec, spread_weight)
        for m_a in range(len(sec["pattern"])):
            for m_b in range(m_a + 1, len(sec["pattern"])):
                opts_a = sec_options[i][m_a]
                opts_b = sec_options[i][m_b]
                for oa, opt_a in enumerate(opts_a):
                    for ob, opt_b in enumerate(opts_b):
                        day_gap = abs(opt_a[0] - opt_b[0])
                        if day_gap == 1:  # consecutive days
                            both = model.new_bool_var(f"consec_{i}_{m_a}_{oa}_{m_b}_{ob}")
                            model.add(assign[i][m_a][oa] + assign[i][m_b][ob] - 1 <= both)
                            model.add(both <= assign[i][m_a][oa])
                            model.add(both <= assign[i][m_b][ob])
                            penalties.append(both * w)

    if is_section_day_spread_enabled():
        _add_day_run_penalties(model, sections, sec_options, assign, penalties)

    if penalties:
        model.minimize(sum(penalties))

    # ── Solve ────────────────────────────────────────────────────
    solver = cp_model.CpSolver()
    solver.parameters.max_time_in_seconds = time_limit_seconds
    solver.parameters.num_workers = cpsat_workers()
    solver.parameters.random_seed = seed_for(f"classic:cpsat-board:{_board_seed_scope(board)}")
    det_limit = deterministic_limit(
        solver, time_limit_seconds, "TIMETABLE_CPSAT_PLACEMENT_DETERMINISTIC_PER_SECOND"
    )

    status = solver.solve(model)
    record_cpsat_stop(
        "cpsat_board", status, solver, wall_limit=time_limit_seconds, det_limit=det_limit
    )

    status_map = {
        cp_model.OPTIMAL: "optimal",
        cp_model.FEASIBLE: "feasible",
        cp_model.INFEASIBLE: "infeasible",
    }
    status_str = status_map.get(status, "timeout")

    if status_str in ("infeasible", "timeout"):
        return {"status": status_str, "placed": 0, "placements": [], "objective": 0}

    # ── Extract solution ─────────────────────────────────────────
    placements = []
    for i, sec in enumerate(sections):
        meetings = []
        for m_idx in range(len(sec["pattern"])):
            options = sec_options[i][m_idx]
            for o_idx, opt in enumerate(options):
                if solver.value(assign[i][m_idx][o_idx]):
                    meetings.append(
                        {
                            "day": opt[2],
                            "start": opt[3],
                            "end": opt[4],
                        }
                    )
                    break

        placements.append(
            {
                "course_code": sec["code"],
                "display_code": sec["display_code"],
                "course_name": sec.get("course_name", sec["display_code"]),
                "section": sec["label"],
                "meetings": meetings,
                "is_online": sec["is_online"],
            }
        )

    return {
        "status": status_str,
        "placed": len(placements),
        "placements": placements,
        "objective": int(solver.objective_value) if penalties else 0,
        **_availability_report(availability, least, sections, placements),
    }


@transaction.atomic
def persist_solver_result(board_id: int, result: dict) -> dict:
    """Persist a solver result (from solve_board or solve_board_with_hints).

    Clears existing auto-placed sections on the board and recreates them
    from the result's placements list.  Can be called with any result dict
    that has ``placements`` in the standard solver format.

    Returns the result dict unchanged (pass-through for chaining).

    The instructor-clash backstop lives HERE rather than in
    ``solve_and_persist_board`` because this function is the actual writer, and
    ``timetable_autoplace`` calls it directly — wiring only the wrapper would
    leave the primary build path unguarded. The model protects resolved
    instructor overlaps and caps; this independent persistence check also
    protects locks and complete institutional weekly patterns.
    """
    if result["status"] in ("infeasible", "timeout", "error"):
        return result

    try:
        board = DeliveryBoard.objects.select_related("scenario").get(id=board_id)
    except DeliveryBoard.DoesNotExist:
        return result

    from core.services.timetable_instructor_backstop import verify_persisted_scenario
    from core.services.timetable_local_search import (
        _capture_persist_guard,
        _persist_guard_rejections,
    )
    from core.services.timetable_section_policy import SectionPolicyError, assert_pattern_available
    from core.services.timetable_workspace import _drop_stale_workspace_meetings

    guard_before = _capture_persist_guard(board)
    for placement in result["placements"]:
        policy = get_course_meeting_policy(
            placement.get("display_code", ""), placement["course_code"]
        )
        if policy is not None:
            if not policy.accepts(placement["meetings"]):
                raise SectionPolicyError(
                    "English sections require exactly four continuous 180-minute meetings in one complete pattern."
                )
            assert_pattern_available(policy, placement["meetings"], board.scenario)

    # Clear existing auto-placed sections AND their meetings. When lock
    # enforcement is on, locked rows are preserved (never deleted/recreated)
    # so a registrar lock on an auto-placed section survives a re-solve —
    # closing the dominant lock-loss path (get_or_create recreates default
    # to is_locked=False, which would silently drop the lock).
    from core.services.timetable_validation import is_lock_enforcement_enabled

    auto_placements = SectionPlacement.objects.filter(
        board=board, term_section__source_tag=AUTO_SECTION_SOURCE_TAG
    )
    if is_lock_enforcement_enabled():
        locked_sections = locked_physical_section_ids(board.scenario_id)
        auto_placements = auto_placements.exclude(term_section_id__in=locked_sections)
    ts_ids = set(auto_placements.values_list("term_section_id", flat=True))
    auto_placements.delete()
    for ts_id in ts_ids:
        TermSectionMeeting.objects.filter(term_section_id=ts_id).delete()

    scenario = board.scenario

    budget_map = {
        (b.course_key or b.course_code): b
        for b in ScenarioSectionBudget.objects.filter(
            scenario=scenario, programme_term=board.nominal_term
        )
    }

    from core.services.course_instructor_assignment import apply_primary_instructor
    from core.services.section_home_plan import chairs_by_section

    chairs = chairs_by_section(scenario.id)
    for p in result["placements"]:
        code = p["course_code"]
        display_code = p.get("display_code", code)
        budget = budget_map.get(code)
        cap = budget.max_per_section if budget else 40

        ts, created = TermSection.objects.get_or_create(
            scenario=scenario,
            course_key=code,
            section=p["section"],
            defaults={
                "course_code": display_code,
                "course_number": display_code,
                "course_name": p.get("course_name")
                or (budget.course_name if budget else display_code),
                "available_capacity": chairs.get((code, p["section"]), cap),
                "source_tag": AUTO_SECTION_SOURCE_TAG,
            },
        )
        if not created:
            # A reused label keeps no meeting rows of its earlier pattern (the
            # greedy's rule: timetable_autoplace, the same helper).
            _drop_stale_workspace_meetings(ts, scenario.id)
        if (
            is_lock_enforcement_enabled()
            and SectionPlacement.objects.filter(term_section=ts, is_locked=True).exists()
        ):
            continue
        for m in p["meetings"]:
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

        # Re-fan the primary instructor onto the freshly recreated meeting rows
        # (recreated above with a blank instructor). Without this, a CP-SAT-backed
        # build drops the greedy write-through and the Instructors export sheet
        # goes blank.
        apply_primary_instructor(ts, scenario, board, display_code)

    rejections = _persist_guard_rejections(board, guard_before, preserve_teacher_quality=False)
    if rejections:
        transaction.set_rollback(True)
        result.update(
            persist_rolled_back=True,
            rollback_reasons=rejections,
            attempted_placed=result.get("placed", 0),
            placed=0,
        )
        return result
    result["instructor_clash_backstop"] = verify_persisted_scenario(
        board.scenario_id, context="board_cpsat_solver"
    )

    return result


def solve_and_persist_board(
    board_id: int, time_limit_seconds: float = 10.0, max_model_elements: int | None = None
) -> dict:
    """Solve and persist placements, then assign rooms.

    The instructor-clash backstop runs inside ``persist_solver_result`` (the
    writer), so it covers this wrapper and the direct callers in
    ``timetable_autoplace`` alike.
    """
    result = solve_board(board_id, time_limit_seconds, max_model_elements=max_model_elements)
    persist_solver_result(board_id, result)
    from core.services.timetable_rooming import assign_rooms_to_board
    from core.services.timetable_validation import is_lock_enforcement_enabled

    assign_rooms_to_board(board_id, respect_locked=is_lock_enforcement_enabled())
    return result


@_within_model_budget(improved=False)
def solve_board_with_hints(
    board_id: int,
    greedy_placements: list[dict],
    time_limit_seconds: float = 8.0,
) -> dict:
    """Solve board with CP-SAT, warm-started from greedy placements.

    Accepts greedy results and feeds them as hints so the solver converges
    faster.  Returns the same shape as ``solve_board`` plus an
    ``"improved"`` flag indicating whether CP-SAT beat the greedy baseline.
    """
    # --- build model identically to solve_board ---
    try:
        board = DeliveryBoard.objects.select_related("scenario").get(id=board_id)
    except DeliveryBoard.DoesNotExist:
        return {"status": "error", "placed": 0, "placements": [], "objective": 0, "improved": False}

    scenario = board.scenario
    # placeable_slots: the three evening windows exist so an ONLINE class can be drawn on the grid; they consume no room. Every AUTOMATIC placer must filter them out or it will book a room at 15:50/17:40/19:30 (manual placement is deliberately still allowed).
    slot_config = placeable_slots(scenario.slot_config or DEFAULT_SLOTS)
    lab_slot_config = placeable_slots(scenario.lab_slot_config or DEFAULT_LAB_SLOTS)

    budgets = list(
        ScenarioSectionBudget.objects.filter(
            scenario=scenario,
            programme_term=board.nominal_term,
        ).order_by("-total_demand")
    )
    if not budgets:
        return {
            "status": "optimal",
            "placed": 0,
            "placements": [],
            "objective": 0,
            "improved": False,
        }

    online_codes = OnlineCourseLookup().codes_for_board(board)

    from core.services.timetable_validation import blocked_slot_keys

    blocked_set = blocked_slot_keys(scenario.blocked_slots)
    slots_75 = []
    slots_lab = []
    for day_idx, day in enumerate(WEEKDAYS):
        for s_idx, s in enumerate(slot_config):
            if (day, s["start"]) in blocked_set:
                continue
            mask = _time_mask(day, s["start"], s["end"])
            start_min = _to_min(s["start"])
            slots_75.append((day_idx, s_idx, day, s["start"], s["end"], mask, start_min))
        for s_idx, s in enumerate(lab_slot_config):
            if (day, s["start"]) in blocked_set:
                continue
            mask = _time_mask(day, s["start"], s["end"])
            start_min = _to_min(s["start"])
            slots_lab.append((day_idx, s_idx, day, s["start"], s["end"], mask, start_min))

    def get_options(duration: int):
        return slots_75 if duration <= 75 else slots_lab

    # TIMETABLE_ONLINE_EVENING_WINDOWS: an online section's only options ([] with
    # the flag off or without an online course; a scenario without a drawable
    # window keeps today's options).
    window_opts = _online_window_options(scenario, online_codes, blocked_set)

    sections: list[dict] = []
    for budget in budgets:
        code = budget.course_key or budget.course_code
        display_code = budget.course_code
        cr = budget.credit_hours or 3
        policy = get_course_meeting_policy(display_code, code)
        pattern = get_meeting_pattern(cr, code, meeting_pattern=budget.meeting_pattern)
        # A meeting policy wins over a configured weekly shape, as in the pattern.
        shape = None if policy is not None else shape_for(budget.meeting_pattern, cr)
        bundles = (
            meeting_options_for_policy(
                policy,
                blocked_slots=scenario.blocked_slots or [],
                slots=[*slot_config, *lab_slot_config],
            )
            if policy is not None
            else None
        )
        labels = board_names_to_place(board, code, budget.planned_sections)
        for position, label in enumerate(labels):
            sections.append(
                {
                    "code": code,
                    "display_code": display_code,
                    "course_name": budget.course_name or display_code,
                    "label": label,
                    "pattern": pattern,
                    "meeting_policy": policy,
                    # English bundle plan (D19): a planned English section's
                    # bundles narrow to its planned one (timetable_english_plan).
                    "bundles": (
                        bundles if bundles is None else restrict_to_plan(code, position, bundles)
                    ),
                    "is_online": normalise_course_code(display_code) in online_codes,
                    "online_windows": (
                        window_opts
                        if window_opts
                        and policy is None
                        and normalise_course_code(display_code) in online_codes
                        else None
                    ),
                    "capacity": budget.max_per_section,
                    # Objective 3b's meetings for a configured shape: all of them
                    # (None keeps the default rule, see _consistent_meetings).
                    "consistent_meetings": tuple(range(len(pattern))) if shape else None,
                }
            )

    if not sections:
        return {
            "status": "optimal",
            "placed": 0,
            "placements": [],
            "objective": 0,
            "improved": False,
        }

    availability, restrict, least = _availability_domains(
        scenario, sections, budgets, slot_config, lab_slot_config
    )

    num_slots = len(slot_config)
    model = BudgetedCpModel()

    assign = []
    sec_options = []
    for i, sec in enumerate(sections):
        sec_assign = []
        sec_opts = []
        for m_idx, duration in enumerate(sec["pattern"]):
            options = _scoped_meeting_options(sec, m_idx, get_options(duration))
            if i in restrict:
                options = [
                    o
                    for o in options
                    if not meetings_blocked(
                        availability, restrict[i], [(o[0], o[6], _option_end_min(o))]
                    )
                ]
            if not options:
                return {
                    "status": "infeasible",
                    "placed": 0,
                    "placements": [],
                    "objective": 0,
                    "improved": False,
                }
            m_assign = []
            for o_idx, _opt in enumerate(options):
                var = model.new_bool_var(f"a_{i}_{m_idx}_{o_idx}")
                m_assign.append(var)
            sec_assign.append(m_assign)
            sec_opts.append(options)
            model.add_exactly_one(m_assign)
        assign.append(sec_assign)
        sec_options.append(sec_opts)

    _link_weekly_bundles(model, sections, assign)
    _add_instructor_constraints(model, board, sections, sec_options, assign)
    _add_fewest_forbidden(model, availability, least, sec_options, assign)

    # Hard: all-different days per section
    for i, sec in enumerate(sections):
        if len(sec["pattern"]) <= 1:
            continue
        for m_a in range(len(sec["pattern"])):
            for m_b in range(m_a + 1, len(sec["pattern"])):
                for oa, opt_a in enumerate(sec_options[i][m_a]):
                    for ob, opt_b in enumerate(sec_options[i][m_b]):
                        if opt_a[0] == opt_b[0]:
                            model.add(assign[i][m_a][oa] + assign[i][m_b][ob] <= 1)

    # Build overlap matrix for soft penalties (NOT hard constraints)
    from core.services.timetable_overlap import (
        build_overlap_matrix as _bom,
    )
    from core.services.timetable_overlap import (
        shared_student_count as _ssc,
    )

    board_courses_h = {sec["code"] for sec in sections}
    overlap_matrix_h = _bom(scenario.id, board_courses_h)
    # Student overlap is SOFT — added in the objective section below

    # Hard: same course different sections don't overlap
    _forbid_same_course_overlaps(model, assign, sec_options, sections)

    # (0b) SOFT student-overlap time penalty (same as solve_board)
    penalties = []
    _add_same_course_adjacency_penalties(model, penalties, assign, sec_options, sections)
    for a_pos in range(len(sections)):
        for b_pos in range(a_pos + 1, len(sections)):
            code_a, code_b = sections[a_pos]["code"], sections[b_pos]["code"]
            if code_a == code_b:
                continue
            shared = _ssc(overlap_matrix_h, code_a, code_b)
            if shared == 0:
                continue
            w_overlap = shared * 5
            for m_a in range(len(sections[a_pos]["pattern"])):
                for m_b in range(len(sections[b_pos]["pattern"])):
                    opts_a = sec_options[a_pos][m_a]
                    opts_b = sec_options[b_pos][m_b]
                    for oa, opt_a in enumerate(opts_a):
                        for ob, opt_b in enumerate(opts_b):
                            if opt_a[5] & opt_b[5]:
                                both = model.new_bool_var(
                                    f"so_{a_pos}_{m_a}_{oa}_{b_pos}_{m_b}_{ob}"
                                )
                                model.add(
                                    assign[a_pos][m_a][oa] + assign[b_pos][m_b][ob] - 1 <= both
                                )
                                model.add(both <= assign[a_pos][m_a][oa])
                                model.add(both <= assign[b_pos][m_b][ob])
                                penalties.append(both * w_overlap)

    # Reserve locked-section occupancy (flag-gated) — same as solve_board.
    _add_locked_reservations(
        model,
        sections,
        sec_options,
        assign,
        _board_fixed_locked_meetings(board),
        overlap_matrix_h,
        penalties,
    )

    # Soft: gap penalties weighted by real student overlap
    for a_pos in range(len(sections)):
        for b_pos in range(a_pos + 1, len(sections)):
            code_a, code_b = sections[a_pos]["code"], sections[b_pos]["code"]
            if code_a == code_b:
                continue
            shared = _ssc(overlap_matrix_h, code_a, code_b)
            if shared == 0:
                continue
            if sections[a_pos]["is_online"] or sections[b_pos]["is_online"]:
                continue
            w = min(shared, 30)
            for m_a in range(len(sections[a_pos]["pattern"])):
                for m_b in range(len(sections[b_pos]["pattern"])):
                    opts_a = sec_options[a_pos][m_a]
                    opts_b = sec_options[b_pos][m_b]
                    day_pairs: dict[int, list[tuple]] = defaultdict(list)
                    for oa, opt_a in enumerate(opts_a):
                        day_pairs[opt_a[0]].append(("a", oa, opt_a))
                    for ob, opt_b in enumerate(opts_b):
                        day_pairs[opt_b[0]].append(("b", ob, opt_b))
                    for _day_idx, entries in day_pairs.items():
                        a_entries = [(oa, opt) for side, oa, opt in entries if side == "a"]
                        b_entries = [(ob, opt) for side, ob, opt in entries if side == "b"]
                        for oa, opt_a in a_entries:
                            for ob, opt_b in b_entries:
                                start_a, end_a = opt_a[6], _to_min(opt_a[4])
                                start_b, end_b = opt_b[6], _to_min(opt_b[4])
                                gap = (start_b - end_a) if start_a < start_b else (start_a - end_b)
                                if gap <= 15:
                                    continue
                                crosses = (end_a <= MIDDAY_BOUNDARY < start_b) or (
                                    end_b <= MIDDAY_BOUNDARY < start_a
                                )
                                if crosses:
                                    gap = int(gap * 1.5)
                                both = model.new_bool_var(
                                    f"g_{a_pos}_{m_a}_{oa}_{b_pos}_{m_b}_{ob}"
                                )
                                model.add(
                                    assign[a_pos][m_a][oa] + assign[b_pos][m_b][ob] - 1 <= both
                                )
                                model.add(both <= assign[a_pos][m_a][oa])
                                model.add(both <= assign[b_pos][m_b][ob])
                                penalties.append(both * gap * w)

    for i, sec in enumerate(sections):
        if not sec["is_online"] or sec.get("online_windows"):
            continue
        for m_idx in range(len(sec["pattern"])):
            for o_idx, opt in enumerate(sec_options[i][m_idx]):
                early_penalty = max(0, (num_slots - 1 - opt[1])) * 5
                penalties.append(assign[i][m_idx][o_idx] * early_penalty)

    for i, sec in enumerate(sections):
        if len(sec["pattern"]) <= 1:
            continue
        w = 2  # uniform (no S1 priority)
        for m_idx in range(len(sec["pattern"])):
            for o_idx, opt in enumerate(sec_options[i][m_idx]):
                penalties.append(assign[i][m_idx][o_idx] * opt[1] * w)

    # 3b: heavy penalty for meetings at DIFFERENT slot indices (_consistent_meetings)
    for i, sec in enumerate(sections):
        lecture_meetings = _consistent_meetings(sec)
        if len(lecture_meetings) <= 1:
            continue
        w = 10  # uniform (no S1 priority)
        for a_pos in range(len(lecture_meetings)):
            for b_pos in range(a_pos + 1, len(lecture_meetings)):
                m_a = lecture_meetings[a_pos]
                m_b = lecture_meetings[b_pos]
                opts_a = sec_options[i][m_a]
                opts_b = sec_options[i][m_b]
                for oa, opt_a in enumerate(opts_a):
                    for ob, opt_b in enumerate(opts_b):
                        if opt_a[1] != opt_b[1]:
                            diff = abs(opt_a[1] - opt_b[1])
                            both = model.new_bool_var(f"tdiff_{i}_{m_a}_{oa}_{m_b}_{ob}")
                            model.add(assign[i][m_a][oa] + assign[i][m_b][ob] - 1 <= both)
                            model.add(both <= assign[i][m_a][oa])
                            model.add(both <= assign[i][m_b][ob])
                            penalties.append(both * diff * w)

    # (4) Day spacing: penalize consecutive-day meetings for the same section
    spread_weight = get_section_day_spread_weight() if is_section_day_spread_enabled() else 0
    for i, sec in enumerate(sections):
        if len(sec["pattern"]) <= 1:
            continue
        w = _consecutive_day_weight(sec, spread_weight)
        for m_a in range(len(sec["pattern"])):
            for m_b in range(m_a + 1, len(sec["pattern"])):
                opts_a = sec_options[i][m_a]
                opts_b = sec_options[i][m_b]
                for oa, opt_a in enumerate(opts_a):
                    for ob, opt_b in enumerate(opts_b):
                        day_gap = abs(opt_a[0] - opt_b[0])
                        if day_gap == 1:
                            both = model.new_bool_var(f"consec_{i}_{m_a}_{oa}_{m_b}_{ob}")
                            model.add(assign[i][m_a][oa] + assign[i][m_b][ob] - 1 <= both)
                            model.add(both <= assign[i][m_a][oa])
                            model.add(both <= assign[i][m_b][ob])
                            penalties.append(both * w)

    if is_section_day_spread_enabled():
        _add_day_run_penalties(model, sections, sec_options, assign, penalties)

    if penalties:
        model.minimize(sum(penalties))

    # ── Warm-start hints from greedy placements ─────────────────
    greedy_lookup: dict[tuple[str, str], list[dict]] = {
        (gp["course_code"], gp["section"]): gp.get("meetings", []) for gp in greedy_placements
    }

    for i, sec in enumerate(sections):
        meetings = greedy_lookup.get((sec["code"], sec["label"]))
        if not meetings:
            continue
        for m_idx, meeting in enumerate(meetings):
            if m_idx >= len(sec["pattern"]):
                break
            for o_idx, opt in enumerate(sec_options[i][m_idx]):
                if opt[2] == meeting["day"] and opt[3] == meeting["start"]:
                    model.add_hint(assign[i][m_idx][o_idx], 1)
                    break

    # ── Solve ───────────────────────────────────────────────────
    solver = cp_model.CpSolver()
    solver.parameters.max_time_in_seconds = time_limit_seconds
    solver.parameters.num_workers = cpsat_workers()
    solver.parameters.random_seed = seed_for(f"classic:cpsat-hinted:{_board_seed_scope(board)}")
    det_limit = deterministic_limit(
        solver, time_limit_seconds, "TIMETABLE_CPSAT_PLACEMENT_DETERMINISTIC_PER_SECOND"
    )

    status = solver.solve(model)
    record_cpsat_stop(
        "cpsat_hinted", status, solver, wall_limit=time_limit_seconds, det_limit=det_limit
    )
    status_map = {
        cp_model.OPTIMAL: "optimal",
        cp_model.FEASIBLE: "feasible",
        cp_model.INFEASIBLE: "infeasible",
    }
    status_str = status_map.get(status, "timeout")

    if status_str in ("infeasible", "timeout"):
        return {
            "status": status_str,
            "placed": 0,
            "placements": [],
            "objective": 0,
            "improved": False,
        }

    placements = []
    for i, sec in enumerate(sections):
        meetings = []
        for m_idx in range(len(sec["pattern"])):
            for o_idx, opt in enumerate(sec_options[i][m_idx]):
                if solver.value(assign[i][m_idx][o_idx]):
                    meetings.append({"day": opt[2], "start": opt[3], "end": opt[4]})
                    break
        placements.append(
            {
                "course_code": sec["code"],
                "display_code": sec["display_code"],
                "course_name": sec.get("course_name", sec["display_code"]),
                "section": sec["label"],
                "meetings": meetings,
                "is_online": sec["is_online"],
            }
        )

    obj = int(solver.objective_value) if penalties else 0
    greedy_count = len(greedy_placements)
    return {
        "status": status_str,
        "placed": len(placements),
        "placements": placements,
        "objective": obj,
        "improved": len(placements) >= greedy_count,
        "placed_vs_greedy": len(placements) - greedy_count,
        **_availability_report(availability, least, sections, placements),
    }


def solve_scenario(
    scenario_id: int, time_limit_seconds: float = 5.0, max_model_elements: int | None = None
) -> dict:
    """Solve all boards in a scenario."""
    boards = DeliveryBoard.objects.filter(scenario_id=scenario_id).order_by("display_order")
    results = {}
    total_placed = 0
    for board in boards:
        r = solve_and_persist_board(
            board.id, time_limit_seconds, max_model_elements=max_model_elements
        )
        results[board.label] = r
        total_placed += r.get("placed", 0)
    return {"boards": results, "total_placed": total_placed}
