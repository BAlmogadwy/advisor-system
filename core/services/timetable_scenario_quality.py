"""Read-only, scenario-wide quality of the currently saved meeting schedule.

Student seats are reconstructed by the canonical evaluator. Room auditing only
checks persisted assignments against its canonical domains; it never solves or
repairs the timetable. Failed or absent assessments are explicitly unknown.

Asked with the lens (``with_lens``), the plan lens is built from this read's
own seating, so the page pays one seating for both; a lens that cannot be
built is ``None`` and never costs the quality read.
"""

from __future__ import annotations

import logging
from collections import Counter, defaultdict
from collections.abc import Mapping
from dataclasses import replace
from itertools import combinations
from typing import Any, NamedTuple

from core.services.timetable_assignment_models import (
    SectionState,
    StudentAssignmentState,
    StudentProfile,
    TimetableEvaluationResult,
    UnresolvedReason,
)
from core.services.timetable_candidate_eval import evaluate_generated_timetable_candidate
from core.services.timetable_demand import StudentCourseDemand, load_scenario_course_demands
from core.services.timetable_flags import (
    is_regular_first_seating_enabled,
    is_tiered_objective_enabled,
)
from core.services.timetable_optimisation_policy import instructor_schedule_metrics
from core.services.timetable_optimizer_v2 import (
    IncompletePolicyPattern,
    build_course_rigidity_for_scenario,
    build_course_tier_map_for_scenario,
    build_section_instructor_map_for_scenario,
    build_section_states_for_scenario,
    build_student_profiles_for_scenario,
)
from core.services.timetable_plan_lens import (
    SeatingEvidence,
    build_scenario_plan_lens,
    seating_evidence,
    section_assignment_evidence,
)
from core.services.timetable_recovery_rooming import build_recovery_room_evaluator
from core.services.timetable_room_audit import QUALITY_REASON
from core.services.timetable_secondary_recovery import soft_unresolved_count
from core.services.timetable_student_assignment import decode_score, diagnose_unresolved

logger = logging.getLogger(__name__)

#: The evaluator's report list behind each verdict that ``QUALITY_REASON`` shows.
_REPORT_IDS = {
    "missing": "original_unassigned_demand_ids",
    "undersized": "original_undersized_demand_ids",
    "unsuitable": "original_unsuitable_demand_ids",
}


def _rooms(scenario_id: int) -> dict[str, Any]:
    oracle = build_recovery_room_evaluator(scenario_id)
    report = oracle.original_room_report
    # Reasons in the payload's order: the room rule's verdicts (missing,
    # undersized, incompatible = unsuitable), then the scenario-wide clash.
    ids_by_reason = {
        reason: set(report[_REPORT_IDS[verdict]]) for verdict, reason in QUALITY_REASON.items()
    }
    ids_by_reason["clash"] = set(report["original_room_conflict_demand_ids"])
    details = []
    for demand in oracle.demands:
        reasons = [reason for reason, ids in ids_by_reason.items() if demand.demand_id in ids]
        if reasons:
            details.append(
                {
                    "demand_id": demand.demand_id,
                    "term_section_id": demand.term_section_id,
                    "section_id": oracle.section_ids[demand.term_section_id],
                    "course_code": demand.course_code,
                    "placement_ids": list(demand.placement_ids),
                    "day": demand.day,
                    "start_min": demand.start_min,
                    "end_min": demand.end_min,
                    "rooms": sorted(set(demand.incumbent_rooms)),
                    "required_capacity": demand.required_capacity,
                    "required_type": demand.required_type,
                    "reasons": reasons,
                }
            )
    return {
        "assessed": True,
        "shortages": len(set().union(*ids_by_reason.values())),
        "missing": len(ids_by_reason["missing"]),
        "undersized": len(ids_by_reason["undersized"]),
        "incompatible": len(ids_by_reason["incompatible"]),
        "clashes": len(ids_by_reason["clash"]),
        "physical_meetings": len(oracle.demands),
        "details": details,
    }


