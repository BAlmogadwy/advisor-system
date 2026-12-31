from __future__ import annotations

from collections import defaultdict
from copy import copy
from typing import Any

from core.services import timetable_student_assignment as ssa
from core.services.timetable_assignment_models import (
    SectionState,
    StudentAssignmentState,
    StudentProfile,
    TimetableEvaluationResult,
)
from core.services.timetable_constraints import count_instructor_availability_violations
from core.services.timetable_english_access import (
    EnglishDemand,
    english_access_band,
    is_english_course,
)
from core.services.timetable_flags import (
    is_english_access_rule_enabled,
    is_gap_regular_students_only_enabled,
    is_planned_by_groups,
    is_tiered_objective_enabled,
)
from core.services.timetable_instructor_availability import bound_availability
from core.services.timetable_late_classes import avoiding_late_classes, late_classes
from core.services.timetable_optimisation_policy import (
    english_access_facts,
    evaluation_order_key,
    instructor_schedule_metrics,
)
from core.services.timetable_pr4_instructor import (
    count_instructor_daily_overloads,
    get_instructor_daily_cap,
    is_instructor_daily_cap_enabled,
)
from core.services.timetable_quality import evaluate_timetable_quality
from core.services.timetable_room_supply import rooms_in_force
from core.services.timetable_same_course import section_pairs
from core.services.timetable_section_holders import holders_in_force


def _working_copy(sections: list[SectionState]) -> list[SectionState]:
    """An independent copy of ``sections`` that seating can mutate freely.

    Seating only ever changes a section's ``current_enrollment`` and
    ``enrolled_student_ids``; everything else is an immutable scalar or a frozen
    ``SectionMeeting``. So copy those two (plus the meetings *list*, so even an
    in-place list edit stays isolated) and share the immutable meetings, instead
    of paying ``deepcopy`` to rebuild every meeting on every evaluation.
    """
    clones: list[SectionState] = []
    for section in sections:
        clone = copy(section)
        clone.meetings = list(section.meetings)
        clone.enrolled_student_ids = set(section.enrolled_student_ids)
        clones.append(clone)
    return clones


