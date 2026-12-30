"""In-place repair of pre-existing instructor daily-session-cap violations.

The structural cap (see ``is_instructor_daily_cap_enabled``) guarantees the
solver never *creates* a day with more than the cap of an instructor's sessions.
But a board built before the cap existed — or hand-edited, or polished by the
per-board SA stage — can already hold a violation (e.g. scenario 627: one
instructor with 4 Monday sessions split across two term boards). This pass
detects each over-cap ``(instructor, day)`` SCENARIO-WIDE (an instructor is one
person regardless of which term/board they teach in) and removes the excess.

The cap WINS against students (the locked spec): the repair will compact an
instructor's overloaded day even at a student cost. But it minimises that cost —
for each excess session it enumerates every cap-satisfying option (relocate to a
feasible alternative slot, or unplace the session) and picks the one with the
BEST resulting student score (lexicographic positions 0-5). A slot that costs
students nothing is taken immediately; only if every option regresses students
is the least-bad one chosen.

Guarantees:
- **Scenario-wide** — counts an instructor's sessions across every board.
- **Locks respected** — locked placements are never moved or deleted; a wholly
  locked overload is reported under ``locked_blocked`` for manual action.
- **Hard constraints kept** — a relocation never creates an instructor clash, a
  same-course overlap, a second same-day meeting for a section, lands on a
  blocked slot, or pushes another day over cap.
- **PR29 re-fan** — every touched section is re-fanned via
  ``apply_primary_instructor`` and its board re-roomed.

No-op (and zero DB work) when the cap flag is off.
"""

from __future__ import annotations

import logging
import time
from collections.abc import Iterable, Mapping
from typing import Any, cast

from django.db import transaction

from core.models import SectionPlacement, TermSection, TimetableScenario
from core.models import TermSectionMeeting as _TSM
from core.services.course_identity import course_display_code
from core.services.course_instructor_assignment import (
    apply_primary_instructor as _apply_course_instructor,
)
from core.services.timetable_autoplace import (
    DEFAULT_LAB_SLOTS,
    DEFAULT_SLOTS,
    WEEKDAYS,
    placeable_slots,
)
from core.services.timetable_board_persistence import (
    external_shared_section_ids,
    locked_physical_section_ids,
)
from core.services.timetable_constraints import days_form_day_run
from core.services.timetable_course_policy import get_course_meeting_policy
from core.services.timetable_flags import (
    is_english_access_rule_enabled,
    is_section_day_spread_enabled,
)
from core.services.timetable_instructor_availability import (
    availability_for,
    meetings_blocked,
    online_exemption,
    rule_ids,
    section_online_exempt,
)
from core.services.timetable_online import OnlineCourseLookup
from core.services.timetable_online_windows import active_online_windows
from core.services.timetable_optimisation_policy import english_access_rule_count
from core.services.timetable_pr4_instructor import (
    get_instructor_daily_cap,
    is_instructor_clash_enabled,
    is_instructor_daily_cap_enabled,
)
from core.services.timetable_rooming import assign_rooms_to_board
from core.services.timetable_section_holders import holders_in_force, may_meet
from core.services.timetable_validation import is_lock_enforcement_enabled
from core.services.timetable_work_budget import WALL_CEILING, record_search_stop

logger = logging.getLogger(__name__)


def _to_min(hhmm: str) -> int:
    try:
        h, m = hhmm.split(":", 1)
        return int(h) * 60 + int(m)
    except (ValueError, AttributeError):
        return -1


def _day_idx(day_str: str) -> int:
    up = (day_str or "").upper()
    return WEEKDAYS.index(up) if up in WEEKDAYS else -1


def _repair_slot_domain(
    scenario: TimetableScenario,
    placement: SectionPlacement,
    online_lookup: OnlineCourseLookup,
) -> list[tuple[str, str]]:
    """Preserve physical delivery and exact contact minutes during hard repair.

    Programme delivery comes from the same per-board resolver as rooming and
    generation, independently of any optional gap-scoring feature flag.
    """
    duration = _to_min(placement.end_time) - _to_min(placement.start_time)
    if get_course_meeting_policy(_display_code(placement.term_section)):
        # These domains are for individual sessions. Whole English alternatives
        # are evaluated by the bundle neighbourhood before hard clash repair.
        return []
    online = online_lookup.is_online_course_for_board(
        placement.board, _display_code(placement.term_section)
    )
    if online:
        # Remote repair never falls back to a campus grid. It needs explicit
        # online windows configured by the owner -- or, with
        # TIMETABLE_ONLINE_EVENING_WINDOWS on, the scenario's drawable online
        # windows (the defaults' Online 1-3 when its columns are the defaults).
        lecture = cast(list[dict[str, Any]], scenario.slot_config) or []
        lab = cast(list[dict[str, Any]], scenario.lab_slot_config) or []
        slots = active_online_windows(scenario.slot_config, scenario.lab_slot_config) or [
            slot for slot in [*lecture, *lab] if slot.get("online_only")
        ]
    else:
        slots = (
            placeable_slots(
                cast(list[dict[str, Any]], scenario.lab_slot_config or DEFAULT_LAB_SLOTS)
            )
            if duration > 75
            else placeable_slots(cast(list[dict[str, Any]], scenario.slot_config or DEFAULT_SLOTS))
        )
    return list(
        dict.fromkeys(
            (slot["start"], slot["end"])
            for slot in slots
            if _to_min(slot["end"]) - _to_min(slot["start"]) == duration
        )
    )


def _availability_guard(availability, online_lookup, copies_by_id, instr_ids, course_online=None):
    """``(placement, day, start, end) -> True`` when moving ``placement`` there
    would put it in a cell its charged teacher may not teach
    (``TIMETABLE_INSTRUCTOR_AVAILABILITY``); None while no rule binds.

    The one online exemption (fix plan D-A, ``section_online_exempt``): a
    meeting online on every board it sits on AND, for a budgeted course, on
    every board of its term (``course_online``: planner course key -> bool, None
    without a budget; the scope's ``online_exemption(...).course_online_everywhere``)
    is never bound. The ruled ids of a placement are worked out once (its
    teachers do not change in a repair).
    """
    if not availability:
        return None
    ruled_by_pk: dict[object, tuple[int, ...]] = {}

    def ruled(placement) -> tuple[int, ...]:
        key = placement.pk
        if key not in ruled_by_pk:
            copies = copies_by_id.get(placement.pk) or [placement]
            section = placement.term_section
            exempt = section_online_exempt(
                [
                    online_lookup.is_online_course_for_board(
                        copy.board, _display_code(copy.term_section)
                    )
                    for copy in copies
                ],
                course_online(section.course_key or section.course_code)
                if course_online is not None
                else None,
            )
            ruled_by_pk[key] = () if exempt else rule_ids(availability, instr_ids(placement))
        return ruled_by_pk[key]

    def into_blocked(placement, day: str, start: str, end: str) -> bool:
        ids = ruled(placement)
        return bool(ids) and meetings_blocked(
            availability, ids, [(_day_idx(day), _to_min(start), _to_min(end))]
        )

    return into_blocked


def _display_code(section: TermSection) -> str:
    return course_display_code(section.course_key, section.course_code, section.course_number)


def _offering_key(section: TermSection) -> str:
    """Stable offering identity for occupancy; split code prefixes are not IDs."""
    return section.course_key or _display_code(section)


def _move_makes_day_run(p, day2: str, section_days: dict[int, set[str]]) -> bool:
    """True iff moving ``p`` to ``day2`` leaves its section newly on three
    consecutive weekdays (``TIMETABLE_SECTION_DAY_SPREAD``; callers read the flag).

    ``section_days`` holds each section's distinct days; the callers never offer a
    day the section already uses, so three distinct days mean exactly three
    meetings. A run the section already had does not count; a meeting-policy
    course fixes its own days and is exempt.
    """
    current = (p.day or "").upper()
    days = section_days.get(p.term_section_id, set())
    if current not in days or get_course_meeting_policy(_display_code(p.term_section)):
        return False
    return not days_form_day_run(days) and days_form_day_run((days - {current}) | {day2})


def _prefer_no_day_run(candidates, makes_run, enabled: bool):
    """Yield the candidates that create no day run; only when there are none, the
    ones that do.

    These repairs fix HARD violations (an instructor over the cap or double-booked),
    so the day-run rule must never be the reason a session is left unrepaired or
    unplaced. With the flag off it is the identity (same order, still lazy).
    """
    if not enabled:
        yield from candidates
        return
    free: list = []
    forced: list = []
    for candidate in candidates:
        (forced if makes_run(candidate) else free).append(candidate)
    yield from free or forced


def _physical_groups(rows):
    """Count a shared meeting once and retain all copies for atomic writes."""
    groups = {}
    for row in rows:
        key = (row.term_section_id, row.day.upper(), row.start_time, row.end_time)
        groups.setdefault(key, []).append(row)
    representatives = []
    copies_by_id = {}
    for copies in groups.values():
        representative = next((row for row in copies if row.is_locked), copies[0])
        representatives.append(representative)
        copies_by_id[representative.pk] = copies
    return representatives, copies_by_id


def _physical_states(states):
    for state in states:
        state.meetings = list({(m.day, m.start_min, m.end_min): m for m in state.meetings}.values())
    return states