def _assignment_clash_counts(
    evaluation: TimetableEvaluationResult, sections: list[SectionState]
) -> tuple[int, int]:
    """``(pairs, students)`` of the seated clashes, in one pass.

    ``pairs`` counts (student, pair of that student's seated sections that
    overlap): a student seated in three mutually overlapping sections adds 3,
    and a student in two overlapping sections adds 1. Never course-demand or
    duplicate meeting rows. ``students`` counts the unique students with at
    least one such pair.
    """
    return _seated_clash_counts(evaluation.assignment_states, sections)


def _seated_clash_counts(
    states: Mapping[str, StudentAssignmentState], sections: list[SectionState]
) -> tuple[int, int]:
    """``_assignment_clash_counts`` of any seating's per-student states."""
    by_id = {section.section_id: section for section in sections}
    pairs = students = 0
    for state in states.values():
        student_pairs = sum(
            any(
                left.day == right.day
                and left.start_min < right.end_min
                and right.start_min < left.end_min
                for left in by_id[a].meetings
                for right in by_id[b].meetings
            )
            for a, b in combinations(sorted(state.section_ids), 2)
        )
        pairs += student_pairs
        students += student_pairs > 0
    return pairs, students


def _seat_tiers(evaluation: TimetableEvaluationResult) -> dict[str, Any]:
    """The seating outcome by tier, decoded from the evaluation's own score.

    Tiered score: ``high_risk`` counts STUDENTS, the rest count REQUESTS
    (a student's wanted course left unseated).

    - ``high_risk``: high-risk students with at least one unseated required
      (T1 or T2) course. High-risk = ``RiskTier.A``, a student with a failed
      course or a retake in progress (``StudentCourse`` failed, or studying
      with a failing grade) -- the ones the engine seats first. Any unseated
      T2 course counts here, tolerated or not.
    - ``required``: unseated T1 (specialised major) requests plus T2 (shared
      foundation) requests beyond the per-course tolerance.
    - ``flexible``: unseated T3 (gen-ed, free electives) requests plus T2
      requests within the tolerance.
    - ``total``: ``required`` + ``flexible``.

    Legacy score (tiering off): only the ``total`` unseated requests exist.
    """
    score = decode_score(evaluation.lexicographic_score)
    if score["layout"] == "tiered":
        return {
            "assessed": True,
            "layout": "tiered",
            "high_risk": int(score["highrisk_unresolved"]),
            "required": int(score["t1_unresolved"]) + int(score["t2_unresolved_over_tol"]),
            "flexible": int(score["soft_unresolved"]),
            "total": int(score["unresolved_courses"]),
        }
    return {"assessed": True, "layout": "legacy", "total": int(score["unresolved_courses"])}


#: The best seating's budget on a panel read: real boards take under a second.
BEST_SEATS_TIME_LIMIT_SECONDS = 3.0
#: Above this many weeks (seating choices) a panel read does not try.
BEST_SEATS_MAX_WEEKS = 150_000


def _unknown_seats() -> dict[str, Any]:
    return {
        "assessed": False,
        "layout": None,
        "high_risk": None,
        "required": None,
        "flexible": None,
        "total": None,
        "courses": None,
    }


def best_seat_counts(
    scenario_id: int,
    sections: list[SectionState],
    profiles: dict[str, Any],
    tiers: dict[str, str] | None,
    evaluation: TimetableEvaluationResult,
    *,
    time_limit: float = BEST_SEATS_TIME_LIMIT_SECONDS,
) -> dict[str, Any]:
    """The counts of the best seating the board allows, in ``_seat_tiers``'
    shape: what ``seats`` would read had the greedy found the best seating.
    Then ``courses``: each course's unseated requests in that seating, by
    course key, as ``registration_blockers`` counts the greedy's (only the
    counts above are proven, not how they split between courses).

    ``timetable_exact_seating`` on the inputs the greedy seated (it seats a
    copy, so ``sections`` are as stored), its seating only as a start. When
    they cannot be proven: ``assessed`` False and a ``reason`` (``too_large``,
    ``out_of_time``, ``not_proven``; ``assessment_failed`` on any other
    error, logged), never a lost panel. Imported here, so the engine's
    modules never load it.

    ``time_limit`` is the panel's own budget, unless a caller shares one over
    several boards (the move preview, ``timetable_move_outcome``): with none
    left, unknown (``out_of_time``) without trying.
    """
    from core.services.timetable_exact_seating import ExactSeatingUnavailable, exact_seat_counts

    unknown = _unknown_seats()
    if time_limit <= 0:
        unknown["reason"] = "out_of_time"
        return unknown
    try:
        counts = exact_seat_counts(
            sections,
            profiles,
            tiers,
            hint=evaluation.assignment_states,
            time_limit=time_limit,
            max_weeks=BEST_SEATS_MAX_WEEKS,
        )
    except ExactSeatingUnavailable as exc:
        unknown["reason"] = exc.reason
        return unknown
    except Exception:
        logger.exception("Could not work out the best seating of scenario %s", scenario_id)
        unknown["reason"] = "assessment_failed"
        return unknown
    if counts["layout"] == "tiered":
        keys = ("assessed", "layout", "high_risk", "required", "flexible", "total", "courses")
    else:
        keys = ("assessed", "layout", "total", "courses")
    return {key: counts[key] for key in keys}