def evaluate_generated_timetable_candidate(
    candidate_id: str,
    generated_sections: list[SectionState],
    student_profiles: dict[str, StudentProfile],
    course_rigidity: dict[str, float],
    section_instructor_ids: dict[str, frozenset[int]] | None = None,
    course_tiers: dict[str, str] | None = None,
    regular_first: bool = False,
) -> TimetableEvaluationResult:
    """Seat the students on ``generated_sections`` and score the result.

    ``regular_first`` (default off): end the seating with the regular-first
    re-seating (``timetable_regular_first``) and report it in
    ``quality_score["regular_first_seating"]``. Only the reads that show the
    seating pass it (under ``TIMETABLE_REGULAR_FIRST_SEATING``); the optimiser's
    trial evaluations never do.
    """
    working_sections = _working_copy(generated_sections)
    sections_by_id = ssa.build_sections_by_id(working_sections)
    sections_by_course = ssa.build_sections_by_course(sections_by_id)
    grouping: dict[str, Any] = {}
    # Fresh per evaluation, like the working copy: the grouping pass's change
    # to each section's reserve use, which the reserve readers below subtract.
    reserve_shift: dict[str, int] = {}
    regular_first_report: dict[str, Any] = {}
    states, unresolved_ids = ssa.assign_students_to_sections(
        student_profiles,
        sections_by_id,
        sections_by_course,
        course_rigidity,
        course_tiers=course_tiers if is_tiered_objective_enabled() else None,
        grouping_report=grouping,
        reserve_shift=reserve_shift,
        regular_first=regular_first,
        regular_first_report=regular_first_report,
    )
    score = ssa.evaluate_assignability_lexicographic(
        states,
        student_profiles,
        sections_by_id,
        section_instructor_ids,
        course_tiers,
        reserve_shift=reserve_shift,
    )
    quality_score = evaluate_timetable_quality(working_sections, states)
    if grouping:
        # Side-band only, present only when a section is marked "mainly for
        # programme": what the grouping did and what it cost in student gap.
        # Never part of ``score``; without marks the dict is exactly as before.
        quality_score["programme_grouping"] = grouping
    if regular_first:
        # Side-band only, present only when asked for: what the regular-first
        # re-seating did. Never part of ``score``.
        quality_score["regular_first_seating"] = regular_first_report
    if is_gap_regular_students_only_enabled():
        # Side-band, ON only: both numbers, so visitors' gap stays visible even
        # though the objective no longer counts it. Absent when the flag is off.
        quality_score["student_gap"] = {
            "regular_only": True,
            **ssa.student_gap_split(states, student_profiles),
        }
    quality_score["instructor_schedule"] = instructor_schedule_metrics(
        working_sections, section_instructor_ids
    )
    # Side-band only — never part of ``score``. Reports how many instructor-day
    # sessions exceed the cap (0 when compliant / flag off / no instructor map),
    # so the structural cap can be observed without disturbing the tuple.
    overload_count = 0
    if section_instructor_ids and is_instructor_daily_cap_enabled():
        overload_count = count_instructor_daily_overloads(
            sections_by_id, section_instructor_ids, get_instructor_daily_cap()
        )
    # Side-band only (``TIMETABLE_INSTRUCTOR_AVAILABILITY``, inside a run's scope):
    # meetings a charged teacher may not teach, which every acceptance relation
    # that vetoes a rise in overloads also vetoes. The sections each improvement
    # stage locks as online never move there, so they are left out. Absent when
    # no rule binds a teacher of the run (no key, no cost). This is a delta net
    # over the sections a stage can move, NOT the count of the board: the
    # authoritative number staff see is ``result["instructor_availability_report"]``
    # (``scenario_instructor_availability_report``: the persisted board under the
    # map in force, every section, the one online predicate).
    availability = bound_availability() if section_instructor_ids else None
    if availability:
        quality_score["instructor_availability"] = {
            "violations": count_instructor_availability_violations(
                sections_by_id,
                section_instructor_ids,
                availability,
                exempt=[
                    sid
                    for sid, section in sections_by_id.items()
                    if section.is_online or section.delivery_is_online
                ],
            )
        }
    # Side-band only (``TIMETABLE_SAME_TIME_TEACHERS``, inside a run's holders): how
    # many classes want one of the same teacher's other section right before or
    # after them, and how many of those stand apart. The rankings charge for each
    # (``ranked_score``), and an optional move raises ``apart`` only for something that
    # comes first (``section_pairs_refuse``). Never part of ``score``; absent with the
    # rule off.
    holders = holders_in_force()
    if holders is not None:
        pairs = section_pairs(ssa.same_course_windows(working_sections), holders)
        quality_score["section_pairs"] = {"wanted": pairs.wanted, "apart": pairs.apart}
        if ssa.is_tiered_score(score) and is_planned_by_groups(working_sections):
            # What the distances cost. It stands in the tiered score too, but after the
            # waiting, where nothing pays for it; the rankings read it from here. (The
            # older score has it in the waiting.)
            quality_score["section_pairs"]["price"] = pairs.price
    # Side-band only (``TIMETABLE_GROUP_WEEK``, inside a run's rooms): the minutes a week in
    # which a class finds no room. The rankings count them (``ranked_score``), and an
    # optional move adds to them only when it seats many (``lost_room_refuses``). Never part
    # of ``score``; absent with the switch off.
    rooms = rooms_in_force()
    if rooms is not None and is_planned_by_groups(working_sections):
        quality_score["minutes_without_room"] = rooms.minutes_without_room(working_sections)
    # Side-band only (a timetable that avoids late classes, inside its run's scope): how many
    # classes a week start late. The rankings charge for each (``ranked_score``), and an
    # optional move adds one only for something that comes first (``late_class_refuses``).
    # Never part of ``score``; absent for every other timetable.
    if avoiding_late_classes():
        quality_score["late_classes"] = late_classes(working_sections)
    # Side-band only (``TIMETABLE_ENGLISH_ACCESS_RULE``, docs/ENGLISH-ACCESS-DOR.md
    # C.12): the English access measure V, the blocked students B, the seating's
    # English time losses E_time, and their explanation, JSON-ready. Present only
    # with the rule on and an English section on the board; never part of
    # ``score``, so every other key is exactly as with the rule off. The demand is
    # indexed once per profiles object (``EnglishDemand.from_profiles``).
    if is_english_access_rule_enabled() and any(
        is_english_course(section.course_code) for section in working_sections
    ):
        quality_score["english_access"] = english_access_band(
            sections_by_id, EnglishDemand.from_profiles(student_profiles), states
        )
    return TimetableEvaluationResult(
        candidate_id=candidate_id,
        lexicographic_score=score,
        assignment_states=states,
        unresolved_student_ids=unresolved_ids,
        hotspot_courses=extract_hotspot_courses(states),
        capacity_pressure_courses=extract_capacity_pressure_courses(states),
        reserve_heavy_sections=extract_reserve_heavy_sections(
            sections_by_id, reserve_shift=reserve_shift
        ),
        quality_score=quality_score,
        instructor_overload_count=overload_count,
    )


def hotspot_course_counts(states: dict[str, StudentAssignmentState]) -> list[tuple[str, int]]:
    """Each course some students got no section of because every section
    clashes with their other courses (``all_clash``), or the ones that do not
    clash are full or held in reserve (``mixed_blockers``), with how many
    students: the most first, then by course."""
    course_failures: dict[str, int] = defaultdict(int)
    for state in states.values():
        for course_code, unres_reason in state.unresolved_courses.items():
            if unres_reason.reason in ("all_clash", "mixed_blockers"):
                course_failures[course_code] += 1
    return sorted(course_failures.items(), key=lambda x: (-x[1], x[0]))


def extract_hotspot_courses(states: dict[str, StudentAssignmentState]) -> list[str]:
    return [course for course, _count in hotspot_course_counts(states)]