def _divergent_shared_sections(copies_by_id):
    signatures = {}
    for copies in copies_by_id.values():
        for row in copies:
            signatures.setdefault(row.term_section_id, {}).setdefault(row.board_id, set()).add(
                (row.day.upper(), row.start_time, row.end_time)
            )
    return {
        section_id
        for section_id, boards in signatures.items()
        if len({frozenset(slots) for slots in boards.values()}) > 1
    }


def _assign_repaired_rooms(scenario_id, touched_boards, copies_by_id):
    """Shared copies reserve one strict room, including locks on any board."""
    if not any(
        len(copies) > 1 and any(row.board_id in touched_boards for row in copies)
        for copies in copies_by_id.values()
    ):
        for board_id in touched_boards:
            assign_rooms_to_board(board_id, respect_locked=True)
        return
    from core.services.timetable_recovery_rooming import build_recovery_room_evaluator
    from core.services.timetable_secondary_recovery_runner import (
        _persist_exact_room_result,
        _sync_recovered_meetings,
    )

    rows = list(SectionPlacement.objects.filter(board__scenario_id=scenario_id).values())
    meetings = list(_TSM.objects.filter(term_section__scenario_id=scenario_id).values())
    evaluator = build_recovery_room_evaluator(scenario_id)
    room_result = evaluator(None)
    _persist_exact_room_result(scenario_id, room_result, rows)
    _sync_recovered_meetings(rows, meetings, room_result, scenario_id=scenario_id)


#: The mandatory repairs whose reports carry ``english_access_delta``, keyed as
#: the optimiser stores them in its result.
MANDATORY_REPAIR_STAGES = (
    "instructor_cap_repair",
    "instructor_clash_repair",
    "instructor_availability_repair",
)


def _harm_key(evaluation) -> tuple:
    """A mandatory repair's least-harm key (docs/ENGLISH-ACCESS-DOR.md D.17):
    ``(V,) + lexicographic score`` while the English access rule is on, the score
    alone with it off (exactly the key before the rule), ``()`` with no
    evaluation (no student profiles). V is read from the evaluation's own band
    (``english_access_rule_count``): the hard rule being repaired still wins,
    since only its legal choices are ranked."""
    if evaluation is None:
        return ()
    score = tuple(evaluation.lexicographic_score)
    if not is_english_access_rule_enabled():
        return score
    return (english_access_rule_count(evaluation), *score)


def _record_english_access(report: dict, before, after, *, nested: int = 0) -> None:
    """``report['english_access_delta']``: V after the repair minus V before it,
    plus ``nested`` (the delta of the bundle pass the repair ran first). Only
    with the rule on, so the report is exactly as before with it off. A rise is
    never rolled back: the hard rule wins (D.20)."""
    if not is_english_access_rule_enabled():
        return
    report["english_access_delta"] = (
        english_access_rule_count(after) - english_access_rule_count(before) + int(nested)
    )


def _nested_english_access_delta(report: dict) -> int:
    return int((report.get("weekly_pattern_search") or {}).get("english_access_delta") or 0)


def mandatory_repair_english_access_rises(result: dict) -> dict[str, int]:
    """Per mandatory repair stage in an optimiser ``result``, the English access
    measure V it raised (``english_access_delta`` > 0 only; D.20)."""
    rises = {}
    for stage in MANDATORY_REPAIR_STAGES:
        delta = int((result.get(stage) or {}).get("english_access_delta") or 0)
        if delta > 0:
            rises[stage] = delta
    return rises


def record_mandatory_repair_english_access(result: dict) -> dict[str, int]:
    """Write ``result['english_access']['raised_by_mandatory_repairs']`` (D.20):
    what each mandatory repair raised V by, kept, never rolled back. A no-op with
    the rule off. Returns the per-stage rises."""
    rises = mandatory_repair_english_access_rises(result)
    if is_english_access_rule_enabled():
        band = result.get("english_access")
        if not isinstance(band, dict):
            band = result["english_access"] = {}
        band["raised_by_mandatory_repairs"] = rises
    return rises


def _may_meet(p: SectionPlacement, q: SectionPlacement) -> bool:
    """Whether the sections of two placements of one course may stand at one time:
    never, except for two teachers with the same-time rule in force."""
    if holders_in_force() is None:
        return False
    ids = [
        f"{section.course_key or section.course_code}_{section.section}"
        for section in (p.term_section, q.term_section)
    ]
    return may_meet(*ids)


def _course_cell_taken(
    p: SectionPlacement,
    day2: str,
    s2: str,
    e2: str,
    course_slots: Mapping[str, set[tuple[str, str]]],
    placements: Iterable[SectionPlacement],
) -> bool:
    """Whether a section of ``p``'s course keeps ``p`` off the cell: one starts
    there. With the same-time rule in force it is asked of the live placements
    (a cell may hold two sections then): one that ``p``'s section may not meet
    overlaps the cell, on any board."""
    course = _offering_key(p.term_section)
    if holders_in_force() is None:
        return (day2, s2) in course_slots.get(course, set())
    start, end = _to_min(s2), _to_min(e2)
    return any(
        q is not p
        and (q.day or "").upper() == day2
        and _to_min(q.start_time) < end
        and start < _to_min(q.end_time)
        and _offering_key(q.term_section) == course
        and not _may_meet(p, q)
        for q in placements
    )


def _creates_board_interval_overlap(p, day2, s2_min, e2_min, iid_set, placements, instr_ids_fn):
    """True if relocating ``p`` to ``[s2_min, e2_min)`` on ``day2`` would create a
    same-course-same-board OR same-instructor INTERVAL overlap (with the same-time
    rule in force, two sections of one course may overlap when different people
    hold them).

    The candidate generators key occupancy on the exact START time ``(day, start)``,
    but the board conflict metric (``detect_board_conflicts``) counts INTERVAL
    overlap. The lecture grid (e.g. 10:30-11:45) and the lab grid (09:00-10:40)
    interleave, so a sibling/instructor session at a *different* start can still
    overlap a candidate slot in time — an exact-start guard misses it and the
    relocation manufactures a ``same_board_overlaps`` the safety gate then rolls
    back. This checks the LIVE placement objects (mutated in place by ``_relocate``),
    so it already reflects every move applied so far this pass.
    """
    day2u = (day2 or "").upper()
    course = _offering_key(p.term_section)
    bid = p.board_id
    for q in placements:
        if q is p or (q.day or "").upper() != day2u:
            continue
        qs, qe = _to_min(q.start_time), _to_min(q.end_time)
        if s2_min >= qe or e2_min <= qs:
            continue  # disjoint in time
        if q.board_id == bid and _offering_key(q.term_section) == course and not _may_meet(p, q):
            return True  # sibling section of the same course overlaps on this board
        if iid_set and (instr_ids_fn(q) & iid_set):
            return True  # the instructor is double-booked across the overlap
    return False