#: The best seating's budget when the workspace applies it (Apply best seating,
#: ``build_best_seating``): the exact module's own default, with every week
#: listed. Real boards take under a second; one the panel's own 3 s and
#: 150,000 weeks cannot prove can still be proven here.
APPLY_BEST_TIME_LIMIT_SECONDS = 20.0


def build_best_seating(
    scenario_id: int, *, time_limit: float = APPLY_BEST_TIME_LIMIT_SECONDS
) -> dict[str, Any]:
    """The panel's seating parts off the best seating the board allows, for the
    workspace's Apply best seating.

    The quality read (``build_scenario_quality``) answers ``seats``,
    ``assigned_student_clashes`` and ``registration_blockers`` off the quick
    (greedy) seating. This answers the same three, in the same shapes, off the
    proven-best seating (``timetable_exact_seating.exact_seating``): the same
    inputs as that read, the quick seating only as the start, ``time_limit``
    seconds and every week listed. ``quick_seats``: the quick seating's
    ``seats`` from the same inputs (the best is never above it on the first
    count that differs). ``seconds``: the best seating's own time.

    ``assessed`` False and a ``reason`` (``no_student_demand``, ``too_large``,
    ``out_of_time``, ``not_proven``, ``assessment_failed``) when there is no
    best seating to show: its parts then stay unknown and the page keeps the
    quick seating's. Display only: it writes nothing, and no optimiser stage
    reads it. An English section with no one complete pattern raises
    ``IncompletePolicyPattern``, which the view words.
    """
    from core.services.timetable_exact_seating import ExactSeatingUnavailable, exact_seating

    result: dict[str, Any] = {
        "scenario_id": scenario_id,
        "assessed": False,
        "seats": _unknown_seats_only(),
        "quick_seats": _unknown_seats_only(),
        "assigned_student_clashes": {
            "count": None,
            "students": None,
            "assessed": False,
            "source": "best_seating",
        },
        "registration_blockers": {
            "assessed": False,
            "students": None,
            "requests": None,
            "courses": [],
        },
        "seconds": None,
    }
    try:
        sections = build_section_states_for_scenario(scenario_id)
        profiles = build_student_profiles_for_scenario(scenario_id)
    except IncompletePolicyPattern:
        raise
    except Exception:
        logger.exception("Could not read the seating inputs of scenario %s", scenario_id)
        result["reason"] = "assessment_failed"
        return result
    if not profiles:
        result["reason"] = "no_student_demand"
        return result
    try:
        tiers = (
            build_course_tier_map_for_scenario(scenario_id)
            if is_tiered_objective_enabled()
            else None
        )
        # The quick seating, exactly as the quality read runs it: the start,
        # and the counts the best is shown against.
        evaluation = evaluate_generated_timetable_candidate(
            candidate_id=f"best-seating:{scenario_id}",
            generated_sections=sections,
            student_profiles=profiles,
            course_rigidity=build_course_rigidity_for_scenario(scenario_id),
            section_instructor_ids=build_section_instructor_map_for_scenario(
                scenario_id, release_unteachable=False
            ),
            course_tiers=tiers,
        )
        result["quick_seats"] = _seat_tiers(evaluation)
        best = exact_seating(
            sections,
            profiles,
            tiers,
            hint=evaluation.assignment_states,
            time_limit=time_limit,
        )
        states = _best_states(best["seating"], sections, profiles)
        unseated = Counter(
            course for state in states.values() for course in state.unresolved_courses
        )
        if unseated != Counter(best["courses"]):
            raise ValueError("the best seating's states do not leave its counted requests")
        clash_pairs, clash_students = _seated_clash_counts(states, sections)
    except ExactSeatingUnavailable as exc:
        result["reason"] = exc.reason
        return result
    except IncompletePolicyPattern:
        raise
    except Exception:
        logger.exception("Could not apply the best seating of scenario %s", scenario_id)
        result["reason"] = "assessment_failed"
        return result
    if best["layout"] == "tiered":
        keys = ("assessed", "layout", "high_risk", "required", "flexible", "total")
    else:
        keys = ("assessed", "layout", "total")
    result.update(
        assessed=True,
        seats={key: best[key] for key in keys},
        assigned_student_clashes={
            "count": clash_pairs,
            "students": clash_students,
            "assessed": True,
            "source": "best_seating",
        },
        registration_blockers=_registration_blockers(scenario_id, states, sections),
        seconds=best["seconds"],
    )
    return result