def hotspot_result_fields(evaluation: TimetableEvaluationResult, limit: int = 10) -> dict:
    """An optimise result's hotspot fields: the engine's first ``limit``
    courses (``hotspot_courses``, as the search uses them) and how many
    students each leaves without a section (``hotspot_students``), counted
    from the same assignment."""
    counts = dict(hotspot_course_counts(evaluation.assignment_states))
    top = list(evaluation.hotspot_courses[:limit])
    return {"hotspot_courses": top, "hotspot_students": {c: counts.get(c, 0) for c in top}}


def extract_capacity_pressure_courses(
    states: dict[str, StudentAssignmentState],
) -> list[str]:
    capacity_failures: dict[str, int] = defaultdict(int)
    for state in states.values():
        for course_code, unres_reason in state.unresolved_courses.items():
            if unres_reason.reason in ("full", "reserve_only"):
                capacity_failures[course_code] += 1
    return [
        course for course, _count in sorted(capacity_failures.items(), key=lambda x: (-x[1], x[0]))
    ]


def extract_reserve_heavy_sections(
    sections_by_id: dict[str, SectionState],
    threshold: float = 0.5,
    reserve_shift: dict[str, int] | None = None,
) -> list[tuple[str, float]]:
    """Sections whose reserve use is at least ``threshold`` of their reserve.

    ``reserve_shift`` is the grouping pass's per-section change in reserve use
    (``assign_students_to_sections``), subtracted: a marked section that fills
    its reserve by re-sectioning within the course is not capacity pressure, so
    it is neither listed nor made a search priority because of that.
    """
    shift = reserve_shift or {}
    heavy: list[tuple[str, float]] = []
    for sec_id, sec in sections_by_id.items():
        if sec.reserve_capacity > 0:
            ratio = (sec.reserve_used() - shift.get(sec_id, 0)) / sec.reserve_capacity
            if ratio >= threshold:
                heavy.append((sec_id, ratio))
    heavy.sort(key=lambda x: (-x[1], x[0]))
    return heavy


def rank_timetable_candidates(
    candidate_list: list[dict[str, Any]],
    student_profiles: dict[str, StudentProfile],
    course_rigidity: dict[str, float],
    section_instructor_ids: dict[str, frozenset[int]] | None = None,
    course_tiers: dict[str, str] | None = None,
) -> list[TimetableEvaluationResult]:
    results: list[TimetableEvaluationResult] = []
    for candidate in candidate_list:
        results.append(
            evaluate_generated_timetable_candidate(
                candidate_id=candidate["id"],
                generated_sections=candidate["sections"],
                student_profiles=student_profiles,
                course_rigidity=course_rigidity,
                section_instructor_ids=section_instructor_ids,
                course_tiers=course_tiers,
            )
        )
    return rank_evaluated_candidates(results)


def rank_evaluated_candidates(
    results: list[TimetableEvaluationResult],
) -> list[TimetableEvaluationResult]:
    """Rank candidates already evaluated, exactly as :func:`rank_timetable_candidates`
    does: the original order, then the English access rank (Generate's English
    survey ranks its builds with it)."""
    return _english_access_rank(sorted(results, key=_original_rank_key))


def _original_rank_key(r: TimetableEvaluationResult) -> tuple:
    """The rank without the English access rule: the policy key, penalty, id."""
    return (
        evaluation_order_key(r),
        int((r.quality_score or {}).get("penalty") or 0),
        r.candidate_id,
    )


def _english_access_rank(
    ranked: list[TimetableEvaluationResult],
) -> list[TimetableEvaluationResult]:
    """The English access rule in the candidate rank (docs/ENGLISH-ACCESS-DOR.md
    C.16), on a list already in the original order.

    ``best`` is the original first. The eligible candidates place at least as
    many sections as ``best`` and have each of the four hard student positions
    no worse than its own: they come first, by (V, original order); the rest
    follow in the original order. So V never rewards a board that places fewer
    sections (a dropped or unplaced blocking section lowers V) and is never
    bought with a hard student position. With the rule off, or no English access
    band on ``best``, the original order is returned unchanged.
    """
    if not ranked:
        return ranked
    best = ranked[0]
    facts = english_access_facts(best)
    if facts is None:
        return ranked
    hard = tuple(best.lexicographic_score)[:4]
    length = len(best.lexicographic_score)
    eligible: list[tuple[int, int, TimetableEvaluationResult]] = []
    rest: list[TimetableEvaluationResult] = []
    for position, result in enumerate(ranked):
        mine = english_access_facts(result)
        score = tuple(result.lexicographic_score)
        if (
            mine is not None
            and mine[1] >= facts[1]
            and len(score) == length
            and all(new <= old for new, old in zip(score[:4], hard, strict=True))
        ):
            eligible.append((mine[0], position, result))
        else:
            rest.append(result)
    eligible.sort(key=lambda row: (row[0], row[1]))
    return [result for _v, _position, result in eligible] + rest