def repair_instructor_daily_overloads(scenario_id: int) -> dict:
    """Detect and repair instructor daily-session-cap violations across a whole
    scenario (every board). Returns a report dict."""
    report: dict = {
        "enabled": False,
        "detected": [],
        "repaired": [],
        "unplaced": [],
        "locked_blocked": [],
        "remaining_violations": 0,
        "student_score_before": None,
        "student_score_after": None,
    }
    if not is_instructor_daily_cap_enabled():
        return report
    report["enabled"] = True

    from core.services.timetable_candidate_eval import evaluate_generated_timetable_candidate
    from core.services.timetable_flags import is_tiered_objective_enabled
    from core.services.timetable_optimizer_v2 import (
        build_course_rigidity_for_scenario,
        build_course_tier_map_for_scenario,
        build_section_instructor_map_for_scenario,
        build_section_states_for_scenario,
        build_student_profiles_for_scenario,
    )

    scenario = TimetableScenario.objects.get(id=scenario_id)
    day_spread_on = is_section_day_spread_enabled()
    cap = get_instructor_daily_cap()
    course_tiers = (
        build_course_tier_map_for_scenario(scenario_id) if is_tiered_objective_enabled() else None
    )
    cap_map = build_section_instructor_map_for_scenario(scenario_id)  # section_id -> frozenset[int]

    online_lookup = OnlineCourseLookup()
    blocked = {(d.upper(), st) for (d, st) in _blocked_keys(scenario)}

    placements = list(
        SectionPlacement.objects.filter(board__scenario_id=scenario_id)
        .exclude(day="")
        .select_related("term_section", "board")
    )
    placements, copies_by_id = _physical_groups(placements)
    external_ids = external_shared_section_ids(scenario_id)
    report["externally_owned_sections_frozen"] = sorted(external_ids)
    divergent_sections = _divergent_shared_sections(copies_by_id) | external_ids
    if is_lock_enforcement_enabled():
        # A lock anchors the whole physical week, including unflagged companions.
        divergent_sections |= locked_physical_section_ids(scenario_id)

    def _sid(p) -> str:
        ts = p.term_section
        return f"{ts.course_key or ts.course_code}_{ts.section}"

    def _instr_ids(p) -> frozenset:
        return cap_map.get(_sid(p), frozenset())

    # Teaching-time rules: never relocate a session INTO a cell its teacher may
    # not teach, and never unplace one because of a rule (owner decision G.2).
    into_blocked = _availability_guard(
        availability_for(scenario_id),
        online_lookup,
        copies_by_id,
        _instr_ids,
        course_online=online_exemption(scenario_id).course_online_everywhere,
    )

    # ── Scenario-wide occupancy, kept in sync as we apply moves ──
    count: dict[tuple[object, str], int] = {}
    section_days: dict[int, set[str]] = {}
    instr_slots: dict[object, set[tuple[str, str]]] = {}
    course_slots: dict[str, set[tuple[str, str]]] = {}
    for p in placements:
        day = (p.day or "").upper()
        section_days.setdefault(p.term_section_id, set()).add(day)
        course_slots.setdefault(_offering_key(p.term_section), set()).add((day, p.start_time))
        for iid in _instr_ids(p):
            count[(iid, day)] = count.get((iid, day), 0) + 1
            instr_slots.setdefault(iid, set()).add((day, p.start_time))

    detected = [
        {"instructor_id": iid, "day": day, "sessions": n}
        for (iid, day), n in sorted(count.items(), key=lambda kv: (-kv[1], str(kv[0])))
        if n > cap
    ]
    report["detected"] = detected
    if not detected:
        _record_english_access(report, None, None)
        return report

    # In-memory section states for student-impact scoring of candidate moves.
    states = _physical_states(build_section_states_for_scenario(scenario_id))
    sections_by_id = {s.section_id: s for s in states}
    profiles = build_student_profiles_for_scenario(scenario_id)
    rigidity = build_course_rigidity_for_scenario(scenario_id) if profiles else {}

    def _evaluate():
        if not profiles:
            return None
        return evaluate_generated_timetable_candidate(
            candidate_id="cap_repair",
            generated_sections=states,
            student_profiles=profiles,
            course_rigidity=rigidity,
            course_tiers=course_tiers,
        )

    def _meeting_idx(p):
        s = sections_by_id.get(_sid(p))
        if s is None:
            return None, None
        di, sm = _day_idx(p.day), _to_min(p.start_time)
        for i, m in enumerate(s.meetings):
            if m.day == di and m.start_min == sm:
                return s, i
        return s, None

    base_evaluation = _evaluate()
    # The least-harm key: (V,) + score with the English access rule on (D.17).
    baseline = _harm_key(base_evaluation)
    baseline_score = (
        tuple(base_evaluation.lexicographic_score) if base_evaluation is not None else ()
    )
    report["student_score_before"] = list(baseline_score) if baseline_score else None
    touched: dict[int, object] = {}
    touched_boards: set[int] = set()

    def _candidate_slots(p, iid_set, *, honour_availability: bool = True):
        """Yield structurally-feasible (day2, s2, e2) targets for ``p`` (never a
        cell its teacher may not teach unless ``honour_availability`` is off)."""
        from core.services.timetable_assignment_models import SectionMeeting  # noqa: F401

        slots = _repair_slot_domain(scenario, p, online_lookup)
        cur_section_days = section_days.get(p.term_section_id, set())
        cur_day = (p.day or "").upper()
        for day2 in WEEKDAYS:
            if day2 == cur_day or day2 in cur_section_days:
                continue
            if any(count.get((iid, day2), 0) >= cap for iid in iid_set):
                continue
            for s2, e2 in slots:
                if (day2, s2) in blocked:
                    continue
                if honour_availability and into_blocked and into_blocked(p, day2, s2, e2):
                    continue
                if any((day2, s2) in instr_slots.get(iid, set()) for iid in iid_set):
                    continue
                if _course_cell_taken(p, day2, s2, e2, course_slots, placements):
                    continue
                if _creates_board_interval_overlap(
                    p, day2, _to_min(s2), _to_min(e2), iid_set, placements, _instr_ids
                ):
                    continue
                yield day2, s2, e2

    with transaction.atomic():
        for entry in detected:
            iid, day = entry["instructor_id"], entry["day"]
            excess = count.get((iid, day), 0) - cap
            online_blocked = False
            availability_blocked = False
            day_ps = sorted(
                (
                    p
                    for p in placements
                    if p.pk is not None  # skip ghosts left by an earlier _unplace
                    and (p.day or "").upper() == day
                    and iid in _instr_ids(p)
                    and not p.is_locked
                    and p.term_section_id not in divergent_sections
                ),
                key=lambda p: p.start_time,
                reverse=True,
            )
            from core.services.timetable_assignment_models import SectionMeeting

            for p in day_ps:
                if excess <= 0:
                    break
                if get_course_meeting_policy(_display_code(p.term_section)):
                    continue  # Changing AM/PM cannot remove its required teaching day.
                iid_set = _instr_ids(p)
                copies = copies_by_id[p.pk]
                s, midx = _meeting_idx(p)
                orig_meeting = s.meetings[midx] if (s is not None and midx is not None) else None
                old = (day, p.start_time)

                # Prefer RELOCATION over unplacement, ALWAYS. A relocation keeps
                # the session on the board — every student keeps the class — while
                # still satisfying the cap; unplacing drops a class outright. The
                # two must NOT compete on student score: removing one meeting
                # perturbs student day-patterns *less* than moving it, so a score
                # contest is delete-biased and picks unplace even when free days
                # exist. That is the exact failure the registrar flagged — Nawaf's
                # 4th Thursday session dropped rather than moved to an empty Sun/
                # Mon/Wed. Among relocations we still choose the least-student-harm
                # slot (and short-circuit on the first zero-harm one). With the
                # English access rule on, harm is (V,) + score: the least English
                # access rise first, then the student score (D.17).
                best = None  # (harm key, kind, day2, s2, e2)
                for day2, s2, e2 in _prefer_no_day_run(
                    _candidate_slots(p, iid_set),
                    lambda c, p=p: _move_makes_day_run(p, c[0], section_days),
                    day_spread_on,
                ):
                    if orig_meeting is not None:
                        s.meetings[midx] = SectionMeeting(_day_idx(day2), _to_min(s2), _to_min(e2))
                        sc = _harm_key(_evaluate())
                        s.meetings[midx] = orig_meeting
                    else:
                        sc = _harm_key(_evaluate())
                    if best is None or sc < best[0]:
                        best = (sc, "relocate", day2, s2, e2)
                    if baseline and sc <= baseline:  # no harm — take it
                        break

                if best is None:
                    if into_blocked and any(
                        True for _slot in _candidate_slots(p, iid_set, honour_availability=False)
                    ):
                        # Every cap-relieving relocation is a time its teacher may
                        # not teach: keep the session and report the over-cap day,
                        # never unplace a class because of a rule.
                        report.setdefault("availability_blocked", []).append(
                            {
                                "section": f"{p.term_section.course_code} {p.term_section.section}",
                                "slot": f"{old[0]} {old[1]}",
                                "instructor_id": iid,
                            }
                        )
                        availability_blocked = True
                        continue
                    if online_lookup.is_online_course_for_board(
                        p.board, _display_code(p.term_section)
                    ):
                        # Remote delivery may have no configured legal alternative.
                        # Keep the session and report the remaining violation rather
                        # than changing modality or silently deleting its teaching.
                        online_blocked = True
                        continue
                    if availability_blocked:
                        # A rule already kept a session of this over-cap day
                        # (fix plan D-E): without that rule it would have been
                        # relocated and this one never tried, so never unplace
                        # here either. Keep it and report it with the first.
                        report["availability_blocked"].append(
                            {
                                "section": f"{p.term_section.course_code} {p.term_section.section}",
                                "slot": f"{old[0]} {old[1]}",
                                "instructor_id": iid,
                            }
                        )
                        continue
                    # No cap-satisfying, clash-free slot exists on ANY other day
                    # (all at cap, blocked, or overlapping). Only now unplace, as
                    # the documented last resort, so the hard cap still holds.
                    best = (None, "unplace", None, None, None)

                _, kind, day2, s2, e2 = best
                if kind == "relocate":
                    if orig_meeting is not None:
                        s.meetings[midx] = SectionMeeting(_day_idx(day2), _to_min(s2), _to_min(e2))
                    if len(copies) > 1:
                        _relocate(p, day2, s2, e2, copies=copies)
                    else:
                        _relocate(p, day2, s2, e2)
                    _shift_state(
                        p, old, (day2, s2), iid_set, count, section_days, instr_slots, course_slots
                    )
                    report["repaired"].append(
                        {
                            "section": f"{p.term_section.course_code} {p.term_section.section}",
                            "from": f"{old[0]} {old[1]}",
                            "to": f"{day2} {s2}",
                            "instructor_id": iid,
                        }
                    )
                else:
                    if orig_meeting is not None:
                        s.meetings.pop(midx)
                    if len(copies) > 1:
                        _unplace(p, copies=copies)
                    else:
                        _unplace(p)
                    _drop_state(p, old, iid_set, count, section_days, instr_slots, course_slots)
                    # _unplace deleted the row (p.pk is now None). Drop it from the
                    # working list so a LATER over-cap entry on the same day — which
                    # rebuilds day_ps from `placements` and whose instructor can
                    # share this section via union attribution — never re-selects
                    # this ghost (a .save()/.delete() on a pk=None instance raises
                    # ValueError and aborts the whole run), and so the interval
                    # guard stops treating its freed slot as occupied.
                    placements.remove(p)
                    report["unplaced"].append(
                        {
                            "section": f"{p.term_section.course_code} {p.term_section.section}",
                            "slot": f"{old[0]} {old[1]}",
                            "instructor_id": iid,
                        }
                    )
                touched[p.term_section_id] = p.board
                touched_boards.update(row.board_id for row in copies)
                excess -= 1
            if excess > 0:
                report["locked_blocked"].append(
                    {
                        "instructor_id": iid,
                        "day": day,
                        "excess": excess,
                        **(
                            {"reason": "no_online_slot_preserving_duration"}
                            if online_blocked
                            else {"reason": "instructor_unavailable_elsewhere"}
                            if availability_blocked
                            else {}
                        ),
                    }
                )

        # PR29: re-fan instructor name onto touched sections + re-room their boards.
        ts_by_id = {ts.id: ts for ts in TermSection.objects.filter(id__in=touched.keys())}
        for ts_id, board in touched.items():
            ts = ts_by_id.get(ts_id)
            if ts is not None:
                _apply_course_instructor(ts, scenario, board, _display_code(ts))
        _assign_repaired_rooms(scenario_id, touched_boards, copies_by_id)

    final_evaluation = _evaluate()
    report["student_score_after"] = (
        list(final_evaluation.lexicographic_score) if final_evaluation is not None else None
    )
    _record_english_access(report, base_evaluation, final_evaluation)
    report["remaining_violations"] = sum(e["excess"] for e in report["locked_blocked"])
    logger.info(
        "Instructor cap repair (scenario %d): %d relocated, %d unplaced, %d locked-blocked; "
        "student score %s -> %s",
        scenario_id,
        len(report["repaired"]),
        len(report["unplaced"]),
        len(report["locked_blocked"]),
        report["student_score_before"],
        report["student_score_after"],
    )
    return report