def _unknown_seats_only() -> dict[str, Any]:
    """``seats`` when unknown, as the quality read starts it."""
    return {
        "assessed": False,
        "layout": None,
        "high_risk": None,
        "required": None,
        "flexible": None,
        "total": None,
    }


def _best_states(
    seating: Mapping[str, Mapping[str, str]],
    sections: list[SectionState],
    profiles: Mapping[str, StudentProfile],
) -> dict[str, StudentAssignmentState]:
    """The best seating as the quick seating's per-student states, for the
    panel's readers (``registration_blockers``, the clash count).

    Each student's seated sections and their meeting cells; each wanted course
    left without a seat gets the quick seating's own reason
    (``diagnose_unresolved``) over every section of the course, as the seating
    leaves them full, with reserve seats open to everyone, as the best seating
    counts them. Gap minutes are not measured (no reader of these needs them).
    """
    by_id = {section.section_id: section for section in sections}
    load: Counter[str] = Counter(
        section_id for courses in seating.values() for section_id in courses.values()
    )
    by_course: dict[str, list[SectionState]] = defaultdict(list)
    for section in sections:
        by_course[section.course_code].append(
            replace(
                section,
                current_enrollment=section.current_enrollment + load[section.section_id],
                enrolled_student_ids=set(),
            )
        )
    states: dict[str, StudentAssignmentState] = {}
    for student_id in sorted(profiles):
        state = StudentAssignmentState(student_id=student_id)
        for course, section_id in sorted(seating.get(student_id, {}).items()):
            state.assigned_sections[course] = section_id
            state.section_ids.add(section_id)
            for meeting in by_id[section_id].meetings:
                state.occupied_mask_by_day[meeting.day] = (
                    state.occupied_mask_by_day.get(meeting.day, 0) | meeting.mask
                )
        for course in sorted(set(profiles[student_id].recommended_courses)):
            if course not in state.assigned_sections:
                reason = diagnose_unresolved(by_course.get(course, []), state, allow_reserve=True)
                state.unresolved_courses[course] = UnresolvedReason(course, reason)
        states[student_id] = state
    return states


class _Seated(NamedTuple):
    """What this read's own seating leaves for the lens: the evaluation, when
    it ran to the end; ``no_demand`` when there was nobody to seat. Neither:
    the seating never ran or it raised, and the lens seats on its own.
    ``demands``: the demand rows the seating read, which the lens reuses."""

    evaluation: TimetableEvaluationResult | None = None
    no_demand: bool = False
    demands: list[StudentCourseDemand] | None = None


