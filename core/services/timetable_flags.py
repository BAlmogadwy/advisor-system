"""Planner-stack flag helpers — single source of truth.

PR6 introduced ``is_stage_telemetry_enabled``, PR7 ``is_async_planner_enabled``,
PR8 ``is_async_job_ui_enabled`` / ``is_async_job_ui_effective``. Each
originally lived in its own service module. This module consolidates
them so callers have one import path. The original modules keep
back-compat re-exports (PR9 does not rewrite consumer call sites).

Every helper is a thin ``bool(getattr(settings, ..., False))`` wrapper —
no caching, no env parsing, no logic. Settings defaults are defined
in ``config/settings.py`` and overridable via env vars.
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any

from django.conf import settings

STAGE_TELEMETRY_SETTING = "TIMETABLE_PR6_STAGE_TELEMETRY_ENABLED"
ASYNC_PLANNER_SETTING = "TIMETABLE_PR7_ASYNC_PLANNER_ENABLED"
ASYNC_JOB_UI_SETTING = "TIMETABLE_PR8_ASYNC_JOB_UI_ENABLED"
TIERED_OBJECTIVE_SETTING = "TIMETABLE_TIERED_OBJECTIVE_ENABLED"
ONLINE_GAP_EXCLUSION_SETTING = "TIMETABLE_ONLINE_GAP_EXCLUSION_ENABLED"
TIERED_T2_TOLERANCE_SETTING = "TIMETABLE_TIERED_T2_TOLERANCE"
TIERED_SOFT_GAP_BUDGET_SETTING = "TIMETABLE_TIERED_SOFT_GAP_BUDGET"
GAP_REGULAR_STUDENTS_ONLY_SETTING = "TIMETABLE_GAP_REGULAR_STUDENTS_ONLY"
REGULAR_FIRST_SEATING_SETTING = "TIMETABLE_REGULAR_FIRST_SEATING"
REQUIRED_SECTION_GUARANTEE_SETTING = "TIMETABLE_REQUIRED_SECTION_GUARANTEE_ENABLED"
SECTION_DAY_SPREAD_SETTING = "TIMETABLE_SECTION_DAY_SPREAD"
SECTION_DAY_SPREAD_WEIGHT_SETTING = "TIMETABLE_SECTION_DAY_SPREAD_WEIGHT"
ONLINE_EVENING_WINDOWS_SETTING = "TIMETABLE_ONLINE_EVENING_WINDOWS"
INSTRUCTOR_AVAILABILITY_SETTING = "TIMETABLE_INSTRUCTOR_AVAILABILITY"
ENGLISH_ACCESS_RULE_SETTING = "TIMETABLE_ENGLISH_ACCESS_RULE"
ENGLISH_BUNDLE_BALANCE_SETTING = "TIMETABLE_ENGLISH_BUNDLE_BALANCE"
ENGLISH_BUNDLE_CHOICE_SETTING = "TIMETABLE_ENGLISH_BUNDLE_CHOICE"
ENGLISH_BUNDLE_CHOICE_MAX_PLANS_SETTING = "TIMETABLE_ENGLISH_BUNDLE_CHOICE_MAX_PLANS"
ENGLISH_BUNDLE_CHOICE_FINALISTS_SETTING = "TIMETABLE_ENGLISH_BUNDLE_CHOICE_FINALISTS"
ENGLISH_ACCESS_REPAIR_MAX_EVALUATIONS_SETTING = "TIMETABLE_ENGLISH_ACCESS_REPAIR_MAX_EVALUATIONS"
ENGLISH_ACCESS_REPAIR_SECONDS_SETTING = "TIMETABLE_ENGLISH_ACCESS_REPAIR_SECONDS"
EXACT_OPTIMISE_SETTING = "TIMETABLE_EXACT_OPTIMISE"
EXACT_OPTIMISE_SECONDS_SETTING = "TIMETABLE_EXACT_OPTIMISE_SECONDS"
EXACT_OPTIMISE_MAX_MOVES_SETTING = "TIMETABLE_EXACT_OPTIMISE_MAX_MOVES"
EXACT_OPTIMISE_MAX_WORK_SETTING = "TIMETABLE_EXACT_OPTIMISE_MAX_WORK"


def is_stage_telemetry_enabled() -> bool:
    return bool(getattr(settings, STAGE_TELEMETRY_SETTING, False))


def is_tiered_objective_enabled() -> bool:
    """Gate the course-tier-aware lexicographic objective.

    When True the candidate evaluator returns the 9-element tiered tuple
    (high-risk / clash / T1 / T2-over-tolerance / real-gap / soft /
    reserve / spread / instructor-idle). When False the score keeps its
    legacy 6-tuple (or 7-tuple under the instructor-gap flag) shape *and*
    values, so optimiser output is byte-identical to pre-feature.
    """
    return bool(getattr(settings, TIERED_OBJECTIVE_SETTING, False))


def is_online_gap_exclusion_enabled() -> bool:
    """Gate excluding ONLINE sessions from the student/instructor gap chains.

    An online class is attended remotely, so it neither creates nor bridges an
    on-campus gap. Read ONCE where ``SectionState``s are built (not in the gap
    hot loop): with this off no section is ever flagged online, so the previous
    online-blind numbers are reproduced byte-for-byte.
    """
    return bool(getattr(settings, ONLINE_GAP_EXCLUSION_SETTING, False))


def get_tiered_t2_tolerance() -> int:
    """Per-T2-course unresolved-seat tolerance (default 3).

    Up to this many unresolved seats in a single Tier-2 course are treated
    as *soft* (objective position E); the excess is *near-hard* (position
    C). Clamped at zero — a negative misconfig would let a strictly-worse
    candidate score better, so it is floored here at read time.
    """
    return max(0, int(getattr(settings, TIERED_T2_TOLERANCE_SETTING, 3)))


def get_tiered_soft_gap_budget() -> int:
    """Gap-minutes a single soft-tier unresolved seat is 'worth' (default 120).

    The tiered objective's student-cost position is
    ``real_gap_minutes + budget * soft_unresolved``, so the optimiser seats a
    soft (Tier-3 / Tier-2-within-tolerance) course exactly when doing so adds
    fewer than ``budget`` gap-minutes, and declines when it costs more — a
    bounded trade between schedule quality and gen-ed enrolment. 0 reproduces
    strict quality-first (gaps always beat gen-ed). Floored at 0.
    """
    return max(0, int(getattr(settings, TIERED_SOFT_GAP_BUDGET_SETTING, 120)))


def is_gap_regular_students_only_enabled() -> bool:
    """Gate counting only REGULAR (non-visitor) students' gap-minutes (default OFF).

    A visitor is a cross-term student (``StudentProfile.is_visitor``, from the
    persisted ``ScenarioStudentCourseRequest.is_cross_term``). With the flag off
    every student's gap counts and all output is byte-identical to before.
    """
    return bool(getattr(settings, GAP_REGULAR_STUDENTS_ONLY_SETTING, False))


def is_regular_first_seating_enabled() -> bool:
    """Gate the regular-first re-seating (``core.services.timetable_regular_first``),
    default OFF. A regular student is ``StudentProfile.is_regular``, never the
    cross-term "visitor" above. Off, profiles carry no regular flag and every
    seating is byte-identical to before."""
    return bool(getattr(settings, REGULAR_FIRST_SEATING_SETTING, False))


def is_required_section_guarantee_enabled() -> bool:
    """Gate the active retry that reinstates a required section the V2
    pipeline dropped (see ``core.services.timetable_required_sections``).

    Default True: placing every section the section-planning budget calls
    for is a hard rule, not a stakeholder trade-off. Detection/reporting
    (``find_missing_required_sections``) always runs regardless of this flag;
    only the retry call and the rollback-gate entry are gated.
    """
    return bool(getattr(settings, REQUIRED_SECTION_GUARANTEE_SETTING, True))


ONE_TEACHER_PER_SECTION_SETTING = "TIMETABLE_ONE_TEACHER_PER_SECTION"


def is_one_teacher_active() -> bool:
    """Charge each section to exactly one teacher (or to nobody) — default OFF.

    The list of a course (``course_teachers``) says who MAY teach it. With this
    off every teacher named there is charged with every section of it at once, as
    before. On, ``core.services.section_teacher_assignment`` picks one teacher per
    section and every instructor rule reads that map. It needs the links flag too:
    the eligible teachers come from the lists, and with it off there are none.
    """
    return bool(getattr(settings, ONE_TEACHER_PER_SECTION_SETTING, False)) and bool(
        getattr(settings, "TIMETABLE_INSTRUCTOR_LINKS_ENABLED", False)
    )


SAME_TIME_TEACHERS_SETTING = "TIMETABLE_SAME_TIME_TEACHERS"


def is_same_time_teachers_active() -> bool:
    """Two sections of one course may meet when different people teach them — default OFF.

    ``core.services.timetable_section_holders`` holds the rule (owner, 2026-12-30).
    It asks who teaches each section, so it needs one teacher per section too: with
    that off every linked teacher is charged with every section of the course, and
    two of them at one time are a clash for all of them. And it needs the teacher
    clash filter: without it nothing keeps the two sections of one person apart.
    """
    return (
        bool(getattr(settings, SAME_TIME_TEACHERS_SETTING, False))
        and bool(getattr(settings, "TIMETABLE_PR4_INSTRUCTOR_CLASH_ENABLED", False))
        and is_one_teacher_active()
    )


#: Said when the new scheduler engine is asked for while the rule above is on: it keeps
#: every two sections of a course apart, and knows no supposed teacher.
SCHEDULER_NOT_WITH_SAME_TIME = (
    "The new scheduler engine does not know which sections of a course may be at the same "
    "time: use the current generator."
)


DEPARTMENT_SECTIONS_SETTING = "TIMETABLE_DEPARTMENT_SECTIONS"


def is_department_sections_active() -> bool:
    """Each department opens the sections of its own students — default OFF.

    ``core.services.section_homes`` counts them, ``section_home_plan`` keeps whose they
    are (owner, 2026-12-30). It comes with the rule above: with every two sections of a
    course apart, a week of several departments has no room for the sections it counts,
    and the new scheduler engine, which seats by its own rules, stays out with it.
    """
    return bool(getattr(settings, DEPARTMENT_SECTIONS_SETTING, False)) and (
        is_same_time_teachers_active()
    )


GROUP_WEEK_SETTING = "TIMETABLE_GROUP_WEEK"


def is_group_week_active() -> bool:
    """Generate also plans the week group by group — default OFF.

    ``core.services.timetable_group_week`` plans it, ``timetable_group_week_candidates``
    puts it among the candidates (owner, 2026-12-30). It comes with the two rules above:
    the groups are the regular students of a department, and two sections of one teacher
    stand back to back while others may meet.
    """
    return bool(getattr(settings, GROUP_WEEK_SETTING, False)) and is_department_sections_active()


def is_of_several_departments(sections: Iterable[Any]) -> bool:
    """Whether the timetable of these sections (``SectionState``) is of several departments:
    only then does a section have one."""
    return any(section.home for section in sections)


def is_planned_by_groups(sections: Iterable[Any]) -> bool:
    """Whether the week of these sections (``SectionState``) is planned group by group: the
    switch is on, and their timetable is of several departments or avoids late classes. Any
    other timetable of one department is built and ranked as before."""
    from core.services.timetable_late_classes import avoiding_late_classes

    return is_group_week_active() and (
        avoiding_late_classes() or is_of_several_departments(sections)
    )


def get_group_week_ceiling_seconds() -> float:
    """The most seconds the planning may take. It stops on counted tries long before; a
    machine that needs longer keeps the weeks finished by then, and the run says so."""
    return float(getattr(settings, "TIMETABLE_GROUP_WEEK_CEILING_SECONDS", 600.0))


SECTION_PROGRAMME_PREFERENCE_SETTING = "TIMETABLE_SECTION_PROGRAMME_PREFERENCE"


def is_section_programme_preference_enabled() -> bool:
    """Honour "mainly for programme X" section marks — default OFF.

    Read where ``SectionState``s are built (the only gate on seating, like
    ``is_online``), by the placement/lens payloads, the mark endpoint, the repair
    fingerprint and the scheduler bridge. Off, every state carries "" and the
    grouping pass is never entered, so all output is byte-identical. The stored
    marks themselves are data and are kept (and copied) either way.
    """
    return bool(getattr(settings, SECTION_PROGRAMME_PREFERENCE_SETTING, False))


def is_section_day_spread_enabled() -> bool:
    """Prefer a two- or three-meeting section's meetings on non-consecutive days — default OFF.

    Read ONCE per board by the greedy placer, once per solve by the two CP-SAT
    builders and once per run by the improvement stages that move meetings (local
    search v2, chains, annealing, the load balancer, the CP-SAT polisher, secondary
    recovery, the instructor cap / clash repairs and compaction), never by manual
    moves, validation or the evaluator. Off, no engine reads the weight and all
    output is byte-identical.
    """
    return bool(getattr(settings, SECTION_DAY_SPREAD_SETTING, False))


def get_section_day_spread_weight() -> int:
    """Soft-cost units one consecutive-day pair costs a 2- or 3-meeting section (default 40).

    Floored at 0, like ``get_tiered_t2_tolerance``: a negative setting would
    reward consecutive days.
    """
    return max(0, int(getattr(settings, SECTION_DAY_SPREAD_WEIGHT_SETTING, 40)))


def is_online_evening_windows_enabled() -> bool:
    """Online courses meet only in the online evening windows — default OFF.

    Read only by ``timetable_online_windows.active_online_windows``, which the
    automatic placers and movers call (never manual moves, validation, previews,
    the readiness check or the evaluator). Off, it returns no window and every
    engine is byte-identical.
    """
    return bool(getattr(settings, ONLINE_EVENING_WINDOWS_SETTING, False))


def is_instructor_availability_enabled() -> bool:
    """Per-instructor teaching-time rules bind the automatic stages — default OFF.

    Read only by ``timetable_instructor_availability.rules_enabled`` (which also
    needs one teacher per section); every stage asks that module for the
    availability object instead of reading this. Off, every engine is
    byte-identical.
    """
    return bool(getattr(settings, INSTRUCTOR_AVAILABILITY_SETTING, False))


def is_english_access_rule_enabled() -> bool:
    """The English access rule (``docs/ENGLISH-ACCESS-DOR.md``) — default ON.

    Read at call time, never cached, so ``override_settings`` and the bench's
    ``--set`` take effect at once. With it on, an English-policy course's Tier-2
    tolerance is 0 in the tiered score (``timetable_student_assignment``; its tier
    is the plan-count one, never pinned) and the evaluator adds the
    ``english_access`` side band (``timetable_candidate_eval``). The measure itself
    (``timetable_english_access``) reads no flag: its callers do. Off, every number
    is byte-identical to before.
    """
    return bool(getattr(settings, ENGLISH_ACCESS_RULE_SETTING, True))


def is_english_bundle_balance_enabled() -> bool:
    """Balance English sections across the AM and PM bundles — default ON.

    A sub-flag: True only while the rule itself is on.
    """
    return is_english_access_rule_enabled() and bool(
        getattr(settings, ENGLISH_BUNDLE_BALANCE_SETTING, True)
    )


def is_english_bundle_choice_enabled() -> bool:
    """Generate chooses the English bundles by score (owner decision D19) — default ON.

    Generate surveys every other split of each English course's sections
    between the AM and PM bundles (``timetable_optimizer_v2.
    _survey_english_bundle_plans``), then the runner finishes the whole run
    again under the best-ranked splits and keeps the best FINISHED timetable
    (``timetable_v2_runner._english_bundle_tries``), so a Generate never ends
    worse than its own first run. Off, Generate is as before. Read only with
    the English access rule on, like the bundle balance (D4: rule off changes
    nothing). Read at call time, never cached.
    """
    return is_english_access_rule_enabled() and bool(
        getattr(settings, ENGLISH_BUNDLE_CHOICE_SETTING, True)
    )


def get_english_bundle_choice_max_plans() -> int:
    """At most this many English survey builds per Generate (default 8, floored at 0).

    Every arrangement is surveyed while there are no more than this many; beyond
    it each English course is varied alone, the others kept as the winner had them.
    """
    return max(0, int(getattr(settings, ENGLISH_BUNDLE_CHOICE_MAX_PLANS_SETTING, 8)))


def get_english_bundle_choice_finalists() -> int:
    """How many of the best-surveyed English arrangements Generate finishes as
    whole runs of their own (default 2, floored at 0). Each one costs about one
    more Generate; 0 runs neither the survey nor a try."""
    return max(0, int(getattr(settings, ENGLISH_BUNDLE_CHOICE_FINALISTS_SETTING, 2)))


def get_english_access_repair_max_evaluations() -> int:
    """Full evaluations the closing English-access pass may spend (default 60, floored at 0)."""
    return max(0, int(getattr(settings, ENGLISH_ACCESS_REPAIR_MAX_EVALUATIONS_SETTING, 60)))


def get_english_access_repair_seconds() -> float:
    """Wall seconds the closing English-access pass may spend (default 30, floored at 0)."""
    return max(0.0, float(getattr(settings, ENGLISH_ACCESS_REPAIR_SECONDS_SETTING, 30)))


def is_exact_optimise_enabled() -> bool:
    """Optimise Current's exact seat stage (docs/EXACT-OPTIMISE-DOR.md) —
    default OFF. Read at call time, never cached.
    Off, the optimiser never loads the exact seating modules and is
    byte-identical to before."""
    return bool(getattr(settings, EXACT_OPTIMISE_SETTING, False))


def get_exact_optimise_seconds() -> float:
    """The exact seat stage's wall-clock ceiling per run (default 120, floored at 0)."""
    return max(0.0, float(getattr(settings, EXACT_OPTIMISE_SECONDS_SETTING, 120.0)))