def repair_instructor_clashes(scenario_id: int) -> dict:
    """Detect and repair instructor clashes — an instructor double-booked at the
    same ``(day, start)`` anywhere in the scenario (e.g. teaching two different
    courses at once). Relocates one of each clashing pair to a feasible clash-free
    slot, eval-driven least-harm: never creates a new clash / same-course overlap /
    second same-day meeting for a section / blocked slot / daily-cap breach, and
    among feasible targets picks the one with the best student score. Locked
    placements are never moved. No-op when the clash flag is off."""
    report: dict = {
        "enabled": False,
        "detected": [],
        "repaired": [],
        "unplaced": [],
        "locked_blocked": [],
        "remaining_clashes": 0,
        "student_score_before": None,
        "student_score_after": None,
    }
    if not is_instructor_clash_enabled():
        return report
    report["enabled"] = True

    from core.services.timetable_assignment_models import SectionMeeting
    from core.services.timetable_candidate_eval import evaluate_generated_timetable_candidate
    from core.services.timetable_fixed_pattern_search import improve_fixed_course_patterns
    from core.services.timetable_flags import is_tiered_objective_enabled
    from core.services.timetable_optimizer_v2 import (
        build_course_rigidity_for_scenario,
        build_course_tier_map_for_scenario,
        build_section_instructor_map_for_scenario,
        build_section_states_for_scenario,
        build_student_profiles_for_scenario,
    )

    report["weekly_pattern_search"] = improve_fixed_course_patterns(
        scenario_id, repair_clashes=True
    )
    scenario = TimetableScenario.objects.get(id=scenario_id)
    day_spread_on = is_section_day_spread_enabled()
    cap_map = build_section_instructor_map_for_scenario(scenario_id)
    cap_on = is_instructor_daily_cap_enabled()
    cap = get_instructor_daily_cap() if cap_on else 10**9
    online_lookup = OnlineCourseLookup()
    blocked = {(d.upper(), st) for (d, st) in _blocked_keys(scenario)}

    placements = list(
        SectionPlacement.objects.filter(board__scenario_id=scenario_id)
        .exclude(day="")
        .select_related("term_section", "board")
    )

    # Board copies are the same physical session for clash/cap decisions.
    placements, copies_by_id = _physical_groups(placements)
    external_ids = external_shared_section_ids(scenario_id)
    report["externally_owned_sections_frozen"] = sorted(external_ids)
    divergent_sections = _divergent_shared_sections(copies_by_id) | external_ids
    if is_lock_enforcement_enabled():
        # A lock anchors the whole physical week, including unflagged companions.
        divergent_sections |= locked_physical_section_ids(scenario_id)

    def _sid(p):
        ts = p.term_section
        return f"{ts.course_key or ts.course_code}_{ts.section}"

    def _instr_ids(p):
        return cap_map.get(_sid(p), frozenset())

    def _physical_key(p: SectionPlacement) -> tuple[int, str, str, str]:
        return p.term_section_id, p.day.upper(), p.start_time, p.end_time

    # Teaching-time rules: no generator ever offers a cell the mover's teacher
    # may not teach; a mover left without a target stays a reported clash
    # (owner decision G.3).
    into_blocked = _availability_guard(
        availability_for(scenario_id),
        online_lookup,
        copies_by_id,
        _instr_ids,
        course_online=online_exemption(scenario_id).course_online_everywhere,
    )

    locked_physical = {_physical_key(p) for p in placements if p.is_locked}
    locked_sections = {p.term_section_id for p in placements if p.is_locked} | divergent_sections

    def _physical_locked(p: SectionPlacement) -> bool:
        return _physical_key(p) in locked_physical or p.term_section_id in divergent_sections

    # Count-based occupancy (a clash means >1 at a slot, which a set can't hold).
    slot_count: dict[tuple[object, str, str], int] = {}
    daily_count: dict[tuple[object, str], int] = {}
    section_days: dict[int, set[str]] = {}
    course_slots: dict[str, set[tuple[str, str]]] = {}
    for p in placements:
        day = (p.day or "").upper()
        section_days.setdefault(p.term_section_id, set()).add(day)
        course_slots.setdefault(_offering_key(p.term_section), set()).add((day, p.start_time))
        for iid in _instr_ids(p):
            slot_count[(iid, day, p.start_time)] = slot_count.get((iid, day, p.start_time), 0) + 1
            daily_count[(iid, day)] = daily_count.get((iid, day), 0) + 1

    # Interval-based clash detection: an instructor is double-booked when two of
    # their sessions OVERLAP in time on the same day — not merely share a start
    # (a 10:30-11:45 lecture vs a 10:45-12:25 lab is a clash the old exact-start
    # detection missed, and now matches the interval-aware optimise-stage gates).
    # Greedily keep a non-overlapping set per (instructor, day), preferring locked
    # sessions (which cannot move), and mark the overlapping rest as movers.
    by_instr_day: dict[tuple[object, str], list] = {}
    for p in placements:
        day = (p.day or "").upper()
        for iid in _instr_ids(p):
            by_instr_day.setdefault((iid, day), []).append(p)

    detected: list[dict] = []
    mover_pids: list[int] = []
    _seen_mover: set[int] = set()
    for (iid, day), ps in sorted(by_instr_day.items(), key=lambda kv: -len(kv[1])):
        if len(ps) < 2:
            continue
        ordered = sorted(
            ps,
            key=lambda pp: (not _physical_locked(pp), _to_min(pp.start_time), _to_min(pp.end_time)),
        )
        kept: list[tuple[int, int]] = []
        for pp in ordered:
            s, e = _to_min(pp.start_time), _to_min(pp.end_time)
            if any(s < ke and ks < e for ks, ke in kept):
                detected.append(
                    {"instructor_id": iid, "day": day, "start": pp.start_time, "end": pp.end_time}
                )
                if _physical_locked(pp):
                    # A locked session can't be relocated — it stays and remains
                    # a clash the pass cannot fix.
                    report["locked_blocked"].append(
                        {"instructor_id": iid, "day": day, "start": pp.start_time, "excess": 1}
                    )
                elif pp.id not in _seen_mover:
                    _seen_mover.add(pp.id)
                    mover_pids.append(pp.id)
            else:
                kept.append((s, e))
    report["detected"] = detected
    nested_english = _nested_english_access_delta(report)
    if not detected:
        _record_english_access(report, None, None, nested=nested_english)
        return report
    if not mover_pids:
        # Every overlap is between locked sessions — nothing to relocate.
        report["remaining_clashes"] = sum(e["excess"] for e in report["locked_blocked"])
        _record_english_access(report, None, None, nested=nested_english)
        return report

    states = _physical_states(build_section_states_for_scenario(scenario_id))
    sections_by_id = {s.section_id: s for s in states}
    profiles = build_student_profiles_for_scenario(scenario_id)
    rigidity = build_course_rigidity_for_scenario(scenario_id) if profiles else {}
    course_tiers = (
        build_course_tier_map_for_scenario(scenario_id) if is_tiered_objective_enabled() else None
    )

    def _evaluate():
        if not profiles:
            return None
        return evaluate_generated_timetable_candidate(
            "clash_repair",
            states,
            profiles,
            rigidity,
            section_instructor_ids=cap_map,
            course_tiers=course_tiers,
        )

    def _score():
        evaluation = _evaluate()
        return tuple(evaluation.lexicographic_score) if evaluation is not None else ()

    def _meeting_idx(p):
        s = sections_by_id.get(_sid(p))
        if s is None:
            return None, None
        di, sm = _day_idx(p.day), _to_min(p.start_time)
        for i, m in enumerate(s.meetings):
            if m.day == di and m.start_min == sm and m.end_min == _to_min(p.end_time):
                return s, i
        return s, None

    base_evaluation = _evaluate()
    baseline = tuple(base_evaluation.lexicographic_score) if base_evaluation is not None else ()
    # The fallback's least-harm key: (V,) + score with the English access rule on.
    baseline_key = _harm_key(base_evaluation)
    report["student_score_before"] = list(baseline) if baseline else None
    touched: dict[int, object] = {}
    touched_boards: set[int] = set()

    from core.services.timetable_optimisation_policy import (
        instructor_schedule_metrics,
        instructor_schedule_regressions,
        is_instructor_priority_enabled,
    )

    teacher_baseline = instructor_schedule_metrics(states, cap_map)
    report["instructor_before"] = teacher_baseline
    report["coordinated_repairs"] = 0
    report["safe_search_trials"] = 0
    report["safe_search_budget_exhausted"] = False
    # One deadline for the whole pass prevents many existing clashes from
    # multiplying the optional coordinated-search budget.
    safe_deadline = time.monotonic() + 5.0

    def _safe_choices(
        mover: SectionPlacement,
    ) -> tuple[tuple[int, ...], list[tuple[SectionPlacement, str, str, str]], int] | None:
        """Try direct, paired, and one student-blocker move before hard fallback.

        The temporary placements and SectionStates are restored in finally;
        neither trial writes to the database. Comparing the union-based teacher
        metrics only after both changes avoids rejecting the necessary first
        step of a compact, clash-free pair.

        Returns ``(score, changes, V after)``. English access (rule on,
        docs/ENGLISH-ACCESS-DOR.md D.18): a teacher-safe choice that raises V
        above the board in hand's is set aside while the search goes on; it is
        refused only when a V-neutral safe choice exists for this mover. When
        every safe choice found raises V, the one with the least V is taken (the
        hard rule wins over V; the caller records the rise).
        """
        if not is_instructor_priority_enabled():
            return None

        # Shared placement rows describe one physical meeting. Until this pass
        # moves such a group together, keep it out of coordinated trials; a
        # lock on any section constituent freezes the whole optional move.
        def movable(placement: SectionPlacement) -> bool:
            return (
                placement.term_section_id not in locked_sections
                and sum(_physical_key(q) == _physical_key(placement) for q in placements) == 1
            )

        if not movable(mover):
            return None
        incumbent_teachers = instructor_schedule_metrics(states, cap_map)
        incumbent_score = _score()
        near_safe: list[
            tuple[tuple[int, ...], list[tuple[SectionPlacement, str, str, str]], set[str]]
        ] = []
        incumbent_unresolved = {}
        # The English access measure of the board in hand: a coordinated choice
        # that raises it is taken only when no V-neutral one exists (D.18; V is
        # 0 with the rule off, so nothing is ever set aside then).
        incumbent_english = 0
        found_english = [0]  # V of the last choice ``check`` accepted
        # (V, order found, score, changes) of every teacher-safe choice that rose.
        raised: list[
            tuple[int, int, tuple[int, ...], list[tuple[SectionPlacement, str, str, str]]]
        ] = []

        def least_raised():
            if not raised:
                return None
            english, _order, score, changes = min(raised, key=lambda row: row[:2])
            return score, changes, english

        if profiles:
            incumbent_eval = evaluate_generated_timetable_candidate(
                "clash_repair_incumbent",
                states,
                profiles,
                rigidity,
                section_instructor_ids=cap_map,
                course_tiers=course_tiers,
            )
            incumbent_unresolved = {
                sid: set(student.unresolved_courses)
                for sid, student in incumbent_eval.assignment_states.items()
            }
            incumbent_english = english_access_rule_count(incumbent_eval)

        def domains(placement: SectionPlacement) -> list[tuple[str, str, str]]:
            days = sorted(
                WEEKDAYS,
                key=lambda day: (
                    day != placement.day.upper(),
                    not any(
                        q.day.upper() == day and _instr_ids(q) & _instr_ids(placement)
                        for q in placements
                    ),
                    WEEKDAYS.index(day),
                ),
            )
            return [
                (day, start, end)
                for day in days
                for start, end in _repair_slot_domain(scenario, placement, online_lookup)
                if (day, start) not in blocked
                and (day, start, end)
                != (placement.day.upper(), placement.start_time, placement.end_time)
                and not (into_blocked and into_blocked(placement, day, start, end))
            ]

        def check(changes: list[tuple[SectionPlacement, str, str, str]]) -> tuple[int, ...] | None:
            saved = []
            try:
                for placement, day2, start2, end2 in changes:
                    section, index = _meeting_idx(placement)
                    if section is None or index is None or placement.is_locked:
                        return None
                    saved.append(
                        (
                            placement,
                            placement.day,
                            placement.start_time,
                            placement.end_time,
                            section,
                            index,
                            section.meetings[index],
                        )
                    )
                    placement.day, placement.start_time, placement.end_time = day2, start2, end2
                    section.meetings[index] = SectionMeeting(
                        _day_idx(day2), _to_min(start2), _to_min(end2)
                    )
                report["safe_search_trials"] += 1
                for placement, day2, start2, end2 in changes:
                    # These checks see the final pair, and ignore pre-existing
                    # clashes elsewhere that this particular repair cannot fix.
                    if any(
                        q is not placement
                        and q.term_section_id == placement.term_section_id
                        and q.day.upper() == day2
                        for q in placements
                    ):
                        return None
                    if _creates_board_interval_overlap(
                        placement,
                        day2,
                        _to_min(start2),
                        _to_min(end2),
                        _instr_ids(placement),
                        placements,
                        _instr_ids,
                    ):
                        return None
                    if cap_on and any(
                        sum(q.day.upper() == day2 and iid in _instr_ids(q) for q in placements)
                        > cap
                        for iid in _instr_ids(placement)
                    ):
                        return None
                if day_spread_on:
                    # The coordinated search is optional: never create a day run
                    # (the single-move fallback below keeps the hard repair).
                    for placement, *_slot in changes:
                        tsid = placement.term_section_id
                        if (
                            not get_course_meeting_policy(_display_code(placement.term_section))
                            and not days_form_day_run(section_days.get(tsid, ()))
                            and days_form_day_run(
                                [q.day.upper() for q in placements if q.term_section_id == tsid]
                            )
                        ):
                            return None
                teachers = instructor_schedule_metrics(states, cap_map)
                if instructor_schedule_regressions(
                    teacher_baseline, teachers
                ) or instructor_schedule_regressions(incumbent_teachers, teachers):
                    return None
                evaluated = (
                    evaluate_generated_timetable_candidate(
                        "clash_repair_trial",
                        states,
                        profiles,
                        rigidity,
                        section_instructor_ids=cap_map,
                        course_tiers=course_tiers,
                    )
                    if profiles
                    else None
                )
                score = tuple(evaluated.lexicographic_score) if evaluated is not None else ()
                if (
                    baseline
                    and any(new > old for new, old in zip(score[:4], baseline[:4], strict=True))
                ) or (
                    incumbent_score
                    and any(
                        new > old for new, old in zip(score[:4], incumbent_score[:4], strict=True)
                    )
                ):
                    if len(changes) < 3 and evaluated is not None:
                        newly_unresolved = {
                            course
                            for sid, student in evaluated.assignment_states.items()
                            for course in set(student.unresolved_courses)
                            - incumbent_unresolved.get(sid, set())
                        }
                        near_safe.append((score, list(changes), newly_unresolved))
                    return None
                english = english_access_rule_count(evaluated) if evaluated is not None else 0
                if english > incumbent_english:
                    # Kept aside: taken only if no V-neutral safe choice exists.
                    raised.append((english, len(raised), tuple(score), list(changes)))
                    return None
                found_english[0] = english
                return tuple(score)
            finally:
                for placement, day, start, end, section, index, meeting in reversed(saved):
                    placement.day, placement.start_time, placement.end_time = day, start, end
                    section.meetings[index] = meeting

        primary_domain = domains(mover)
        for slot in primary_domain:
            if time.monotonic() >= safe_deadline:
                report["safe_search_budget_exhausted"] = True
                record_search_stop(
                    "cap_repair",
                    WALL_CEILING,
                    work=0,
                    work_limit=None,
                    seconds=5.0,
                    ceiling_seconds=5.0,
                )
                return least_raised()
            changes = [(mover, *slot)]
            score = check(changes)
            if score is not None:
                return score, changes, found_english[0]
        partners = [
            q
            for q in placements
            if q is not mover
            and movable(q)
            and q.term_section_id != mover.term_section_id
            and _instr_ids(q) & _instr_ids(mover)
        ]
        partners.sort(
            key=lambda q: (
                not (
                    q.day.upper() == mover.day.upper()
                    and _to_min(q.start_time) < _to_min(mover.end_time)
                    and _to_min(mover.start_time) < _to_min(q.end_time)
                ),
                q.day.upper() != mover.day.upper(),
                q.id,
            )
        )
        for partner in partners:
            partner_domain = domains(partner)
            for first in primary_domain:
                for second in partner_domain:
                    if time.monotonic() >= safe_deadline:
                        report["safe_search_budget_exhausted"] = True
                        record_search_stop(
                            "cap_repair",
                            WALL_CEILING,
                            work=0,
                            work_limit=None,
                            seconds=5.0,
                            ceiling_seconds=5.0,
                        )
                        return least_raised()
                    changes = [(mover, *first), (partner, *second)]
                    score = check(changes)
                    if score is not None:
                        return score, changes, found_english[0]
        # A teacher-safe pair can conflict with a student's formerly seated
        # course. Try relocating one meeting of that newly blocked course too;
        # every final three-meeting candidate still passes all original gates.
        for _score_value, first_changes, courses in sorted(near_safe, key=lambda row: row[0])[:12]:
            changed_ids = {placement.id for placement, *_slot in first_changes}
            blockers = [
                q
                for q in placements
                if q.id not in changed_ids
                and movable(q)
                and (blocker_state := sections_by_id.get(_sid(q))) is not None
                and blocker_state.course_code in courses
                and not blocker_state.delivery_is_online
            ]
            blockers.sort(key=lambda q: (bool(_instr_ids(q)), q.id))
            for blocker in blockers:
                for slot in domains(blocker):
                    if time.monotonic() >= safe_deadline:
                        report["safe_search_budget_exhausted"] = True
                        record_search_stop(
                            "cap_repair",
                            WALL_CEILING,
                            work=0,
                            work_limit=None,
                            seconds=5.0,
                            ceiling_seconds=5.0,
                        )
                        return least_raised()
                    changes = [*first_changes, (blocker, *slot)]
                    score = check(changes)
                    if score is not None:
                        return score, changes, found_english[0]
        return least_raised()

    def _candidates(p, iid_set):
        slots = _repair_slot_domain(scenario, p, online_lookup)
        others = section_days.get(p.term_section_id, set()) - {(p.day or "").upper()}
        cur_day = (p.day or "").upper()
        for day2 in WEEKDAYS:
            if day2 == cur_day or day2 in others:
                continue
            if cap_on and any(daily_count.get((iid, day2), 0) >= cap for iid in iid_set):
                continue
            for s2, e2 in slots:
                if (day2, s2) in blocked:
                    continue
                if into_blocked and into_blocked(p, day2, s2, e2):
                    continue
                if any(slot_count.get((iid, day2, s2), 0) > 0 for iid in iid_set):
                    continue  # clash-free target
                if _course_cell_taken(p, day2, s2, e2, course_slots, placements):
                    continue
                if _creates_board_interval_overlap(
                    p, day2, _to_min(s2), _to_min(e2), iid_set, placements, _instr_ids
                ):
                    continue
                yield day2, s2, e2

    placements_by_id = {p.id: p for p in placements}
    # The English access measure of the board in hand as the movers are applied
    # (0 throughout with the rule off), and the sum of the rises the fixes kept.
    english_now = english_access_rule_count(base_evaluation)
    english_raised = 0
    with transaction.atomic():
        for pid in mover_pids:
            p = placements_by_id[pid]
            if (
                is_instructor_priority_enabled()
                and sum(_physical_key(q) == _physical_key(p) for q in placements) > 1
            ):
                report["locked_blocked"].append(
                    {
                        "instructor_id": next(iter(sorted(_instr_ids(p))), None),
                        "day": p.day.upper(),
                        "start": p.start_time,
                        "excess": 1,
                        "reason": "shared_physical_meeting_requires_group_repair",
                    }
                )
                continue
            if not _creates_board_interval_overlap(
                p,
                p.day,
                _to_min(p.start_time),
                _to_min(p.end_time),
                _instr_ids(p),
                placements,
                _instr_ids,
            ):
                continue  # An earlier coordinated repair already cleared it.
            day, start = (p.day or "").upper(), p.start_time
            iid_set = _instr_ids(p)
            s, midx = _meeting_idx(p)
            orig = s.meetings[midx] if (s is not None and midx is not None) else None
            best = None
            best_english = english_now  # V of the board once ``best`` is applied
            safe = _safe_choices(p)
            if safe is not None:
                score, choices, best_english = safe
                best = (score, *choices[0][1:])
            for day2, s2, e2 in (
                ()
                if safe is not None
                else _prefer_no_day_run(
                    _candidates(p, iid_set),
                    lambda c, p=p: _move_makes_day_run(p, c[0], section_days),
                    day_spread_on,
                )
            ):
                # Least harm, (V,) + score with the English access rule on (D.17).
                if orig is not None:
                    s.meetings[midx] = SectionMeeting(_day_idx(day2), _to_min(s2), _to_min(e2))
                    trial = _evaluate()
                    s.meetings[midx] = orig
                else:
                    trial = _evaluate()
                sc = _harm_key(trial)
                if best is None or sc < best[0]:
                    best = (sc, day2, s2, e2)
                    best_english = english_access_rule_count(trial)
                if baseline and sc <= baseline_key:
                    break
            if best is None:
                # No clash-free slot — leave it; counted as a remaining clash.
                report["locked_blocked"].append(
                    {
                        "instructor_id": next(iter(sorted(iid_set)), None),
                        "day": day,
                        "start": start,
                        "excess": 1,
                        "reason": (
                            "no_online_slot_preserving_duration"
                            if online_lookup.is_online_course_for_board(
                                p.board, _display_code(p.term_section)
                            )
                            else "no_clash_free_slot_preserving_duration"
                        ),
                    }
                )
                continue
            choices = safe[1] if safe is not None else [(p, *best[1:])]
            report["coordinated_repairs"] += int(len(choices) > 1)
            # The clash fix is never refused for V (the hard rule wins,
            # docs/ENGLISH-ACCESS-DOR.md A.8): its V rise is recorded, never
            # rolled back.
            english_raised += max(0, best_english - english_now)
            english_now = best_english
            for moved, day2, s2, e2 in choices:
                old_day, old_start = moved.day.upper(), moved.start_time
                moved_ids = _instr_ids(moved)
                state, index = _meeting_idx(moved)
                if state is not None and index is not None:
                    state.meetings[index] = SectionMeeting(_day_idx(day2), _to_min(s2), _to_min(e2))
                copies = copies_by_id[moved.pk]
                if len(copies) > 1:
                    _relocate(moved, day2, s2, e2, copies=copies)
                else:
                    _relocate(moved, day2, s2, e2)
                course_slots.get(_offering_key(moved.term_section), set()).discard(
                    (old_day, old_start)
                )
                section_days.get(moved.term_section_id, set()).discard(old_day)
                section_days.setdefault(moved.term_section_id, set()).add(day2)
                course_slots.setdefault(_offering_key(moved.term_section), set()).add((day2, s2))
                for iid in moved_ids:
                    slot_count[(iid, old_day, old_start)] = (
                        slot_count.get((iid, old_day, old_start), 0) - 1
                    )
                    slot_count[(iid, day2, s2)] = slot_count.get((iid, day2, s2), 0) + 1
                    daily_count[(iid, old_day)] = daily_count.get((iid, old_day), 0) - 1
                    daily_count[(iid, day2)] = daily_count.get((iid, day2), 0) + 1
                report["repaired"].append(
                    {
                        "section": f"{moved.term_section.course_code} {moved.term_section.section}",
                        "from": f"{old_day} {old_start}",
                        "to": f"{day2} {s2}",
                        "instructor_id": next(iter(sorted(moved_ids)), None),
                        "instructor_safe": safe is not None,
                    }
                )
                touched[moved.term_section_id] = moved.board
                touched_boards.update(row.board_id for row in copies)

        ts_by_id = {ts.id: ts for ts in TermSection.objects.filter(id__in=touched.keys())}
        for ts_id, board in touched.items():
            ts = ts_by_id.get(ts_id)
            if ts is not None:
                _apply_course_instructor(ts, scenario, board, _display_code(ts))
        _assign_repaired_rooms(scenario_id, touched_boards, copies_by_id)

    final_evaluation = _evaluate()
    report["student_score_after"] = (
        list(final_evaluation.lexicographic_score) if final_evaluation is not None else None
    )
    _record_english_access(report, base_evaluation, final_evaluation, nested=nested_english)
    if is_english_access_rule_enabled():
        report["english_access_raised"] = english_raised
    report["instructor_after"] = instructor_schedule_metrics(states, cap_map)
    report["remaining_clashes"] = sum(e["excess"] for e in report["locked_blocked"])
    logger.info(
        "Instructor clash repair (scenario %d): %d relocated, %d remaining; student %s -> %s",
        scenario_id,
        len(report["repaired"]),
        report["remaining_clashes"],
        report["student_score_before"],
        report["student_score_after"],
    )
    return report