def build_scenario_quality(
    scenario_id: int,
    *,
    with_lens: bool = False,
    with_blockers: bool = False,
    with_lanes: bool = False,
    with_best: bool = False,
) -> dict[str, Any]:
    """The scenario's quality; ``with_lens`` adds ``plan_lens`` as its last key.

    Without the lens the answer and its reads are exactly what they always
    were. With it, the quality keys are the same and the lens comes from the
    same seating, inside the same one-teacher scope.

    ``with_blockers`` adds ``registration_blockers`` after the quality keys
    (before any lens): who cannot register for which course and what blocks
    them, read off the same seating (``timetable_registration_blockers``) for
    one more read, the placements. Without it nothing changes.

    ``with_lanes`` (only with the lens) adds ``board_lanes`` after it: each
    board's programme lanes (``timetable_board_lanes``) from that same seating,
    or ``null`` when they cannot be built. Display only; without it nothing
    changes.

    ``with_best`` adds ``best_seats`` after the quality keys (after any
    blockers, before any lens): the counts of the best seating the board
    allows (``timetable_exact_seating``), in ``seats``' shape, beside the
    greedy's own. It counts on the same inputs, so no read and no seating
    more. Display only; without it nothing changes.
    """
    from core.services.timetable_flags import is_one_teacher_active

    lanes = with_lens and with_lanes
    if is_one_teacher_active():
        from core.services.section_teacher_assignment import assignment_scope

        with assignment_scope(scenario_id):  # one teacher map for the whole panel
            return _quality_and_lens(
                scenario_id,
                with_lens=with_lens,
                with_blockers=with_blockers,
                with_lanes=lanes,
                with_best=with_best,
            )
    return _quality_and_lens(
        scenario_id,
        with_lens=with_lens,
        with_blockers=with_blockers,
        with_lanes=lanes,
        with_best=with_best,
    )


def _quality_and_lens(
    scenario_id: int,
    *,
    with_lens: bool,
    with_blockers: bool = False,
    with_lanes: bool = False,
    with_best: bool = False,
) -> dict[str, Any]:
    """Quality, then (``with_lens``) the plan lens from the same seating.

    The lens equals ``/plan-lens/``, plus ``programme_view`` (what each board
    programme's per-plan file shows; ``None`` when it cannot be built): it
    reads the evaluation's states when the seating ran; nobody to seat without
    demand; otherwise it seats on its own, so a quality failure that is not the
    seating's never reads as a failed seating. That own seating costs what
    ``/plan-lens/`` costs, even when the sections cannot be built: it reads the
    demand and builds every student's profile before the sections fail, and the
    lens reads the demand again (on the QA copy, about 2.5x plain quality, the
    same as the two reads apart). Any failure here is logged and the lens is
    ``None``; the quality keys are never touched.
    """
    result, seated = _build_scenario_quality(
        scenario_id, keep_demands=with_lens, with_blockers=with_blockers, with_best=with_best
    )
    if not with_lens:
        return result
    lens: dict[str, Any] | None
    seating: SeatingEvidence | None = None
    try:
        seating, demands = _lens_seating(seated), seated.demands
        # Drop the evaluation (every student's state) before the lens reads its
        # own inputs, so the two never sit in memory together: that keeps this
        # read's peak near quality's own on the 512 MB host.
        del seated
        if with_lanes and seating is None:
            # The lanes need the seating itself. With none from quality the
            # lens would seat on its own anyway: seat once here, for both.
            seating = section_assignment_evidence(scenario_id)
        lens = build_scenario_plan_lens(
            scenario_id, seating=seating, demands=demands, programme_view=True
        )
    except Exception:
        logger.exception(
            "Could not build the plan lens with the quality of scenario %s", scenario_id
        )
        lens = None
    result["plan_lens"] = lens
    if with_lanes:
        result["board_lanes"] = board_lanes_or_none(scenario_id, seating=seating, lens=lens)
    return result


def board_lanes_or_none(
    scenario_id: int, *, seating: SeatingEvidence | None, lens: dict[str, Any] | None
) -> dict[str, Any] | None:
    """The board lanes from one seating and its lens; ``None`` without a lens
    or when they cannot be built (logged once). Display only: imported here
    lazily, so no module the optimiser loads imports the lanes."""
    if lens is None:
        return None
    try:
        from core.services.timetable_board_lanes import build_board_lanes

        return build_board_lanes(scenario_id, seating=seating, lens=lens)
    except Exception:
        logger.exception("Could not build the board lanes of scenario %s", scenario_id)
        return None