def get_exact_optimise_max_moves() -> int:
    """Moves the exact seat stage may take per run (default 20, floored at 0)."""
    return max(0, int(getattr(settings, EXACT_OPTIMISE_MAX_MOVES_SETTING, 20)))


def get_exact_optimise_max_work() -> int:
    """The exact seat stage's work cap per run: moves proven plus its acceptance
    rule's greedy evaluations (default 60, floored at 0)."""
    return max(0, int(getattr(settings, EXACT_OPTIMISE_MAX_WORK_SETTING, 60)))


def is_async_planner_enabled() -> bool:
    return bool(getattr(settings, ASYNC_PLANNER_SETTING, False))


def is_async_job_ui_enabled() -> bool:
    return bool(getattr(settings, ASYNC_JOB_UI_SETTING, False))


def is_async_job_ui_effective() -> bool:
    """True only when both PR7 (backend) and PR8 (UI) flags are on.

    PR8 card hides when PR7 is off — no dead controls on the workspace
    page.
    """
    return is_async_planner_enabled() and is_async_job_ui_enabled()


__all__ = [
    "ASYNC_JOB_UI_SETTING",
    "ASYNC_PLANNER_SETTING",
    "DEPARTMENT_SECTIONS_SETTING",
    "ENGLISH_ACCESS_REPAIR_MAX_EVALUATIONS_SETTING",
    "ENGLISH_ACCESS_REPAIR_SECONDS_SETTING",
    "ENGLISH_ACCESS_RULE_SETTING",
    "ENGLISH_BUNDLE_BALANCE_SETTING",
    "EXACT_OPTIMISE_MAX_MOVES_SETTING",
    "EXACT_OPTIMISE_MAX_WORK_SETTING",
    "EXACT_OPTIMISE_SECONDS_SETTING",
    "EXACT_OPTIMISE_SETTING",
    "GAP_REGULAR_STUDENTS_ONLY_SETTING",
    "INSTRUCTOR_AVAILABILITY_SETTING",
    "ONE_TEACHER_PER_SECTION_SETTING",
    "REQUIRED_SECTION_GUARANTEE_SETTING",
    "SAME_TIME_TEACHERS_SETTING",
    "SCHEDULER_NOT_WITH_SAME_TIME",
    "SECTION_DAY_SPREAD_SETTING",
    "SECTION_DAY_SPREAD_WEIGHT_SETTING",
    "SECTION_PROGRAMME_PREFERENCE_SETTING",
    "STAGE_TELEMETRY_SETTING",
    "TIERED_OBJECTIVE_SETTING",
    "TIERED_SOFT_GAP_BUDGET_SETTING",
    "TIERED_T2_TOLERANCE_SETTING",
    "get_english_access_repair_max_evaluations",
    "get_english_access_repair_seconds",
    "get_exact_optimise_max_moves",
    "get_exact_optimise_max_work",
    "get_exact_optimise_seconds",
    "get_section_day_spread_weight",
    "get_tiered_soft_gap_budget",
    "get_tiered_t2_tolerance",
    "is_async_job_ui_effective",
    "is_async_job_ui_enabled",
    "is_async_planner_enabled",
    "is_department_sections_active",
    "is_english_access_rule_enabled",
    "is_english_bundle_balance_enabled",
    "is_exact_optimise_enabled",
    "is_gap_regular_students_only_enabled",
    "is_instructor_availability_enabled",
    "is_one_teacher_active",
    "is_required_section_guarantee_enabled",
    "is_same_time_teachers_active",
    "is_section_day_spread_enabled",
    "is_section_programme_preference_enabled",
    "is_stage_telemetry_enabled",
    "is_tiered_objective_enabled",
]