def repair_instructor_availability(scenario_id: int) -> dict:
    """Move every meeting that breaks its charged teacher's teaching-time rules
    to a legal cell (``TIMETABLE_INSTRUCTOR_AVAILABILITY``), modelled on
    :func:`repair_instructor_clashes`.

    A destination keeps the section's other days and the meeting's duration,
    is a cell no charged teacher is forbidden, and creates no instructor or
    same-course overlap and no cap breach; English bundles move whole
    (``improve_fixed_course_patterns(..., repair_availability=True)``). The
    pass never unplaces, never moves a frozen (locked, external, divergent)
    meeting, skips online-exempt sections, and never takes a teacher's last day
    off (no teacher ends on more than
    ``MAX_WORKING_DAYS`` days who was not there before). Fixing a violation may
    cost a teacher an extra working day or some idle time (owner, 2026-11-22),
    in two tiers. Tier 0: the cells the instructor-week gate
    (``week_move_breaks_gate``) allows, chosen exactly as before. Tier 1, only
    when tier 0 is empty: the cells the gate refuses that cost no last day off,
    chosen by the fewest working days added (summed over teachers), then the
    smallest idle-minute rise, then the tier-0 ordering. A tier-1 row in
    ``repaired`` carries ``cost`` (``extra_days`` and ``idle_minutes`` by
    teacher, non-zero entries only). ``spent`` (present only when something rose)
    is the per-teacher total the whole pass added, bundle pass included; the
    runner credits it to the teachers' baselines in its final gates. When every
    legal cell takes a last day off the meeting stays and is reported under
    ``locked_blocked`` with the reason ``needs_last_day_off``; the reason
    ``instructor_week_gate`` is left for legal cells that could not be measured
    at all (the section has no state to try them on). A rule no week can meet is
    ``unavoidable``. A no-op returning ``enabled: False`` when no rule binds a
    teacher of the scenario."""
    report: dict = {
        "enabled": False,
        "detected": [],
        "repaired": [],
        "unplaced": [],
        "locked_blocked": [],
        "unavoidable": [],
        "remaining_violations": 0,
        "moved_instructors": [],
        "instructor_before": None,
        "instructor_after": None,
        "coverage_forced_rise": 0,
        "student_score_before": None,
        "student_score_after": None,
    }
    availability = availability_for(scenario_id)
    if not availability:
        return report
    report["enabled"] = True

    from core.services.section_teacher_assignment import _static
    from core.services.timetable_assignment_models import SectionMeeting
    from core.services.timetable_candidate_eval import evaluate_generated_timetable_candidate
    from core.services.timetable_fixed_pattern_search import improve_fixed_course_patterns
    from core.services.timetable_flags import is_tiered_objective_enabled
    from core.services.timetable_optimisation_policy import (
        instructor_schedule_metrics,
        instructor_spend,
        spend_is_empty,
        spend_order_key,
        takes_last_day_off,
        week_move_breaks_gate,
    )
    from core.services.timetable_optimizer_v2 import (
        build_course_rigidity_for_scenario,
        build_course_tier_map_for_scenario,
        build_section_instructor_map_for_scenario,
        build_section_states_for_scenario,
        build_student_profiles_for_scenario,
    )

    report["weekly_pattern_search"] = improve_fixed_course_patterns(
        scenario_id, repair_availability=True
    )
    # The bundle pass runs before the per-meeting loop measures its own start, so
    # what it spent is measured from its own before/after (present when it switched).
    # They are taken out of the report here: only ``spent_switches`` (a bundle that
    # cost something) is added to what the report held before this change.
    bundle_pass = report["weekly_pattern_search"]
    pass_start = bundle_pass.pop("instructor_before", None)
    pass_end = bundle_pass.pop("instructor_after", None)
    scenario = TimetableScenario.objects.get(id=scenario_id)
    day_spread_on = is_section_day_spread_enabled()
    cap_map = build_section_instructor_map_for_scenario(scenario_id)
    cap_on = is_instructor_daily_cap_enabled()
    cap = get_instructor_daily_cap() if cap_on else 10**9
    online_lookup = OnlineCourseLookup()
    blocked = {(d.upper(), st) for (d, st) in _blocked_keys(scenario)}

    placements = list(
        SectionPlacement.objects.filter(board__scenario_id=scenario_id)
        .exclude(day="")
        .select_related("term_section", "board")
    )
    placements, copies_by_id = _physical_groups(placements)
    external_ids = external_shared_section_ids(scenario_id)
    divergent_sections = _divergent_shared_sections(copies_by_id)
    locked_sections = {p.term_section_id for p in placements if p.is_locked}
    if is_lock_enforcement_enabled():
        locked_sections |= locked_physical_section_ids(scenario_id)

    def _sid(p):
        ts = p.term_section
        return f"{ts.course_key or ts.course_code}_{ts.section}"

    def _instr_ids(p):
        return cap_map.get(_sid(p), frozenset())

    into_blocked = _availability_guard(
        availability,
        online_lookup,
        copies_by_id,
        _instr_ids,
        course_online=online_exemption(scenario_id).course_online_everywhere,
    )
    assert into_blocked is not None  # availability is non-empty

    def _frozen_reason(p) -> str | None:
        if p.term_section_id in external_ids:
            return "externally_owned"
        if p.is_locked or p.term_section_id in locked_sections:
            return "locked"
        if p.term_section_id in divergent_sections:
            return "divergent_copies"
        return None

    slot_count: dict[tuple[object, str, str], int] = {}
    daily_count: dict[tuple[object, str], int] = {}
    section_days: dict[int, set[str]] = {}
    course_slots: dict[str, set[tuple[str, str]]] = {}
    for p in placements:
        day = (p.day or "").upper()
        section_days.setdefault(p.term_section_id, set()).add(day)
        course_slots.setdefault(_offering_key(p.term_section), set()).add((day, p.start_time))
        for iid in _instr_ids(p):
            slot_count[(iid, day, p.start_time)] = slot_count.get((iid, day, p.start_time), 0) + 1
            daily_count[(iid, day)] = daily_count.get((iid, day), 0) + 1

    def _row(p, reason: str | None = None) -> dict:
        ts = p.term_section
        ids = rule_ids(availability, _instr_ids(p))
        row = {
            "section_id": _sid(p),
            "section": f"{ts.course_code} {ts.section}",
            "course_key": ts.course_key or ts.course_code,
            "label": ts.section,
            "day": p.day.upper(),
            "start": p.start_time,
            "end": p.end_time,
            "instructor_id": next(iter(ids), None),
            "instructor_ids": list(ids),
        }
        if reason is not None:
            row["reason"] = reason
        return row

    # Detect: a physical, non-exempt meeting its charged teacher may not teach.
    violating = sorted(
        (p for p in placements if into_blocked(p, p.day.upper(), p.start_time, p.end_time)),
        key=lambda p: (_sid(p), _day_idx(p.day), _to_min(p.start_time)),
    )
    report["detected"] = [_row(p) for p in violating]
    nested_english = _nested_english_access_delta(report)
    if not violating:
        if pass_start is not None:
            spent = instructor_spend(pass_start, pass_end)
            if not spend_is_empty(spent):
                report["spent"] = spent
        _record_english_access(report, None, None, nested=nested_english)
        return report

    static = _static(scenario_id)

    def _no_legal_week(p) -> bool:
        """Some blocked teacher of the section has no legal week for its course at
        all: the rule cannot be met by any move (``_Static.has_teacher_option``)."""
        if static is None:
            return False
        key = p.term_section.course_key or p.term_section.course_code
        budget = static.budgets.get(key)
        if budget is None:
            return False
        return any(
            not static.has_teacher_option(key, budget, teacher, availability)
            for teacher in rule_ids(availability, _instr_ids(p))
        )

    states = _physical_states(build_section_states_for_scenario(scenario_id))
    sections_by_id = {s.section_id: s for s in states}
    profiles = build_student_profiles_for_scenario(scenario_id)
    rigidity = build_course_rigidity_for_scenario(scenario_id) if profiles else {}
    course_tiers = (
        build_course_tier_map_for_scenario(scenario_id) if is_tiered_objective_enabled() else None
    )

    def _evaluate():
        if not profiles:
            return None
        return evaluate_generated_timetable_candidate(
            "availability_repair",
            states,
            profiles,
            rigidity,
            section_instructor_ids=cap_map,
            course_tiers=course_tiers,
        )

    def _score():
        evaluation = _evaluate()
        return tuple(evaluation.lexicographic_score) if evaluation is not None else ()

    def _meeting_idx(p):
        s = sections_by_id.get(_sid(p))
        if s is None:
            return None, None
        di, sm = _day_idx(p.day), _to_min(p.start_time)
        for i, m in enumerate(s.meetings):
            if m.day == di and m.start_min == sm and m.end_min == _to_min(p.end_time):
                return s, i
        return s, None

    base_evaluation = _evaluate()
    baseline = tuple(base_evaluation.lexicographic_score) if base_evaluation is not None else ()
    # The single-session choice's least-harm key: (V,) + score, rule on (D.17).
    baseline_key = _harm_key(base_evaluation)
    report["student_score_before"] = list(baseline) if baseline else None
    teacher_before = instructor_schedule_metrics(states, cap_map)
    report["instructor_before"] = teacher_before

    def _hard_candidates(p, iid_set):
        slots = _repair_slot_domain(scenario, p, online_lookup)
        cur_day = (p.day or "").upper()
        others = section_days.get(p.term_section_id, set()) - {cur_day}
        for day2 in WEEKDAYS:
            if day2 in others:
                continue
            if (
                cap_on
                and day2 != cur_day
                and any(daily_count.get((iid, day2), 0) >= cap for iid in iid_set)
            ):
                continue
            for s2, e2 in slots:
                if (day2, s2, e2) == (cur_day, p.start_time, p.end_time) or (day2, s2) in blocked:
                    continue
                if into_blocked(p, day2, s2, e2):
                    continue
                if any(slot_count.get((iid, day2, s2), 0) > 0 for iid in iid_set):
                    continue
                if _course_cell_taken(p, day2, s2, e2, course_slots, placements):
                    continue
                if _creates_board_interval_overlap(
                    p, day2, _to_min(s2), _to_min(e2), iid_set, placements, _instr_ids
                ):
                    continue
                yield day2, s2, e2

    def _trial_score_and_metrics(p, day2, s2, e2):
        """Score, teacher metrics and least-harm key (``_harm_key``) with ``p``
        moved to the cell (in memory), from one evaluation."""
        state, index = _meeting_idx(p)
        if state is None or index is None:
            return None
        orig = state.meetings[index]
        state.meetings[index] = SectionMeeting(_day_idx(day2), _to_min(s2), _to_min(e2))
        try:
            evaluation = _evaluate()
            score = tuple(evaluation.lexicographic_score) if evaluation is not None else ()
            return score, instructor_schedule_metrics(states, cap_map), _harm_key(evaluation)
        finally:
            state.meetings[index] = orig

    def _tbd() -> int | None:
        """Sections left "to be decided" beyond D10 on the persisted board."""
        try:
            from core.services.section_teacher_assignment import (
                close_on_layout,
                coverage_of,
                load_assignment,
            )

            return int(
                coverage_of(close_on_layout(scenario_id, load_assignment(scenario_id)))[
                    "tbd_beyond_d10"
                ]
            )
        except Exception:  # an unreadable assignment must not fail the repair
            logger.exception("availability repair: teacher coverage unreadable")
            return None

    moved_ids: set[int] = set()
    touched: dict[int, object] = {}
    touched_boards: set[int] = set()
    tbd_before: int | None = None
    tbd_read = False
    with transaction.atomic():
        for p in violating:
            frozen = _frozen_reason(p)
            if frozen is not None:
                report["locked_blocked"].append(_row(p, frozen))
                continue
            if get_course_meeting_policy(_display_code(p.term_section)):
                # A whole bundle moves or stays (the pass above): what is still
                # forbidden here has no legal bundle that is clash-free, within the
                # cap and free of a teacher's last day off (a bundle that only costs
                # days or idle was taken by the pass above, cheapest first).
                report["locked_blocked"].append(_row(p, "no_legal_bundle"))
                continue
            if _no_legal_week(p):
                report["unavoidable"].append(_row(p, "rule_cannot_be_met"))
                continue
            iid_set = _instr_ids(p)
            hard = list(_hard_candidates(p, iid_set))
            works = {
                day: any(daily_count.get((iid, day), 0) > 0 for iid in iid_set) for day in WEEKDAYS
            }
            teacher_now = instructor_schedule_metrics(states, cap_map)
            score_now = _score()
            allowed = []
            # Cells the week gate refuses that cost no last day off (tier 1), each
            # with what it would cost; ``refused`` counts every refused cell.
            paid: list[tuple[tuple, dict, tuple]] = []
            refused = 0
            for day2, s2, e2 in hard:
                trial = _trial_score_and_metrics(p, day2, s2, e2)
                if trial is None:
                    continue
                score, metrics, harm = trial
                if week_move_breaks_gate(teacher_now, score_now, metrics, score):
                    refused += 1
                    if not takes_last_day_off(teacher_now, metrics):
                        cost = instructor_spend(teacher_now, metrics)
                        paid.append((spend_order_key(cost), cost, (day2, s2, e2, harm)))
                    continue
                allowed.append((day2, s2, e2, harm))
            if not hard:
                report["locked_blocked"].append(_row(p, "no_legal_slot_preserving_duration"))
                continue
            cell_costs: dict[tuple[str, str, str], dict] | None = None
            if not allowed and paid:
                # Tier 1: the cheapest refused cells (fewest days added, then least
                # idle), the tier-0 ordering and score choice below among equals.
                cheapest = min(key for key, _cost, _cell in paid)
                allowed = [cell for key, _cost, cell in paid if key == cheapest]
                cell_costs = {cell[:3]: cost for key, cost, cell in paid if key == cheapest}
            if not allowed:
                report["locked_blocked"].append(_row(p, _week_gate_reason(refused)))
                continue
            allowed.sort(key=lambda c: (not works[c[0]], WEEKDAYS.index(c[0]), c[1]))
            best = None
            # ``sc`` is the least-harm key: (V,) + score with the English access
            # rule on, the score alone with it off (D.17).
            for day2, s2, e2, sc in _prefer_no_day_run(
                allowed,
                lambda c, p=p: _move_makes_day_run(p, c[0], section_days),
                day_spread_on,
            ):
                if best is None or sc < best[0]:
                    best = (sc, day2, s2, e2)
                if baseline and sc <= baseline_key:
                    break
            assert best is not None
            _sc, day2, s2, e2 = best
            if not tbd_read:
                tbd_read = True
                tbd_before = _tbd()
            old_day, old_start = p.day.upper(), p.start_time
            old_end = p.end_time
            state, index = _meeting_idx(p)
            if state is not None and index is not None:
                state.meetings[index] = SectionMeeting(_day_idx(day2), _to_min(s2), _to_min(e2))
            copies = copies_by_id[p.pk]
            _relocate(p, day2, s2, e2, copies=copies if len(copies) > 1 else None)
            course_slots.get(_offering_key(p.term_section), set()).discard((old_day, old_start))
            course_slots.setdefault(_offering_key(p.term_section), set()).add((day2, s2))
            section_days.get(p.term_section_id, set()).discard(old_day)
            section_days.setdefault(p.term_section_id, set()).add(day2)
            for iid in iid_set:
                slot_count[(iid, old_day, old_start)] = (
                    slot_count.get((iid, old_day, old_start), 0) - 1
                )
                slot_count[(iid, day2, s2)] = slot_count.get((iid, day2, s2), 0) + 1
                daily_count[(iid, old_day)] = daily_count.get((iid, old_day), 0) - 1
                daily_count[(iid, day2)] = daily_count.get((iid, day2), 0) + 1
            moved_ids |= set(iid_set)
            repaired_row = {
                **_row(p),
                "from": f"{old_day} {old_start}-{old_end}",
                "to": f"{day2} {s2}-{e2}",
            }
            if cell_costs is not None:
                repaired_row["cost"] = cell_costs[(day2, s2, e2)]
            report["repaired"].append(repaired_row)
            touched[p.term_section_id] = p.board
            touched_boards.update(row.board_id for row in copies)

        ts_by_id = {ts.id: ts for ts in TermSection.objects.filter(id__in=touched.keys())}
        for ts_id, board in touched.items():
            ts = ts_by_id.get(ts_id)
            if ts is not None:
                _apply_course_instructor(ts, scenario, board, _display_code(ts))
        if touched_boards:
            _assign_repaired_rooms(scenario_id, touched_boards, copies_by_id)

    report["moved_instructors"] = sorted(i for i in moved_ids if isinstance(i, int))
    final_evaluation = _evaluate()
    report["student_score_after"] = (
        list(final_evaluation.lexicographic_score) if final_evaluation is not None else None
    )
    _record_english_access(report, base_evaluation, final_evaluation, nested=nested_english)
    report["instructor_after"] = instructor_schedule_metrics(states, cap_map)
    spent = instructor_spend(pass_start or teacher_before, report["instructor_after"])
    if not spend_is_empty(spent):
        report["spent"] = spent
    if report["repaired"] and tbd_before is not None:
        tbd_after = _tbd()
        if tbd_after is not None:
            report["coverage_forced_rise"] = max(0, tbd_after - tbd_before)
    report["remaining_violations"] = len(report["locked_blocked"]) + len(report["unavoidable"])
    logger.info(
        "Instructor availability repair (scenario %d): %d relocated, %d remaining",
        scenario_id,
        len(report["repaired"]),
        report["remaining_violations"],
    )
    return report