def _lens_seating(seated: _Seated) -> SeatingEvidence | None:
    """The lens's evidence from this read's seating; ``None``: none was made."""
    if seated.evaluation is not None:
        return seating_evidence(
            seated.evaluation.assignment_states,
            grouping=seated.evaluation.quality_score.get("programme_grouping") or {},
        )
    if seated.no_demand:
        return SeatingEvidence(assessed=True, students=0)
    return None


def _build_scenario_quality(
    scenario_id: int,
    *,
    keep_demands: bool = False,
    with_blockers: bool = False,
    with_best: bool = False,
) -> tuple[dict[str, Any], _Seated]:
    """Quality, and what its seating leaves for a lens (``_Seated``).

    ``keep_demands``: hold the demand rows for a lens; without one they are
    let go before the seating, as they always were. ``with_blockers``: add
    ``registration_blockers``; ``with_best``: add ``best_seats`` (see
    ``build_scenario_quality``).

    ``english_access`` (after the seating keys) is the evaluator's English
    access side band as it is (``violations`` V, ``blocked_students``,
    ``time_unseated``, ``by_course``, ``pairs``, ``capacity_short``), present
    only when the evaluation carries it: the rule on and an English section
    placed.
    """
    result: dict[str, Any] = {
        "scenario_id": scenario_id,
        "instructor": {
            "working_days": None,
            "idle_minutes": None,
            "instructors": None,
            "assessed": False,
        },
        "soft_seats": {
            "unresolved": None,
            "assessed": False,
            "source": "canonical_assignment_evaluation",
        },
        "rooms": {
            "shortages": None,
            "missing": None,
            "undersized": None,
            "incompatible": None,
            "clashes": None,
            "physical_meetings": None,
            "assessed": False,
            "details": [],
        },
        "seats": {
            "assessed": False,
            "layout": None,
            "high_risk": None,
            "required": None,
            "flexible": None,
            "total": None,
        },
        "assigned_student_clashes": {
            "count": None,
            "students": None,
            "assessed": False,
            "source": "canonical_assignment_evaluation",
        },
    }
    if with_blockers:
        result["registration_blockers"] = {
            "assessed": False,
            "students": None,
            "requests": None,
            "courses": [],
        }
    if with_best:
        result["best_seats"] = _unknown_seats()
    try:
        result["rooms"] = _rooms(scenario_id)
    except Exception:
        logger.exception("Could not audit saved rooms for scenario %s", scenario_id)
        result["rooms"]["reason"] = "assessment_failed"

    try:
        sections = build_section_states_for_scenario(scenario_id)
        # A display read: a stored teacher counts as stored (fix plan D-H).
        instructor_ids = build_section_instructor_map_for_scenario(
            scenario_id, release_unteachable=False
        )
        metrics = instructor_schedule_metrics(sections, instructor_ids)
        result["instructor"] = {
            "working_days": metrics["working_days"],
            "idle_minutes": metrics["idle_minutes"],
            "instructors": metrics["affected_instructors"],
            "assessed": True,
        }
        from core.services.timetable_flags import is_one_teacher_active

        if is_one_teacher_active():
            # Days and idle count only the sections that have a teacher, so
            # the panel says how many do — a TBD section never reads as a
            # better week unseen.
            from core.services.section_teacher_assignment import coverage_of, load_assignment

            coverage = coverage_of(load_assignment(scenario_id))
            result["instructor"]["coverage"] = {
                "assigned": coverage["assigned"],
                "tbd": coverage["tbd"],
                "tbd_d10_floor": coverage["tbd_d10_floor"],
                "no_links": coverage["no_links"],
                "sections_total": coverage["sections_total"],
            }
    except Exception:
        logger.exception("Could not assess saved meetings for scenario %s", scenario_id)
        result["instructor"]["reason"] = "assessment_failed"
        return result, _Seated()

    try:
        # Read here, at the point the profile builder would read it, so a lens
        # asked with this read reuses the rows instead of reading them again.
        demands: list[StudentCourseDemand] | None = load_scenario_course_demands(scenario_id)
        profiles = build_student_profiles_for_scenario(scenario_id, demand_rows=demands)
        if not keep_demands:
            demands = None  # nothing reads them again: never held through the seating
        if not profiles:
            result["soft_seats"]["reason"] = "no_student_demand"
            result["seats"]["reason"] = "no_student_demand"
            result["assigned_student_clashes"]["reason"] = "no_student_demand"
            if with_blockers:
                result["registration_blockers"]["reason"] = "no_student_demand"
            if with_best:
                result["best_seats"]["reason"] = "no_student_demand"
            return result, _Seated(no_demand=True, demands=demands)
        tiers = (
            build_course_tier_map_for_scenario(scenario_id)
            if is_tiered_objective_enabled()
            else None
        )
        regular_first = is_regular_first_seating_enabled()
        evaluation = evaluate_generated_timetable_candidate(
            candidate_id=f"quality:{scenario_id}",
            generated_sections=sections,
            student_profiles=profiles,
            course_rigidity=build_course_rigidity_for_scenario(scenario_id),
            section_instructor_ids=instructor_ids,
            course_tiers=tiers,
            regular_first=regular_first,
        )
        # Everything is read off the one evaluation before any of it is stored,
        # so a failure leaves all three parts unknown together.
        unresolved = soft_unresolved_count(evaluation)
        seats = _seat_tiers(evaluation)
        clash_pairs, clash_students = _assignment_clash_counts(evaluation, sections)
        result["soft_seats"].update(unresolved=unresolved, assessed=True)
        result["seats"] = seats
        result["assigned_student_clashes"].update(
            count=clash_pairs,
            students=clash_students,
            assessed=True,
        )
        # The English access rule's measure (docs/ENGLISH-ACCESS-DOR.md H.37),
        # copied from the evaluator's side band: no second evaluation. Present
        # only when the evaluator set it (TIMETABLE_ENGLISH_ACCESS_RULE on and an
        # English section on the board), so with the rule off the payload is
        # exactly what it always was.
        english_access = evaluation.quality_score.get("english_access")
        if english_access is not None:
            result["english_access"] = english_access
        # What the regular-first re-seating did (TIMETABLE_REGULAR_FIRST_SEATING):
        # present only with the switch on, so off the payload is as it was.
        if regular_first:
            result["regular_first_seating"] = evaluation.quality_score.get("regular_first_seating")
    except Exception:
        logger.exception("Could not assess saved student seating for scenario %s", scenario_id)
        result["soft_seats"]["reason"] = "assessment_failed"
        result["seats"]["reason"] = "assessment_failed"
        result["assigned_student_clashes"]["reason"] = "assessment_failed"
        if with_blockers:
            result["registration_blockers"]["reason"] = "assessment_failed"
        if with_best:
            result["best_seats"]["reason"] = "assessment_failed"
        return result, _Seated()
    if with_best:
        result["best_seats"] = best_seat_counts(scenario_id, sections, profiles, tiers, evaluation)
    if with_blockers:
        result["registration_blockers"] = _registration_blockers(
            scenario_id, evaluation.assignment_states, sections
        )
    return result, _Seated(evaluation=evaluation, demands=demands)


def _registration_blockers(
    scenario_id: int, states: Mapping[str, StudentAssignmentState], sections: list[SectionState]
) -> dict[str, Any]:
    """Who cannot register and what blocks them, off a seating's per-student
    states (this read's, or the best seating's: ``build_best_seating``).

    Its own failure is logged and leaves it unknown; it never touches the
    quality keys, which the seating has already answered.
    """
    from core.models import SectionPlacement
    from core.services.timetable_registration_blockers import registration_blockers

    try:
        placements = [
            {
                "id": row["id"],
                "board_id": row["board_id"],
                "course_key": row["term_section__course_key"] or row["term_section__course_code"],
                "section": row["term_section__section"],
            }
            for row in SectionPlacement.objects.filter(board__scenario_id=scenario_id).values(
                "id",
                "board_id",
                "term_section__course_key",
                "term_section__course_code",
                "term_section__section",
            )
        ]
        return registration_blockers(states, sections, placements)
    except Exception:
        logger.exception("Could not name the registration blockers of scenario %s", scenario_id)
        return {
            "assessed": False,
            "students": None,
            "requests": None,
            "courses": [],
            "reason": "assessment_failed",
        }