def _week_gate_reason(refused: int) -> str:
    """Why a meeting with legal cells stays after the tier-1 choice. Every cell
    the instructor-week gate refused (``refused`` of them) takes a teacher's last
    day off, because a refused cell that does not is taken instead. With none
    refused the legal cells could not be measured at all (the section has no
    state to try them on): ``instructor_week_gate``. The reason
    ``needs_extra_working_day`` no longer exists: an extra day is now spent."""
    return "needs_last_day_off" if refused else "instructor_week_gate"


def _blocked_keys(scenario):
    from core.services.timetable_validation import blocked_slot_keys

    return blocked_slot_keys(scenario.blocked_slots)


def _relocate(p, day2, s2, e2, *, copies=None) -> None:
    _TSM.objects.filter(
        term_section_id=p.term_section_id, day=p.day, start_time=p.start_time, end_time=p.end_time
    ).update(day=day2, start_time=s2, end_time=e2)
    for row in copies or [p]:
        row.day, row.start_time, row.end_time, row.room = day2, s2, e2, ""
        row.save(update_fields=["day", "start_time", "end_time", "room"])


def _unplace(p, *, copies=None) -> None:
    _TSM.objects.filter(
        term_section_id=p.term_section_id, day=p.day, start_time=p.start_time, end_time=p.end_time
    ).delete()
    for row in copies or [p]:
        row.delete()


def _shift_state(p, old, new, iid_set, count, section_days, instr_slots, course_slots) -> None:
    old_day, old_start = old
    new_day, new_start = new
    code = _offering_key(p.term_section)
    section_days.get(p.term_section_id, set()).discard(old_day)
    section_days.setdefault(p.term_section_id, set()).add(new_day)
    course_slots.get(code, set()).discard((old_day, old_start))
    course_slots.setdefault(code, set()).add((new_day, new_start))
    for iid in iid_set:
        count[(iid, old_day)] = count.get((iid, old_day), 0) - 1
        count[(iid, new_day)] = count.get((iid, new_day), 0) + 1
        instr_slots.get(iid, set()).discard((old_day, old_start))
        instr_slots.setdefault(iid, set()).add((new_day, new_start))


def _drop_state(p, old, iid_set, count, section_days, instr_slots, course_slots) -> None:
    old_day, old_start = old
    code = _offering_key(p.term_section)
    course_slots.get(code, set()).discard((old_day, old_start))
    for iid in iid_set:
        count[(iid, old_day)] = count.get((iid, old_day), 0) - 1
        instr_slots.get(iid, set()).discard((old_day, old_start))
