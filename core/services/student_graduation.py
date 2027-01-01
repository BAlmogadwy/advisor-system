"""Read-only graduation progress and term-by-term forecasting.

The forecast repeatedly runs the existing course recommender against an in-memory
academic state.  By default, the supplied calendar term starts with the courses the
recommender selects from completed work only.  A caller can explicitly choose the
registrar timetable instead (for example, "based on my current timetable" or a
drop-course what-if).  Courses in that selected planning baseline are assumed passed
first; each later recommendation is only added to the simulated passed set after
that simulated term. No ``StudentCourse`` or timetable record is ever changed.
Electives are planned beside the recommender's choice, in the hours it leaves free:
university and free electives (GSE, FE) in either main term, and programme electives
up to the number the plan has in that half of the year. Where that choice would make
the plan longer than it has to be, the nearest one that does not is planned
(``fewest_terms``).

This is a planning scenario, not an official graduation date. It assumes every
planning-baseline and simulated course is passed on the first attempt, uses an
18-credit cap for every simulated main term, and cannot guarantee future offerings
or seats.
"""

from __future__ import annotations

import logging
import math
import re
from typing import TYPE_CHECKING, NamedTuple

from core.services import real_sections
from core.services.credit_policy import MAIN_TERMS, RECOMMENDED_MAX_CREDITS
from core.services.elective_row_filling import (
    RowFilling,
    elective_rows_filled,
    is_free_elective_row,
    is_university_elective_row,
)
from core.services.eligibility import (
    evaluate_prerequisites,
    scenario_effective_credits,
    split_hour_prereqs,
)
from core.services.fewest_terms import MOST_TERMS, LookAhead, OpenCourse, Standing
from core.services.recommender import (
    calculate_real_student_term,
    recommend_next_courses_for_state,
)
from core.services.student_helpers import (
    get_program_prerequisites,
    get_student_passed_and_studying,
    is_elective_slot,
    normalize_code,
)
from core.services.student_plan import current_courses_will_be_done
from core.services.student_sections import (
    append_unmapped_studying_courses,
    get_student_term_baseline,
    student_gender,
)
from core.services.student_unlock import build_unlock_report
from core.services.timetable_snapshots import Snapshot

if TYPE_CHECKING:
    from core.models import StudentCourse

DEFAULT_MAX_CREDITS_PER_TERM = RECOMMENDED_MAX_CREDITS
RECOMMENDED_CURRENT_TERM = "recommended_current_term"
REGISTERED_TIMETABLE = "registered_timetable"
PLANNING_BASELINE_KINDS = frozenset({RECOMMENDED_CURRENT_TERM, REGISTERED_TIMETABLE})
MAX_SIMULATED_TERMS = 24
MAX_CURRENT_TERM_CHANGES = 10
MAX_REPLACEMENT_EVALUATIONS = 120
MAX_REPLACEMENT_RESULTS = 5

logger = logging.getLogger(__name__)
PROVEN_GRADUATION_IMPROVEMENT_EFFECTS = frozenset({"EARLIER", "FORECAST_COMPLETED"})
MUST_HAVE_CURRENT_TERM = "must_have_current_term"
OPTIMIZED_CURRENT_OFFERINGS_KIND = "optimized_current_offerings"


def _validate_academic_term(value: int) -> int:
    try:
        term = int(value)
    except (TypeError, ValueError):
        raise ValueError(f"academic term must be 1 or 2, got {value!r}") from None
    if term not in {1, 2}:
        raise ValueError(f"academic term must be 1 or 2, got {value!r}")
    return term


def _validate_planning_baseline_kind(value: str) -> str:
    kind = str(value or "").strip().lower()
    if kind not in PLANNING_BASELINE_KINDS:
        raise ValueError(
            f"planning_baseline_kind must be one of {sorted(PLANNING_BASELINE_KINDS)!r}, "
            f"got {value!r}"
        )
    return kind


def _next_main_term(year: int, term: int) -> tuple[int, int]:
    if int(term) == 1:
        return int(year), 2
    return int(year) + 1, 1


def _graduation_project_stage(course_name: object) -> int | None:
    """Return the I/II stage for a plan's graduation-project title.

    Programme requirements are authoritative here. Global course descriptions
    are not: display codes such as AI492 and DS492 refer to Project II in the
    older plan but Cooperative Training in the newer plan. The normalisation
    covers the title variants present in the curricula (including ``PROJECT I``,
    ``GRADUATION I``, repeated whitespace, and a leading catalogue number).
    """
    title = re.sub(r"\s+", " ", str(course_name or "").strip().upper())
    title = re.sub(r"^\d+\s+", "", title)
    match = re.search(r"(?:GRADUATION(?: PROJECT)?|PROJECT) (II|I)$", title)
    if not match:
        return None
    return 2 if match.group(1) == "II" else 1


def _graduation_project_successors(
    plan_rows: dict[str, dict],
    prerequisite_map: dict[str, list[str]],
) -> dict[str, str]:
    """Map Project I to Project II for the selected programme plan.

    A title alone is not enough (for example, Project Management is not a
    capstone). Require the same-plan direct prerequisite edge and consecutive
    curriculum terms as corroborating evidence before applying the sequencing
    rule.
    """
    project_ones = {
        code for code, row in plan_rows.items() if _graduation_project_stage(row.get("name")) == 1
    }
    successors: dict[str, str] = {}
    for project_two, row in plan_rows.items():
        if _graduation_project_stage(row.get("name")) != 2:
            continue
        course_prerequisites, _required_hours = split_hour_prereqs(
            prerequisite_map.get(project_two, [])
        )
        normalized_prerequisites = {normalize_code(value) for value in course_prerequisites}
        matching_ones = sorted(
            project_one
            for project_one in project_ones
            if project_one in normalized_prerequisites
            and int(row.get("term") or 0) == int(plan_rows[project_one].get("term") or 0) + 1
        )
        if len(matching_ones) == 1:
            successors[matching_ones[0]] = project_two
    return successors


def _projects_required_in_next_term(
    *,
    previous_term_codes: set[str],
    outstanding: set[str],
    project_successors: dict[str, str],
    simulated_passed: set[str],
    effective_credits: int,
    max_credits_per_term: int,
    prerequisite_map: dict[str, list[str]],
    plan_rows: dict[str, dict],
    academic_year: int,
    term: int,
) -> tuple[list[str], dict[str, dict]]:
    """Reserve the immediately following term for any due Project II.

    The exception is deliberately narrow: only the verified Project II is
    allowed to bypass normal parity/due-term ranking. Every prerequisite and
    hour gate must still be met, and the configured credit cap is never
    exceeded. If adjacency is impossible, return a truthful blocker instead
    of publishing a later, non-consecutive Project II.
    """
    required: list[str] = []
    blockers: dict[str, dict] = {}
    for project_one in sorted(previous_term_codes):
        project_two = project_successors.get(project_one)
        if not project_two or project_two not in outstanding:
            continue
        credits = int(plan_rows[project_two].get("credits") or 0)
        outcome = evaluate_prerequisites(
            prerequisite_map.get(project_two, []),
            simulated_passed,
            set(),
            earned_credits=effective_credits,
            registered_credits=0,
        )
        blocker = {
            "project_1": project_one,
            "project_2": project_two,
            "required_academic_year": int(academic_year),
            "required_term": int(term),
            "required_immediately_after": True,
        }
        if not outcome.met:
            blocker.update(
                {
                    "reason": "PREREQUISITES_OR_HOURS",
                    "missing_prerequisites": list(outcome.missing),
                }
            )
            blockers[project_two] = blocker
        elif credits > int(max_credits_per_term):
            blocker.update(
                {
                    "reason": "CREDIT_CAP",
                    "course_credits": credits,
                    "maximum_credits": int(max_credits_per_term),
                }
            )
            blockers[project_two] = blocker
        else:
            required.append(project_two)
    return required, blockers


def _is_either_term_row(row: dict) -> bool:
    """A GSE or FE row: the university runs these courses in both main terms.

    OWNER, 2026-12-27: "GSE and FE but not program electives". Those keep the odd or
    even term of the plan (``_leftover_electives``).
    """
    return is_university_elective_row(row.get("type")) or is_free_elective_row(row.get("type"))


def _electives_per_half(plan_rows: dict[str, dict]) -> tuple[int, int]:
    """How many programme electives the plan has in its even terms, and in its odd ones."""
    odd = [int(row.get("term") or 0) % 2 for row in plan_rows.values() if row.get("elective_slot")]
    return odd.count(0), odd.count(1)


def _leftover_electives(
    *,
    selected: list[str],
    outstanding: set[str],
    programme_term: int,
    room: int,
    simulated_passed: set[str],
    effective_credits: int,
    prerequisite_map: dict[str, list[str]],
    plan_rows: dict[str, dict],
) -> list[str]:
    """The due elective rows that fit in the hours a simulated term has left.

    LEFTOVER HOURS ONLY, in every term. The recommender plans the term first, with
    the courses that keep the odd or even term of the plan. A row that can wait one
    term must not push out a course that would then wait two. A row is never
    planned before its own term.

    PROGRAMME ELECTIVES ARE COUNTED, NOT NAMED. The plan says how many a half of the
    year has (IS: two in the even terms, one in the odd), and a term takes no more of
    them than that. Which row is left says little. The registrar posts every elective
    under the first open row, so an elective of the odd term fills IS1, a row of the
    even one, and leaves IS2 open. Planned by its number, IS2 waited for the next odd
    term, though the student had already taken the elective of that half (2026-12-31).

    GSE and FE rows come after them, in either main term.
    """

    def of_the_programme(code: str) -> bool:
        return bool(plan_rows[code].get("elective_slot"))

    def due(code: str) -> int:
        return int(plan_rows[code].get("term") or 0)

    in_this_half = _electives_per_half(plan_rows)[programme_term % 2]
    more = in_this_half - sum(1 for code in selected if of_the_programme(code))
    chosen: list[str] = []
    for code in sorted(
        (
            code
            for code in outstanding - set(selected)
            if of_the_programme(code) or _is_either_term_row(plan_rows[code])
        ),
        key=lambda code: (not of_the_programme(code), due(code), code),
    ):
        credits = int(plan_rows[code].get("credits") or 0)
        if due(code) > programme_term or credits > room:
            continue
        if of_the_programme(code) and more <= 0:
            continue
        if not evaluate_prerequisites(
            prerequisite_map.get(code, []),
            simulated_passed,
            set(),
            earned_credits=effective_credits,
            registered_credits=0,
        ).met:
            continue
        chosen.append(code)
        room -= credits
        more -= of_the_programme(code)
    return chosen


def _current_course_state(
    student_id: int,
    year: int,
    term: int,
    credit_by_code: dict[str, int],
    baseline_rows: list[dict] | None = None,
    studying_rows: list[StudentCourse] | None = None,
    query_cache: dict[object, object] | None = None,
) -> tuple[list[dict], int]:
    """Return a concrete course baseline from explicitly supplied registrar rows.

    The only implicit snapshot this low-level helper may read is ``REGISTERED``.
    Expected and working timetable rows must be passed deliberately by the one
    comparison that presents them as a hypothetical addition.
    """
    studying_key = ("studying_rows", int(student_id))
    cached_studying = query_cache.get(studying_key) if query_cache is not None else None
    if studying_rows is None and isinstance(cached_studying, list):
        studying_rows = cached_studying
    elif studying_rows is None:
        from core.models import StudentCourse

        studying_rows = list(
            StudentCourse.objects.filter(
                student_id=student_id,
                status__iexact="studying",
            )
            .select_related("course")
            .order_by("course__course_code")
        )
        if query_cache is not None:
            query_cache[studying_key] = studying_rows

    rows = append_unmapped_studying_courses(
        student_id,
        (
            get_student_term_baseline(
                student_id,
                str(year),
                str(term),
                snapshot=Snapshot.REGISTERED,
            )
            if baseline_rows is None
            else baseline_rows
        ),
        academic_year=year,
        term=term,
        studying_rows=studying_rows,
        credit_map=credit_by_code,
        running=_running(query_cache),
    )
    by_code: dict[str, dict] = {}
    for row in rows:
        code = normalize_code(row.get("course_key") or row.get("course_code") or "")
        if not code or code in by_code:
            continue
        # The row's own hours are the course's load. A 0 is a figure, not a gap to
        # fill from the plan: a studying elective slot arrives with 0 when the
        # registered course that fills it carries the hours.
        row_credits = row.get("credits")
        credits = int((credit_by_code.get(code, 0) if row_credits is None else row_credits) or 0)
        by_code[code] = {
            "code": code,
            "name": str(row.get("course_name") or ""),
            "credits": credits,
            "section": str(row.get("section") or ""),
        }
    courses = sorted(by_code.values(), key=lambda item: item["code"])
    return courses, sum(int(item["credits"]) for item in courses)


def _look_ahead(
    program: str,
    *,
    plan_rows: dict[str, dict],
    prerequisite_map: dict[str, list[str]],
    project_successors: dict[str, str],
    max_credits_per_term: int,
    query_cache: dict[object, object] | None,
) -> LookAhead:
    """The plan as the look ahead knows it, one for all the forecasts of a request."""
    key = ("graduation_look_ahead", program.strip().upper(), max_credits_per_term)
    cached = query_cache.get(key) if query_cache is not None else None
    if isinstance(cached, LookAhead):
        return cached
    project_ones = {two: one for one, two in project_successors.items()}
    courses = []
    for code, row in plan_rows.items():
        needs, hours = split_hour_prereqs(prerequisite_map.get(code, []))
        of_the_programme = bool(row.get("elective_slot"))
        courses.append(
            OpenCourse(
                code=code,
                credits=int(row.get("credits") or 0),
                term=int(row.get("term") or 0),
                needs=frozenset(needs),
                hours=hours,
                any_half=of_the_programme or _is_either_term_row(row),
                elective=of_the_programme,
                right_after=project_ones.get(code, ""),
            )
        )
    ahead = LookAhead(
        courses, max_credits=max_credits_per_term, electives=_electives_per_half(plan_rows)
    )
    if query_cache is not None:
        query_cache[key] = ahead
    return ahead


class _LaterTerms(NamedTuple):
    """The terms of a simulation, and where they leave the student."""

    term_plan: list[dict]
    passed: set[str]
    effective_credits: int
    project_sequence_blockers: dict[str, dict]


def _simulate_future_terms(
    *,
    student_id: int,
    year: int,
    term: int,
    program: str,
    plan_rows: dict[str, dict],
    actual_passed: set[str],
    current_courses: list[dict],
    earned_credits: int,
    current_credits: int,
    max_credits_per_term: int,
    prerequisite_map: dict[str, list[str]],
    recommender_courses: list[dict],
    filled_rows: set[str] | None = None,
    query_cache: dict[object, object] | None = None,
) -> dict:
    current_codes = {item["code"] for item in current_courses}
    # ``filled_rows`` are the elective rows this term's courses outside the plan
    # are counted for. They are complete when the term is, like the courses.
    passed_at_start = set(actual_passed) | current_codes | set(filled_rows or ())
    # The scenario counts every course it schedules at the PLAN's credit value, so
    # its starting total must be denominated the same way or credits vanish at the
    # seam.  `scenario_effective_credits` owns that rule and explains why it is
    # deliberately not the same rule `hour_gate` applies to the factual view.
    plan_credits_passed = sum(
        int(plan_rows[code].get("credits") or 0) for code in passed_at_start if code in plan_rows
    )
    registrar_seed = int(earned_credits) + int(current_credits)
    scenario_credit_seed = scenario_effective_credits(registrar_seed, plan_credits_passed)
    # Which of two sources of truth the scenario believed is not a detail: on a
    # zero-slack gate it decides whether the student graduates.  Silently switching
    # authority and leaving no trace is how the ORIGINAL defect stayed invisible
    # for so long, so say it once, here, whenever they disagree.
    seed_basis = "plan" if plan_credits_passed > registrar_seed else "registrar"
    if seed_basis == "plan":
        logger.info(
            "graduation scenario seed: student=%s program=%s basis=plan "
            "registrar=%d plan_credits_passed=%d (registrar aggregate omits %d "
            "credits of passed plan courses)",
            student_id,
            program,
            registrar_seed,
            plan_credits_passed,
            plan_credits_passed - registrar_seed,
        )
    project_successors = _graduation_project_successors(plan_rows, prerequisite_map)
    latest_programme_term = max(
        (int(row.get("term") or 0) for row in plan_rows.values()), default=0
    )
    # GSE and FE rows are planned apart, after the courses tied to a term.
    term_bound_courses = [
        course
        for course in recommender_courses
        if not _is_either_term_row(plan_rows.get(course["code"], {}))
    ]

    def later_terms(ahead: LookAhead | None = None, fewest: int = 0) -> _LaterTerms:
        """One term after the other, each with the courses the recommender puts first.

        With ``ahead`` the plan has ``fewest`` terms: a choice after which the rest would need
        more gives way to the nearest one after which it does not.
        """
        simulated_passed = set(passed_at_start)
        effective_credits = scenario_credit_seed
        cursor_year, cursor_term = int(year), int(term)
        term_plan: list[dict] = []
        no_progress_terms = 0
        previous_term_codes = set(current_codes)
        project_sequence_blockers: dict[str, dict] = {}
        for _ in range(MAX_SIMULATED_TERMS):
            outstanding = set(plan_rows) - simulated_passed
            if not outstanding:
                break

            plan_year, plan_term = _next_main_term(cursor_year, cursor_term)
            # The recommendation and the row it produces must refer to the same
            # calendar term. Passing the cursor here previously labelled a 1448/1
            # recommendation as 1448/2, which delayed term-sensitive courses and
            # made the first projected term appear artificially blocked.
            plan_student_term = calculate_real_student_term(student_id, plan_year, plan_term)
            required_projects, sequence_blockers = _projects_required_in_next_term(
                previous_term_codes=previous_term_codes,
                outstanding=outstanding,
                project_successors=project_successors,
                simulated_passed=simulated_passed,
                effective_credits=effective_credits,
                max_credits_per_term=max_credits_per_term,
                prerequisite_map=prerequisite_map,
                plan_rows=plan_rows,
                academic_year=plan_year,
                term=plan_term,
            )
            if sequence_blockers:
                project_sequence_blockers.update(sequence_blockers)
                break

            reserved_credits = sum(
                int(plan_rows[code].get("credits") or 0) for code in required_projects
            )
            # Project II continuity is the only exception to the normal parity and
            # due-term filter. Remove the reserved codes from the ordinary candidate
            # catalogue so they neither consume the remaining cap twice nor satisfy
            # downstream prerequisites in the same term.
            required_project_set = set(required_projects)
            ordinary_courses = (
                [
                    course
                    for course in term_bound_courses
                    if course["code"] not in required_project_set
                ]
                if required_projects
                else term_bound_courses
            )
            recommended = recommend_next_courses_for_state(
                student_id,
                plan_year,
                plan_term,
                passed=simulated_passed,
                studying=set(),
                effective_credits=effective_credits,
                max_credits=max(0, int(max_credits_per_term) - reserved_credits),
                program=program,
                prerequisite_map=prerequisite_map,
                all_courses=ordinary_courses,
            )
            selected = required_projects + [
                code
                for code in recommended
                if code in outstanding and code not in required_project_set
            ]
            selected += _leftover_electives(
                selected=selected,
                outstanding=outstanding,
                programme_term=plan_student_term + 1,
                room=int(max_credits_per_term)
                - sum(int(plan_rows[code].get("credits") or 0) for code in selected),
                simulated_passed=simulated_passed,
                effective_credits=effective_credits,
                prerequisite_map=prerequisite_map,
                plan_rows=plan_rows,
            )
            if ahead is not None:
                selected = ahead.nearest(
                    selected,
                    outstanding,
                    Standing(
                        plan_student_term + 1, effective_credits, frozenset(previous_term_codes)
                    ),
                    fewest - len(term_plan),
                )
            courses = []
            term_credits = 0
            for code in selected:
                row = plan_rows[code]
                credits = int(row.get("credits") or 0)
                courses.append(
                    {
                        "code": code,
                        "name": row.get("name") or "",
                        "credits": credits,
                        "requirement_type": row.get("type") or "",
                        "elective_slot": bool(row.get("elective_slot")),
                    }
                )
                term_credits += credits

            term_plan.append(
                {
                    "sequence": len(term_plan) + 1,
                    "academic_year": plan_year,
                    "term": plan_term,
                    "courses": courses,
                    "course_codes": selected,
                    "credits": term_credits,
                    "waiting_term": not selected,
                }
            )

            # A recommendation only becomes passed after its simulated term finishes.
            simulated_passed.update(selected)
            effective_credits += term_credits
            cursor_year, cursor_term = plan_year, plan_term
            previous_term_codes = set(selected)
            no_progress_terms = 0 if selected else no_progress_terms + 1
            # Once the student's simulated progression has reached the end of the
            # programme map, two empty terms cover both odd/even offering parities.
            # Without a new pass or new credits, repeating them cannot change any
            # prerequisite decision, so stop and surface the unresolved records.
            if no_progress_terms >= 2 and plan_student_term >= latest_programme_term:
                break

        return _LaterTerms(
            term_plan, simulated_passed, effective_credits, project_sequence_blockers
        )

    planned = later_terms()
    # The recommender does not look ahead. Its plan stays unless there is a shorter one, or one at
    # all where its own comes to no end.
    below = len(planned.term_plan) if set(plan_rows) <= planned.passed else MOST_TERMS + 1
    if below > 1:
        ahead = _look_ahead(
            program,
            plan_rows=plan_rows,
            prerequisite_map=prerequisite_map,
            project_successors=project_successors,
            max_credits_per_term=int(max_credits_per_term),
            query_cache=query_cache,
        )
        left = set(plan_rows) - passed_at_start
        # What they need from outside the plan is never taken, so without it there is no end.
        left |= {need for code in left for need in ahead.courses[code].needs} - passed_at_start
        first_term = calculate_real_student_term(student_id, *_next_main_term(year, term)) + 1
        start = Standing(first_term, scenario_credit_seed, frozenset(current_codes))
        fewest = ahead.fewest_terms(left, start, below=below)
        if fewest is not None:
            sooner = later_terms(ahead, fewest)
            if set(plan_rows) <= sooner.passed and len(sooner.term_plan) == fewest:
                planned = sooner
    term_plan, simulated_passed, effective_credits, project_sequence_blockers = planned

    unresolved = sorted(set(plan_rows) - simulated_passed)
    unresolved_rows = []
    for code in unresolved:
        course_prereqs, required_hours = split_hour_prereqs(prerequisite_map.get(code, []))
        missing_prereqs = sorted(
            prereq for prereq in course_prereqs if prereq not in simulated_passed
        )
        row = plan_rows[code]
        unresolved_rows.append(
            {
                "code": code,
                "name": row.get("name") or "",
                "credits": int(row.get("credits") or 0),
                "requirement_type": row.get("type") or "",
                "elective_slot": bool(row.get("elective_slot")),
                "missing_course_prerequisites": missing_prereqs,
                "missing_prerequisites_outside_plan": [
                    prereq for prereq in missing_prereqs if prereq not in plan_rows
                ],
                "credit_hour_gate": (
                    {
                        "required": required_hours,
                        "effective_in_scenario": effective_credits,
                        "remaining": max(0, required_hours - effective_credits),
                    }
                    if required_hours > effective_credits
                    else None
                ),
                "project_sequence_gate": project_sequence_blockers.get(code),
            }
        )
    return {
        "term_plan": term_plan,
        "scenario_credit_seed": scenario_credit_seed,
        "scenario_credit_seed_basis": seed_basis,
        "scenario_credit_seed_registrar": registrar_seed,
        "scenario_credit_seed_plan": plan_credits_passed,
        "estimated_additional_terms": len(term_plan) if not unresolved else None,
        "simulated_terms_examined": len(term_plan),
        "productive_terms_planned": sum(
            1 for planned_term in term_plan if planned_term["course_codes"]
        ),
        "simulation_completed": not unresolved,
        "unresolved_requirements": unresolved_rows,
        "project_sequence_pairs": [
            {"project_1": project_one, "project_2": project_two}
            for project_one, project_two in sorted(project_successors.items())
        ],
        "project_sequence_blockers": [
            project_sequence_blockers[code] for code in sorted(project_sequence_blockers)
        ],
    }


def _programme_plan_rows(program: str, query_cache: dict[object, object] | None) -> dict[str, dict]:
    """The programme's plan, one row per course code: name, credits, term and type.

    Empty when the programme has no requirements.
    """
    from core.models import Course, ProgrammeRequirement

    requirements_key = ("graduation_requirements", str(program).strip().upper())
    cached_requirements = query_cache.get(requirements_key) if query_cache is not None else None
    if isinstance(cached_requirements, list):
        requirements = cached_requirements
    else:
        requirements = list(
            ProgrammeRequirement.objects.filter(program=program)
            .order_by("programme_term", "course_code")
            .values("course_code", "course_name", "programme_term", "credit_hours", "type")
        )
        if query_cache is not None:
            query_cache[requirements_key] = requirements
    if not requirements:
        return {}

    codes = {normalize_code(row["course_code"]) for row in requirements}
    names_key = ("course_names", str(program).strip().upper())
    cached_names = query_cache.get(names_key) if query_cache is not None else None
    if isinstance(cached_names, dict) and codes <= set(cached_names):
        names = cached_names
    else:
        names = {
            normalize_code(code): (description or "")
            for code, description in Course.objects.filter(course_code__in=codes).values_list(
                "course_code", "description"
            )
        }
        # A display code is not a globally unique course identity.  The same
        # code can name different courses in different programmes (AI492 is
        # Graduation Project II in AI but Cooperative Training in AI2), so
        # the selected programme plan is authoritative for this scenario.
        # ``student_unlock`` keeps the same names under the same key.
        names |= {
            normalize_code(row["course_code"]): name
            for row in requirements
            if (name := str(row.get("course_name") or "").strip())
        }
        if query_cache is not None:
            query_cache[names_key] = names
    plan_rows: dict[str, dict] = {}
    for requirement in requirements:
        code = normalize_code(requirement["course_code"])
        plan_rows[code] = {
            "code": code,
            "name": names.get(code, ""),
            "credits": int(requirement.get("credit_hours") or 0),
            "term": int(requirement.get("programme_term") or 0),
            "type": str(requirement.get("type") or ""),
            "elective_slot": is_elective_slot(requirement.get("type")),
        }
    return plan_rows


def _passed_and_studying(
    student_id: int, query_cache: dict[object, object] | None
) -> tuple[set[str], set[str]]:
    """The student's passed and studying course codes, normalised."""
    passed_key = ("passed_and_studying", int(student_id))
    cached_status = query_cache.get(passed_key) if query_cache is not None else None
    if isinstance(cached_status, tuple):
        raw_passed, raw_studying = cached_status
    else:
        raw_passed, raw_studying = get_student_passed_and_studying(student_id)
        if query_cache is not None:
            query_cache[passed_key] = (raw_passed, raw_studying)
    passed = {normalize_code(code) for code in raw_passed if normalize_code(code)}
    studying = {normalize_code(code) for code in raw_studying if normalize_code(code)}
    return passed, studying


def forecast_term() -> real_sections.Term:
    """The term a forecast starts from: the one being planned, as the suggested courses are.

    A summer term is no term of the plan. While one is planned, it starts from the running term.
    """
    planned = real_sections.planned()
    return planned if int(planned.term) in MAIN_TERMS else real_sections.running()


def _running(query_cache: dict[object, object] | None) -> real_sections.Term:
    """The running term, asked once for all the forecasts that share the cache."""
    known = query_cache.get("running_term") if query_cache is not None else None
    if isinstance(known, real_sections.Term):
        return known
    now = real_sections.running()
    if query_cache is not None:
        query_cache["running_term"] = now
    return now


class RecordByThen(NamedTuple):
    """What a student's record is when a term starts."""

    passed: set[str]
    earned: int
    #: The courses being studied now that ``passed`` counts as done.
    studied: list[dict]


class TakenNow(NamedTuple):
    """The courses of the running term that have no result yet."""

    courses: list[dict]
    #: The elective rows of the plan they are counted for.
    filling: RowFilling
    #: The codes of those that have one, though they are still registered.
    ended: set[str]


def side_of(student_id: int, query_cache: dict[object, object] | None = None) -> str:
    """The student's side, whose electives are theirs: "M", "F", or "" where none is on file."""
    key = ("student_side", int(student_id))
    known = query_cache.get(key) if query_cache is not None else None
    if isinstance(known, str):
        return known
    side = student_gender(student_id)
    if query_cache is not None:
        query_cache[key] = side
    return side


def taken_now(
    student_id: int,
    *,
    program: str,
    plan_rows: dict[str, dict],
    passed: set[str],
    query_cache: dict[object, object] | None = None,
) -> TakenNow:
    """What the student is registered in this term and still studies.

    The registration stays on file when a result comes in while the next term is planned: the
    record says then that the course is no longer studied, and it brings nothing more.
    """
    from core.models import StudentCourse

    now = _running(query_cache)
    registered, _credits = _current_course_state(
        student_id,
        int(now.year),
        int(now.term),
        {code: row["credits"] for code, row in plan_rows.items()},
        query_cache=query_cache,
    )
    over = {
        normalize_code(code)
        for code in StudentCourse.objects.filter(student_id=student_id)
        .exclude(status__iexact="studying")
        .values_list("course__course_code", flat=True)
    }
    # A section may call its course CODE::NAME. The record knows it by the code alone.
    courses = [one for one in registered if one["code"].partition("::")[0] not in over]
    codes = {one["code"].partition("::")[0] for one in registered}
    return TakenNow(
        courses,
        elective_rows_filled(
            program,
            now.year,
            now.term,
            side=side_of(student_id, query_cache),
            current=_hours_by_code(courses),
            plan_rows=plan_rows,
            passed=passed,
            query_cache=query_cache,
        ),
        codes & over,
    )


def record_by_then(
    student_id: int,
    year: int | str,
    term: int | str,
    *,
    program: str,
    plan_rows: dict[str, dict],
    passed: set[str],
    earned: int,
    query_cache: dict[object, object] | None = None,
) -> RecordByThen:
    """The passed courses and the earned hours the term starts with.

    What is on the record; and for a later term than the running one also what is being studied
    now, which will be done by then (``current_courses_will_be_done``). It is counted as the
    forecast counts the courses of its own first term: a plan row at the plan's hours, and for a
    course outside the plan the elective row it fills.
    """
    now = _running(query_cache)
    if not current_courses_will_be_done(str(year), str(term), now):
        return RecordByThen(passed, earned, [])
    key = ("record_by_then", int(student_id), *now)
    known = query_cache.get(key) if query_cache is not None else None
    if not isinstance(known, tuple):
        current, filling, _ended = taken_now(
            student_id,
            program=program,
            plan_rows=plan_rows,
            passed=passed,
            query_cache=query_cache,
        )
        rows = {course["code"] for course in current} - filling.unbacked
        rows |= {row.row_code for row in filling.filled}
        # An elective row in progress stands in the list beside the course that carries it.
        beside = filling.unbacked | {row for _course, row in filling.carried} | passed
        known = (rows, [course for course in current if course["code"] not in beside])
        if query_cache is not None:
            query_cache[key] = known
    rows, studied = known
    new = (rows & plan_rows.keys()) - passed
    return RecordByThen(
        passed | new,
        earned + sum(int(plan_rows[code]["credits"] or 0) for code in new),
        [dict(course) for course in studied],
    )


def _start_of_a_scenario(
    student_id: int,
    year: int | str,
    term: int | str,
    *,
    program: str,
    query_cache: dict[object, object] | None = None,
) -> tuple[set[str], RecordByThen]:
    """What is passed today, and the record a change of that term's courses is judged by.

    It is the record the forecast of the term starts from: a course being studied now opens
    others by then, its hours count, and it cannot be added.
    """
    from core.models import Student

    passed, _studying = _passed_and_studying(student_id, query_cache)
    key = ("earned_credits", int(student_id))
    earned = query_cache.get(key) if query_cache is not None else None
    if not isinstance(earned, int):
        earned = int(
            Student.objects.filter(student_id=student_id)
            .values_list("total_earned_credits", flat=True)
            .first()
            or 0
        )
        if query_cache is not None:
            query_cache[key] = earned
    return passed, record_by_then(
        student_id,
        year,
        term,
        program=program,
        plan_rows=_programme_plan_rows(program, query_cache),
        passed=passed,
        earned=earned,
        query_cache=query_cache,
    )


def _not_to_be_taken(code: str, passed: set[str], start: RecordByThen) -> str | None:
    """Why a course cannot be added to a term that starts with this record, if it cannot."""
    if code in passed:
        return "ALREADY_PASSED"
    studied = {str(course.get("code") or "").partition("::")[0] for course in start.studied}
    return "ALREADY_STUDYING" if code in start.passed | studied else None


def _hours_by_code(courses: list[dict]) -> dict[str, int]:
    """Each course of a term at its own hours, the first row of a code winning."""
    hours: dict[str, int] = {}
    for course in courses:
        code = normalize_code(course.get("code") or "")
        if code:
            hours.setdefault(code, int(course.get("credits") or 0))
    return hours


def registered_elective_rows_filled(
    student_id: int,
    year: int | str,
    term: int | str,
    *,
    baseline_rows: list[dict] | None = None,
    query_cache: dict[object, object] | None = None,
) -> RowFilling:
    """The open elective rows this term's registered courses outside the plan count for.

    The planner's question, answered with the forecast's own policy
    (``elective_row_filling``) and the very arguments ``build_graduation_report``
    hands it for a registered timetable: the programme's plan rows, the term's
    courses at their own hours (``_current_course_state``) and the courses passed
    when the term starts (``record_by_then``), built by the same helpers. So the
    planner can never name another row for a course than the forecast counts it
    for, nor one that a course of the running term is taken for.

    ``baseline_rows`` are the term's timetable rows as the caller shows them (the
    REGISTERED snapshot is read when none are given). An assumption, never a
    record: nothing is written.
    """
    from core.models import Student

    program = (
        Student.objects.filter(student_id=student_id).values_list("program", flat=True).first()
    )
    if not program:
        return RowFilling()
    plan_rows = _programme_plan_rows(program, query_cache)
    if not plan_rows:
        return RowFilling()
    credit_by_code = {code: row["credits"] for code, row in plan_rows.items()}
    current_courses, _credits = _current_course_state(
        student_id,
        int(year),
        int(term),
        credit_by_code,
        baseline_rows=baseline_rows,
        query_cache=query_cache,
    )
    passed, _studying = _passed_and_studying(student_id, query_cache)
    by_then = record_by_then(
        student_id,
        year,
        term,
        program=str(program),
        plan_rows=plan_rows,
        passed=passed,
        earned=0,
        query_cache=query_cache,
    )
    return elective_rows_filled(
        str(program),
        year,
        term,
        side=side_of(student_id, query_cache),
        current=_hours_by_code(current_courses),
        plan_rows=plan_rows,
        passed=by_then.passed,
        query_cache=query_cache,
    )


def build_graduation_report(
    student_id: int,
    year: int,
    term: int,
    *,
    planning_baseline_kind: str = RECOMMENDED_CURRENT_TERM,
    max_credits_per_term: int = DEFAULT_MAX_CREDITS_PER_TERM,
    _current_courses_override: list[dict] | None = None,
    _excluded_studying_codes: set[str] | None = None,
    _prerequisite_map: dict[str, list[str]] | None = None,
    _query_cache: dict[object, object] | None = None,
    _terms_only: bool = False,
) -> dict:
    """Build progress plus a non-persistent scenario after a planning baseline.

    ``_terms_only`` answers how many terms are left, for which courses of this term,
    and what stays open. It leaves out the progress lists: about half the work, for a
    caller that makes many forecasts (``graduation_gain``, and the trials of
    ``advisor_graduation_optimization``).
    """
    term = _validate_academic_term(term)

    from core.models import Student

    baseline_kind = _validate_planning_baseline_kind(planning_baseline_kind)
    cap = max(1, int(max_credits_per_term))

    student_key = ("graduation_student", int(student_id))
    student_row = _query_cache.get(student_key) if _query_cache is not None else None
    if not isinstance(student_row, tuple):
        student_row = (
            Student.objects.filter(student_id=student_id)
            .values_list(
                "program",
                "total_earned_credits",
                "current_registered_credits",
                "gpa",
            )
            .first()
        )
        if _query_cache is not None and student_row is not None:
            _query_cache[student_key] = student_row
    if not student_row or not student_row[0]:
        return {}
    program, earned_registrar, registered_registrar, gpa = student_row

    plan_rows = _programme_plan_rows(program, _query_cache)
    if not plan_rows:
        return {}

    prerequisite_key = ("program_prerequisites", str(program).strip().upper())
    cached_prerequisites = _query_cache.get(prerequisite_key) if _query_cache is not None else None
    if _prerequisite_map is not None:
        prerequisites_by_course = _prerequisite_map
    elif isinstance(cached_prerequisites, dict):
        prerequisites_by_course = cached_prerequisites
    else:
        prerequisites_by_course = get_program_prerequisites(str(program))
    if _query_cache is not None:
        _query_cache[prerequisite_key] = prerequisites_by_course
    recommender_courses = [
        {
            "code": code,
            "term": row["term"],
            "credits": row["credits"],
        }
        for code, row in plan_rows.items()
    ]

    credit_by_code = {code: row["credits"] for code, row in plan_rows.items()}
    actual_passed, actual_studying = _passed_and_studying(student_id, _query_cache)
    # The scenario starts where the term does. The lists of what is passed and in progress stay
    # those of today.
    now = _running(_query_cache)
    later = current_courses_will_be_done(str(year), str(term), now)
    passed_by_then, earned_by_then, studied_now = record_by_then(
        student_id,
        year,
        term,
        program=str(program),
        plan_rows=plan_rows,
        passed=actual_passed,
        earned=int(earned_registrar or 0),
        query_cache=_query_cache,
    )

    # The baseline cache is explicitly provenance-aware.  In particular, a
    # recommended report built earlier in a request must never become the factual
    # baseline of a later registered-timetable what-if (or vice versa).
    baseline_key = (
        "graduation_baseline",
        baseline_kind,
        int(student_id),
        int(year),
        int(term),
        cap,
    )
    cached_baseline = _query_cache.get(baseline_key) if _query_cache is not None else None
    if _current_courses_override is not None:
        baseline_courses = [dict(course) for course in _current_courses_override]
        baseline_credits = sum(int(course.get("credits") or 0) for course in baseline_courses)
    elif isinstance(cached_baseline, list):
        baseline_courses = [dict(course) for course in cached_baseline]
        baseline_credits = sum(int(course.get("credits") or 0) for course in baseline_courses)
    elif baseline_kind == RECOMMENDED_CURRENT_TERM:
        recommended_codes = recommend_next_courses_for_state(
            student_id,
            int(year),
            int(term),
            passed=passed_by_then,
            studying=set(),
            effective_credits=earned_by_then,
            max_credits=cap,
            program=str(program),
            prerequisite_map=prerequisites_by_course,
            all_courses=recommender_courses,
        )
        baseline_courses = [
            {
                "code": code,
                "name": str(plan_rows[code].get("name") or ""),
                "credits": int(plan_rows[code].get("credits") or 0),
                "section": "",
            }
            for code in recommended_codes
            if code in plan_rows
        ]
        baseline_credits = sum(int(course.get("credits") or 0) for course in baseline_courses)
    else:
        registered_rows = get_student_term_baseline(
            student_id,
            str(year),
            str(term),
            snapshot=Snapshot.REGISTERED,
        )
        baseline_courses, baseline_credits = _current_course_state(
            student_id,
            year,
            term,
            credit_by_code,
            baseline_rows=registered_rows,
            query_cache=_query_cache,
        )
    if _query_cache is not None and _current_courses_override is None:
        _query_cache[baseline_key] = [dict(course) for course in baseline_courses]
    current_courses = (
        [dict(course) for course in _current_courses_override]
        if _current_courses_override is not None
        else baseline_courses
    )
    current_codes = {course["code"] for course in current_courses}
    # Prefer the concrete course baseline whenever it exists.  Only the explicit
    # registered mode may fall back to the registrar aggregate; the recommended
    # mode is intentionally independent of current registration.
    if _current_courses_override is not None:
        registered_now = sum(int(course.get("credits") or 0) for course in current_courses)
    elif baseline_kind == RECOMMENDED_CURRENT_TERM:
        registered_now = baseline_credits
    elif current_courses or later:
        registered_now = baseline_credits
    else:
        # The registrar's aggregate is that of the running term.
        registered_now = int(registered_registrar or 0)

    # THE HOUR LEDGER IS KEPT IN PLAN ROWS. ``registered_now`` above is the term's
    # load, in the hours of the courses the student actually holds. What follows
    # is a different quantity: the hours this term adds toward the cumulative-hour
    # gates and the scenario's future terms. Those terms are scheduled at the
    # plan's credit hours, so the baseline must enter the ledger the same way, as
    # the plan rows being completed.
    #
    # A registered course outside the plan therefore adds nothing here by itself.
    # It is taken against an elective row, and the registrar posts it under that
    # row's code once the grade lands. So the ROW is what this term completes:
    # ``elective_rows_filled`` names it, and it enters the ledger at the plan's
    # hours, is in progress for every list below, and is not scheduled again. A
    # course that no open elective row can take stays load only, and the row it
    # will be posted under brings the hours when the scenario schedules it. Never
    # both: the course's hours beside its row's would be held twice, and on the
    # six zero-slack co-op gates that opens the gate a term early.
    #
    # A retake still consumes timetable load, but its credits are already part
    # of the registrar's earned total. Count only newly earnable baseline
    # credits when evaluating cumulative-hour gates and future progression.
    # When only an aggregate registrar value exists, there are no course codes
    # with which to identify repeats, so retain that aggregate as the fallback.
    current_hours = _hours_by_code(current_courses)
    filling = elective_rows_filled(
        str(program),
        year,
        term,
        side=side_of(student_id, _query_cache),
        current=current_hours,
        plan_rows=plan_rows,
        passed=passed_by_then,
        query_cache=_query_cache,
    )
    if filling.unbacked:
        # A resolved slot is listed beside the course that carries it. A what-if
        # that drops the course leaves the slot behind; it is then not in
        # progress, and the scenario has it to schedule again.
        current_courses = [
            course
            for course in current_courses
            if normalize_code(course.get("code") or "") not in filling.unbacked
        ]
        current_codes = {course["code"] for course in current_courses}
        current_hours = {
            code: hours for code, hours in current_hours.items() if code not in filling.unbacked
        }
    filled_rows = filling.filled
    filled_codes = {row.row_code for row in filled_rows}
    progress_codes = set(current_hours) | filled_codes
    baseline_progress_credits = (
        sum(
            int(plan_rows[code].get("credits") or 0)
            for code in progress_codes
            if code in plan_rows and code not in passed_by_then
        )
        if current_courses
        else registered_now
    )

    simulation = _simulate_future_terms(
        student_id=student_id,
        year=year,
        term=term,
        program=str(program),
        plan_rows=plan_rows,
        actual_passed=passed_by_then,
        current_courses=current_courses,
        filled_rows=filled_codes,
        earned_credits=earned_by_then,
        current_credits=baseline_progress_credits,
        max_credits_per_term=cap,
        prerequisite_map=prerequisites_by_course,
        recommender_courses=recommender_courses,
        query_cache=_query_cache,
    )

    additional_terms = simulation["estimated_additional_terms"]
    including_baseline = (
        additional_terms + (1 if current_courses else 0) if additional_terms is not None else None
    )
    if _terms_only:
        return {
            "program": str(program),
            "registered_credits_now": registered_now,
            "planning_baseline_courses_assumed_passed": current_courses,
            "estimated_additional_terms": additional_terms,
            "estimated_terms_including_planning_baseline": including_baseline,
            "simulation_completed": simulation["simulation_completed"],
            "unresolved_requirements": simulation["unresolved_requirements"],
        }

    excluded_studying_codes = {
        normalize_code(code) for code in (_excluded_studying_codes or set()) if normalize_code(code)
    }
    if baseline_kind == RECOMMENDED_CURRENT_TERM and not later:
        # Persisted studying rows must not alter the default recommendation.  A
        # course independently selected by the recommender remains part of the
        # in-memory baseline, so exclude only the other persisted studying rows.
        excluded_studying_codes |= actual_studying - current_codes
    # A row one of this term's courses fills is in progress, whoever asked for
    # the persisted studying rows to be left out. A slot nothing carries is not,
    # whatever its stored mark says.
    excluded_studying_codes = (excluded_studying_codes | filling.unbacked) - filled_codes
    report = build_unlock_report(
        student_id,
        year,
        term,
        additional_studying_codes=current_codes | filled_codes,
        excluded_studying_codes=excluded_studying_codes,
        registered_credits_override=(
            baseline_progress_credits + earned_by_then - int(earned_registrar or 0)
        ),
        _prerequisite_map=prerequisites_by_course,
        _query_cache=_query_cache,
    )
    if not report:
        return {}

    done = report["done"]
    in_progress = report["in_progress"]
    if filled_rows:
        # In progress on this forecast's word, not the registrar's: say so on the
        # row itself, for every reader of the list.
        fill_of = {row.row_code: row for row in filled_rows}
        in_progress = [
            {
                **row,
                "filled_by": fill_of[row["code"]].course_code,
                "fill_basis": fill_of[row["code"]].basis,
            }
            if row["code"] in fill_of
            else row
            for row in in_progress
        ]
    open_courses = report["open_courses"]
    locked = report["locked_courses"]
    electives = report["elective_slots"]
    remaining = open_courses + locked + electives + in_progress
    remaining_credits = sum(int(course.get("credits") or 0) for course in remaining)
    plan_total = len(done) + len(remaining)
    passed_credits = sum(int(course.get("credits") or 0) for course in done)

    remaining_after_baseline = [
        course for course in remaining if course["code"] not in progress_codes | passed_by_then
    ]
    chain_floor = max([course["steps"] for course in locked if course["steps"]] or [0])
    if not chain_floor and remaining_after_baseline:
        # The floor answers "how many terms BEYOND the baseline can this not go
        # below".  Flooring on `remaining` counted the baseline term's own
        # in-progress courses, so a student whose registered term completes the
        # plan carried a "verified minimum" of one additional term beside an
        # estimate of zero - a lower bound above the estimate, and one term too
        # long in exactly the audited P0's wording.  capacity_floor already
        # excluded the baseline; the two floors now agree about what counts.
        chain_floor = 1

    credits_after_baseline = sum(
        int(course.get("credits") or 0) for course in remaining_after_baseline
    )
    capacity_floor = (
        math.ceil(credits_after_baseline / max(1, int(max_credits_per_term)))
        if credits_after_baseline
        else 0
    )
    lower_bound = max(chain_floor, capacity_floor)
    lower_bound_including_baseline = lower_bound + (1 if current_courses else 0)

    hour_gates = []
    for course in locked:
        for reason in course["reasons"]:
            if reason["kind"] == "MISSING_HOURS":
                hour_gates.append(
                    {
                        "code": course["code"],
                        "name": course["name"],
                        "required": reason["required"],
                        "effective": reason["effective"],
                        "remaining": reason["remaining"],
                    }
                )

    return {
        "program": report["program"],
        "plan_courses_total": plan_total,
        "plan_courses_passed": len(done),
        "percent_courses": round(100 * len(done) / plan_total) if plan_total else 0,
        "remaining_courses": len(remaining),
        "remaining_credits": remaining_credits,
        "passed_credits_in_plan": passed_credits,
        "earned_credits_registrar": int(earned_registrar or 0),
        # Which credit total the SCENARIO believed, and why. Both inputs were
        # already published; nothing said which one the forecast consumed, and on
        # a zero-slack gate that is the whole answer.
        "scenario_credit_seed": simulation["scenario_credit_seed"],
        "scenario_credit_seed_basis": simulation["scenario_credit_seed_basis"],
        "scenario_credit_seed_registrar": simulation["scenario_credit_seed_registrar"],
        "scenario_credit_seed_plan": simulation["scenario_credit_seed_plan"],
        "planning_baseline_academic_year": int(year),
        "planning_baseline_term": int(term),
        "planning_baseline_kind": baseline_kind,
        "planning_baseline_credits": registered_now,
        "registered_credits_at_planning_baseline": registered_now,
        "planning_baseline_courses_assumed_passed": current_courses,
        # The elective rows this term's courses outside the plan are counted for,
        # and on what basis (``elective_row_filling``). The courses stay in the
        # list above under their own codes; the rows are in ``in_progress``.
        "baseline_elective_rows_filled": [row.as_dict() for row in filled_rows],
        "planning_baseline": {
            "academic_year": int(year),
            "term": int(term),
            "kind": baseline_kind,
            "credits": registered_now,
            "courses_assumed_passed": current_courses,
        },
        # Compatibility aliases retained for existing clients. In this feature,
        # "current" means the selected simulation baseline: either the configured
        # term's recommendations or an explicitly requested registered timetable.
        "registered_credits_now": registered_now,
        "gpa": gpa,
        "chain_floor_terms": chain_floor,
        "capacity_floor_terms_after_planning_baseline": capacity_floor,
        "capacity_floor_terms_after_current": capacity_floor,
        "lower_bound_additional_terms": lower_bound,
        "lower_bound_terms_including_planning_baseline": lower_bound_including_baseline,
        "lower_bound_terms_including_current": lower_bound_including_baseline,
        # Backward-compatible aliases now use the 18-credit scenario, not a
        # guessed number of courses per term.
        "pace_terms": capacity_floor,
        "terms_estimate": including_baseline,
        "courses_per_term": None,
        "max_credits_per_term": cap,
        "estimated_additional_terms": additional_terms,
        "estimated_terms_including_planning_baseline": including_baseline,
        "estimated_terms_including_current": including_baseline,
        "simulation_completed": simulation["simulation_completed"],
        "simulated_terms_examined": simulation["simulated_terms_examined"],
        "productive_terms_planned": simulation["productive_terms_planned"],
        "term_plan": simulation["term_plan"],
        "unresolved_requirements": simulation["unresolved_requirements"],
        "project_sequence_pairs": simulation["project_sequence_pairs"],
        "project_sequence_blockers": simulation["project_sequence_blockers"],
        # Local presentation input for the student-facing scenario map. The
        # remote LLM privacy projector deliberately does not transmit this
        # graph; the model already has the compact term plan it needs.
        "scenario_graph": report.get("graph") or {},
        "current_courses_assumed_passed": current_courses,
        # Being studied now, and taken as passed before the starting term begins. In the shape of
        # a term with its courses, for whoever names the electives by the mapping of that term.
        "studied_before_planning_baseline": {
            "academic_year": now.year,
            "term": now.term,
            "courses": [{**course, "status": "studying"} for course in studied_now],
        },
        "simulation_assumptions": [
            *(
                [
                    "The courses being studied in the running term are passed before the "
                    "planning baseline begins."
                ]
                if later
                else []
            ),
            "All planning-baseline and simulated courses are passed on the first attempt.",
            f"Every simulated main term uses a maximum of {cap} credits.",
            "Elective placeholders remain plan requirements; no concrete elective is invented.",
            "University and free electives can be taken in either main term; required courses in "
            "the odd or even term of the plan, and in each of the two no more programme electives "
            "than the plan has there.",
            "A simulated term has the courses the recommender puts first, or, where the plan would "
            "then be longer than it has to be, the nearest choice that keeps it short.",
            *(
                [
                    "A planning-baseline course outside the plan is counted for an open "
                    "elective row of the plan ("
                    + ", ".join(f"{row.course_code} for {row.row_code}" for row in filled_rows)
                    + "): the row the department's mapping names, or else the earliest open "
                    "row of the same credit hours, one of its own kind first. The registrar "
                    "decides the row when the grade is posted."
                ]
                if filled_rows
                else []
            ),
            "Graduation Project II is placed in the main term immediately after Graduation Project I.",
            "Future course offerings, section times, seats, and registration permission are not guaranteed.",
            "The scenario is read-only and does not update the student record or university portal.",
        ],
        "plan_completion_in_planning_baseline_possible": bool(current_courses)
        and simulation["simulation_completed"]
        and additional_terms == 0,
        # Compatibility alias. It means completion of recorded PLAN
        # requirements in the planning baseline, never official graduation.
        "final_term_possible": bool(current_courses)
        and simulation["simulation_completed"]
        and additional_terms == 0,
        "hour_gates": hour_gates,
        "counts": report["counts"],
        "in_progress": in_progress,
    }


def build_expected_plan_graduation_comparison(
    student_id: int,
    year: int,
    term: int,
    *,
    baseline_report: dict | None = None,
    max_credits_per_term: int = DEFAULT_MAX_CREDITS_PER_TERM,
) -> dict:
    """Compare the registrar baseline with the same term's expected plan.

    Registrar rows remain the factual baseline. Expected-only courses are added
    only to a read-only scenario, so the screen can show their effect without
    presenting the expected plan as a completed registration.
    """
    from core.models import ProgrammeRequirement, Student

    registered_rows = get_student_term_baseline(
        student_id,
        str(year),
        str(term),
        snapshot=Snapshot.REGISTERED,
    )
    expected_rows = get_student_term_baseline(
        student_id,
        str(year),
        str(term),
        snapshot=Snapshot.EXPECTED,
    )
    if not registered_rows or not expected_rows:
        return {}

    baseline = baseline_report
    if not baseline or baseline.get("planning_baseline_kind") != REGISTERED_TIMETABLE:
        # The default forecast is recommendation-based.  It is not a
        # factual registration baseline and therefore cannot be reused for this
        # registrar-vs-expected comparison.
        baseline = build_graduation_report(
            student_id,
            year,
            term,
            planning_baseline_kind=REGISTERED_TIMETABLE,
            max_credits_per_term=max_credits_per_term,
        )
    if not baseline:
        return {}

    program = str(
        baseline.get("program")
        or Student.objects.filter(student_id=student_id).values_list("program", flat=True).first()
        or ""
    ).strip()
    credit_by_code = {
        normalize_code(code): int(credits or 0)
        for code, credits in ProgrammeRequirement.objects.filter(
            program__iexact=program,
        ).values_list("course_code", "credit_hours")
    }
    expected_courses, _expected_snapshot_credits = _current_course_state(
        student_id,
        year,
        term,
        credit_by_code,
        baseline_rows=expected_rows,
        # A StudentCourse studying row is registrar evidence. Do not silently
        # mix it into the expected snapshot; the factual baseline is merged below.
        studying_rows=[],
    )
    registered_courses = [
        dict(course) for course in baseline.get("planning_baseline_courses_assumed_passed") or []
    ]
    registered_codes = {normalize_code(course.get("code") or "") for course in registered_courses}
    additions = [
        dict(course)
        for course in expected_courses
        if normalize_code(course.get("code") or "") not in registered_codes
    ]
    if not additions:
        return {}

    combined_courses = registered_courses + additions
    combined_credits = sum(int(course.get("credits") or 0) for course in combined_courses)
    cap = max(1, int(max_credits_per_term))
    scenario = None
    comparison = None
    if combined_credits <= cap:
        scenario = build_graduation_report(
            student_id,
            year,
            term,
            planning_baseline_kind=REGISTERED_TIMETABLE,
            max_credits_per_term=cap,
            _current_courses_override=combined_courses,
        )
        if scenario:
            comparison = _compare_reports(baseline, scenario, [])

    return {
        "registered_course_count": len(registered_courses),
        "registered_credits": int(baseline.get("registered_credits_at_planning_baseline") or 0),
        "additional_courses": additions,
        "additional_course_count": len(additions),
        "additional_credits": sum(int(course.get("credits") or 0) for course in additions),
        "expected_total_course_count": len(combined_courses),
        "expected_total_credits": combined_credits,
        "credit_cap": cap,
        "scenario_available": bool(scenario),
        "scenario_report": scenario,
        "comparison": comparison,
        "note": (
            "Expected-plan scenario only. These courses are not treated as registered, and the "
            "scenario does not prove offerings, sections, seats, timetable fit, or permission."
        ),
    }


def _normalise_code_list(codes: list[str] | tuple[str, ...] | None) -> list[str]:
    out: list[str] = []
    for value in codes or []:
        code = normalize_code(value)
        if code and code not in out:
            out.append(code)
    return out


def _scenario_summary(report: dict) -> dict:
    return {
        "planning_baseline_kind": report.get("planning_baseline_kind"),
        "planning_baseline_credits": int(report.get("planning_baseline_credits") or 0),
        "simulation_completed": bool(report.get("simulation_completed")),
        "estimated_additional_terms": report.get("estimated_additional_terms"),
        "estimated_terms_including_planning_baseline": report.get(
            "estimated_terms_including_planning_baseline"
        ),
        "estimated_terms_including_current": report.get("estimated_terms_including_current"),
        "lower_bound_additional_terms": report.get("lower_bound_additional_terms"),
        "lower_bound_terms_including_planning_baseline": report.get(
            "lower_bound_terms_including_planning_baseline"
        ),
        "lower_bound_terms_including_current": report.get("lower_bound_terms_including_current"),
        "registered_credits_at_planning_baseline": int(
            report.get("registered_credits_at_planning_baseline") or 0
        ),
        "registered_credits_now": int(report.get("registered_credits_now") or 0),
        "planning_baseline_courses_assumed_passed": report.get(
            "planning_baseline_courses_assumed_passed"
        )
        or [],
        "current_courses_assumed_passed": report.get("current_courses_assumed_passed") or [],
        "unresolved_requirements": report.get("unresolved_requirements") or [],
    }


def _blocker_progress(baseline_row: dict, scenario_row: dict) -> dict | None:
    baseline_missing = set(baseline_row.get("missing_course_prerequisites") or [])
    scenario_missing = set(scenario_row.get("missing_course_prerequisites") or [])
    prerequisites_resolved = sorted(baseline_missing - scenario_missing)

    baseline_gate = baseline_row.get("credit_hour_gate")
    scenario_gate = scenario_row.get("credit_hour_gate")
    baseline_remaining = (
        int(baseline_gate.get("remaining") or 0) if isinstance(baseline_gate, dict) else 0
    )
    scenario_remaining = (
        int(scenario_gate.get("remaining") or 0) if isinstance(scenario_gate, dict) else 0
    )
    credit_gap_reduced_by = max(0, baseline_remaining - scenario_remaining)
    if not prerequisites_resolved and not credit_gap_reduced_by:
        return None
    return {
        "code": str(scenario_row.get("code") or baseline_row.get("code") or ""),
        "prerequisites_resolved": prerequisites_resolved,
        "credit_gap_reduced_by": credit_gap_reduced_by,
        "credit_gap_remaining": scenario_remaining,
    }


def _course_term_positions(report: dict) -> dict[str, dict]:
    """Map each scheduled course to its neutral baseline/future location."""
    positions: dict[str, dict] = {}
    baseline_position = {
        "academic_year": int(report.get("planning_baseline_academic_year") or 0),
        "term": int(report.get("planning_baseline_term") or 0),
        "sequence": 0,
        "baseline": True,
    }
    for course in report.get("planning_baseline_courses_assumed_passed") or []:
        code = normalize_code(course.get("code") or "") if isinstance(course, dict) else ""
        if code:
            positions[code] = dict(baseline_position)

    for planned_term in report.get("term_plan") or []:
        position = {
            "academic_year": int(planned_term.get("academic_year") or 0),
            "term": int(planned_term.get("term") or 0),
            "sequence": int(planned_term.get("sequence") or 0),
            "baseline": False,
        }
        for raw_code in planned_term.get("course_codes") or []:
            code = normalize_code(raw_code)
            if code:
                positions[code] = dict(position)
    return positions


def _compare_reports(baseline: dict, scenario: dict, removed_codes: list[str]) -> dict:
    baseline_unresolved = {
        row["code"]: row
        for row in baseline.get("unresolved_requirements") or []
        if isinstance(row, dict) and row.get("code")
    }
    scenario_unresolved = {
        row["code"]: row
        for row in scenario.get("unresolved_requirements") or []
        if isinstance(row, dict) and row.get("code")
    }
    baseline_positions = _course_term_positions(baseline)
    scenario_positions = _course_term_positions(scenario)
    term_plan_changes = [
        {
            "code": code,
            "before": baseline_positions.get(code),
            "after": scenario_positions.get(code),
            "became_unresolved": (code not in baseline_unresolved and code in scenario_unresolved),
        }
        for code in sorted(set(baseline_positions) | set(scenario_positions))
        if baseline_positions.get(code) != scenario_positions.get(code)
    ]
    blockers_resolved = [
        baseline_unresolved[code]
        for code in sorted(set(baseline_unresolved) - set(scenario_unresolved))
    ]
    blockers_introduced = [
        scenario_unresolved[code]
        for code in sorted(set(scenario_unresolved) - set(baseline_unresolved))
    ]
    blockers_improved = [
        progress
        for code in sorted(set(baseline_unresolved) & set(scenario_unresolved))
        if (progress := _blocker_progress(baseline_unresolved[code], scenario_unresolved[code]))
    ]

    baseline_terms = baseline.get("estimated_additional_terms")
    scenario_terms = scenario.get("estimated_additional_terms")
    term_difference = (
        int(scenario_terms) - int(baseline_terms)
        if baseline_terms is not None and scenario_terms is not None
        else None
    )

    if baseline.get("simulation_completed") and scenario.get("simulation_completed"):
        if term_difference is not None and term_difference < 0:
            effect = "EARLIER"
        elif term_difference is not None and term_difference > 0:
            effect = "LATER"
        else:
            effect = "SAME"
    elif not baseline.get("simulation_completed") and scenario.get("simulation_completed"):
        effect = "FORECAST_COMPLETED"
    elif baseline.get("simulation_completed") and not scenario.get("simulation_completed"):
        effect = "FORECAST_BECAME_UNRESOLVED"
    elif (blockers_resolved or blockers_improved) and not blockers_introduced:
        effect = "UNRESOLVED_IMPROVEMENT"
    elif blockers_introduced and not blockers_resolved and not blockers_improved:
        effect = "UNRESOLVED_WORSE"
    else:
        effect = "NOT_DETERMINABLE"

    scenario_planned_terms = {
        code: planned_term
        for planned_term in scenario.get("term_plan") or []
        for code in planned_term.get("course_codes") or []
    }
    deferred_courses = []
    for code in removed_codes:
        planned_term = scenario_planned_terms.get(code)
        deferred_courses.append(
            {
                "code": code,
                "future_sequence": (
                    int(planned_term.get("sequence") or 0) if planned_term else None
                ),
                "academic_year": planned_term.get("academic_year") if planned_term else None,
                "term": planned_term.get("term") if planned_term else None,
                "unresolved": code in scenario_unresolved,
            }
        )

    # A partially improved prerequisite or credit-hour blocker is useful evidence
    # for an explicit what-if explanation, but it is not enough to call an
    # automatic one-for-one replacement "better".  Replacement search must only
    # surface a swap when the complete forecast is measurably earlier or changes
    # from unresolved to completed.  This also prevents an outside-plan course
    # from displacing a required current course merely because it unlocks one
    # downstream requirement.
    blocker_progress_only = effect == "UNRESOLVED_IMPROVEMENT"
    proven_improvement = effect in PROVEN_GRADUATION_IMPROVEMENT_EFFECTS
    return {
        "timing_effect": effect,
        "term_difference": term_difference,
        "terms_saved": max(0, -term_difference) if term_difference is not None else None,
        "exact_timing_comparison_available": term_difference is not None,
        "proven_improvement": proven_improvement,
        "complete_forecast_improved": proven_improvement,
        "blocker_progress_only": blocker_progress_only,
        "improvement_basis": (
            "COMPLETE_FORECAST"
            if proven_improvement
            else "BLOCKER_PROGRESS_ONLY"
            if blocker_progress_only
            else "NONE"
        ),
        "baseline_lower_bound_additional_terms": baseline.get("lower_bound_additional_terms"),
        "scenario_lower_bound_additional_terms": scenario.get("lower_bound_additional_terms"),
        "lower_bound_change": int(scenario.get("lower_bound_additional_terms") or 0)
        - int(baseline.get("lower_bound_additional_terms") or 0),
        "baseline_planning_credits": int(
            baseline.get("registered_credits_at_planning_baseline") or 0
        ),
        "scenario_planning_credits": int(
            scenario.get("registered_credits_at_planning_baseline") or 0
        ),
        "planning_credit_change": int(scenario.get("registered_credits_at_planning_baseline") or 0)
        - int(baseline.get("registered_credits_at_planning_baseline") or 0),
        # Compatibility aliases for existing local clients.
        "baseline_current_credits": int(baseline.get("registered_credits_now") or 0),
        "scenario_current_credits": int(scenario.get("registered_credits_now") or 0),
        "current_credit_change": int(scenario.get("registered_credits_now") or 0)
        - int(baseline.get("registered_credits_now") or 0),
        "plan_changed": bool(term_plan_changes),
        "term_plan_changes": term_plan_changes,
        "blockers_resolved": blockers_resolved,
        "blockers_improved": blockers_improved,
        "blockers_introduced": blockers_introduced,
        "deferred_courses": deferred_courses,
    }


def _prepare_current_term_changes(
    *,
    student_id: int,
    year: int,
    term: int,
    program: str,
    baseline: dict,
    remove_codes: list[str],
    add_codes: list[str],
    max_credits_per_term: int,
    allow_same_term_direct_prerequisites: bool = False,
    strict_added_course_hour_gates: bool = False,
    query_cache: dict[object, object] | None = None,
) -> dict:
    from core.models import Course, ProgrammeRequirement

    errors: list[dict] = []
    requested_add_codes = list(add_codes)
    baseline_courses = baseline.get("planning_baseline_courses_assumed_passed") or []
    baseline_by_code = {course["code"]: dict(course) for course in baseline_courses}
    passed_today, start = _start_of_a_scenario(
        student_id, year, term, program=program, query_cache=query_cache
    )
    actual_passed = start.passed

    plan_key = ("scenario_plan_rows", program.strip().upper())
    cached_plan_rows = query_cache.get(plan_key) if query_cache is not None else None
    if isinstance(cached_plan_rows, dict):
        plan_rows = cached_plan_rows
    else:
        plan_rows = {
            normalize_code(row["course_code"]): row
            for row in ProgrammeRequirement.objects.filter(program=program).values(
                "course_code",
                "course_name",
                "programme_term",
                "credit_hours",
                "type",
            )
        }
        if query_cache is not None:
            query_cache[plan_key] = plan_rows

    prerequisite_key = ("program_prerequisites", program.strip().upper())
    cached_prerequisites = query_cache.get(prerequisite_key) if query_cache is not None else None
    if isinstance(cached_prerequisites, dict):
        prerequisites_by_course = cached_prerequisites
    else:
        prerequisites_by_course = get_program_prerequisites(program)
        if query_cache is not None:
            query_cache[prerequisite_key] = prerequisites_by_course

    effective_add_codes = list(requested_add_codes)
    auto_added_codes: list[str] = []
    same_term_edges: list[dict] = []
    if allow_same_term_direct_prerequisites:
        project_successors = _graduation_project_successors(
            {
                code: {
                    "name": str(row.get("course_name") or ""),
                    "term": int(row.get("programme_term") or 0),
                }
                for code, row in plan_rows.items()
            },
            prerequisites_by_course,
        )
        retained_baseline_codes = set(baseline_by_code) - set(remove_codes)
        for target_code in requested_add_codes:
            target_plan_row = plan_rows.get(target_code)
            if target_plan_row is None or is_elective_slot(target_plan_row.get("type")):
                continue
            direct_prerequisites, _required_hours = split_hour_prereqs(
                prerequisites_by_course.get(target_code, [])
            )
            for raw_prerequisite in direct_prerequisites:
                prerequisite_code = normalize_code(raw_prerequisite)
                if not prerequisite_code or prerequisite_code in actual_passed:
                    continue
                if project_successors.get(prerequisite_code) == target_code:
                    errors.append(
                        {
                            "kind": "GRADUATION_PROJECT_SEQUENCE_REQUIRES_NEXT_TERM",
                            "course_code": target_code,
                            "prerequisite_code": prerequisite_code,
                        }
                    )
                    continue
                if (
                    prerequisite_code not in retained_baseline_codes
                    and prerequisite_code not in effective_add_codes
                ):
                    prerequisite_plan_row = plan_rows.get(prerequisite_code)
                    if prerequisite_plan_row is not None and not is_elective_slot(
                        prerequisite_plan_row.get("type")
                    ):
                        effective_add_codes.append(prerequisite_code)
                        auto_added_codes.append(prerequisite_code)
                if (
                    prerequisite_code in retained_baseline_codes
                    or prerequisite_code in effective_add_codes
                ):
                    same_term_edges.append(
                        {
                            "course_code": target_code,
                            "prerequisite_code": prerequisite_code,
                            "exception": "same_term_direct_prerequisite",
                        }
                    )

    if (
        len(remove_codes) > MAX_CURRENT_TERM_CHANGES
        or len(effective_add_codes) > MAX_CURRENT_TERM_CHANGES
    ):
        errors.append(
            {
                "kind": "TOO_MANY_CHANGES",
                "maximum_per_list": MAX_CURRENT_TERM_CHANGES,
            }
        )

    overlap = sorted(set(remove_codes) & set(effective_add_codes))
    if overlap:
        errors.append({"kind": "SAME_COURSE_REMOVED_AND_ADDED", "course_codes": overlap})

    for code in remove_codes:
        if code not in baseline_by_code:
            errors.append({"kind": "NOT_IN_CURRENT_TIMETABLE", "course_code": code})
    for code in effective_add_codes:
        if code in baseline_by_code and code not in remove_codes:
            errors.append({"kind": "ALREADY_IN_CURRENT_TIMETABLE", "course_code": code})
        if kind := _not_to_be_taken(code, passed_today, start):
            errors.append({"kind": kind, "course_code": code})

    course_key = ("scenario_course_rows", program.strip().upper())
    cached_course_rows = query_cache.get(course_key) if query_cache is not None else None
    missing_course_codes = (
        set(effective_add_codes) - set(cached_course_rows or {})
        if isinstance(cached_course_rows, dict)
        else set(effective_add_codes)
    )
    course_rows = dict(cached_course_rows) if isinstance(cached_course_rows, dict) else {}
    if missing_course_codes:
        course_rows.update(
            {
                normalize_code(course.course_code): course
                for course in Course.objects.filter(course_code__in=missing_course_codes)
            }
        )
        if query_cache is not None:
            query_cache[course_key] = course_rows

    additions = []
    for code in effective_add_codes:
        plan_row = plan_rows.get(code)
        course = course_rows.get(code)
        if plan_row and is_elective_slot(plan_row.get("type")):
            errors.append({"kind": "ELECTIVE_PLACEHOLDER_NOT_A_COURSE", "course_code": code})
            continue
        if course is None and plan_row is None:
            errors.append({"kind": "COURSE_NOT_ON_FILE", "course_code": code})
            continue
        credits = int(
            (plan_row or {}).get("credit_hours") or getattr(course, "credit_hours", 0) or 0
        )
        if credits <= 0:
            errors.append({"kind": "COURSE_CREDITS_UNKNOWN", "course_code": code})
            continue
        additions.append(
            {
                "code": code,
                "name": str(
                    (plan_row or {}).get("course_name") or getattr(course, "description", "") or ""
                ),
                "credits": credits,
                "section": "",
                "source": "graduation_what_if",
                "in_degree_plan": code in plan_rows,
                **(
                    {"auto_added_prerequisite": code in auto_added_codes}
                    if allow_same_term_direct_prerequisites
                    else {}
                ),
            }
        )

    retained = [dict(course) for course in baseline_courses if course["code"] not in remove_codes]
    modified_courses = sorted(retained + additions, key=lambda course: course["code"])
    modified_credits = sum(int(course.get("credits") or 0) for course in modified_courses)
    if modified_credits > max_credits_per_term:
        errors.append(
            {
                "kind": "SCENARIO_EXCEEDS_CREDIT_CAP",
                "credits": modified_credits,
                "maximum": max_credits_per_term,
            }
        )

    # This is a PROJECTION -- "if these courses were placed next term" -- not a
    # registration decision, so it must read credits on the same basis the
    # simulator does.  Left on the registrar aggregate alone it contradicted the
    # forecast outright on a zero-slack gate: the forecast placed the co-op and
    # reported graduation while this validator refused the very same course for
    # want of the very same credits, both on one adviser screen.
    earned = scenario_effective_credits(
        start.earned,
        int(baseline.get("passed_credits_in_plan") or 0)
        + sum(
            int(plan_rows[code].get("credit_hours") or 0)
            for code in (start.passed - passed_today) & plan_rows.keys()
        ),
    )

    if allow_same_term_direct_prerequisites:
        current_codes = {
            normalize_code(course.get("code") or "")
            for course in modified_courses
            if normalize_code(course.get("code") or "")
        }
        accepted_edges = [
            edge
            for edge in same_term_edges
            if edge["course_code"] in current_codes and edge["prerequisite_code"] in current_codes
        ]
        relaxed_prerequisite_codes = {edge["prerequisite_code"] for edge in accepted_edges}

        # A same-term exception is one level deep. A prerequisite course used by
        # that exception must itself be ordinarily eligible from completed work;
        # otherwise A -> B -> C could be collapsed into one term by recursively
        # treating every peer as passed. Hour gates are earned-only here too.
        for prerequisite_code in sorted(relaxed_prerequisite_codes):
            prerequisite_outcome = evaluate_prerequisites(
                prerequisites_by_course.get(prerequisite_code, []),
                actual_passed,
                set(),
                strict_passed_only=True,
                earned_credits=earned,
                registered_credits=0,
            )
            if not prerequisite_outcome.met:
                errors.append(
                    {
                        "kind": "SAME_TERM_PREREQUISITE_NOT_STRICTLY_ELIGIBLE",
                        "course_code": prerequisite_code,
                        "required_by": sorted(
                            edge["course_code"]
                            for edge in accepted_edges
                            if edge["prerequisite_code"] == prerequisite_code
                        ),
                        "missing_prerequisites": list(prerequisite_outcome.missing_courses),
                        "credit_hour_gate": (
                            {
                                "required": prerequisite_outcome.required_hours,
                                "effective": prerequisite_outcome.effective_hours,
                                "remaining": max(
                                    0,
                                    prerequisite_outcome.required_hours
                                    - prerequisite_outcome.effective_hours,
                                ),
                            }
                            if not prerequisite_outcome.hours_met
                            else None
                        ),
                    }
                )

        requested_add_set = set(requested_add_codes)
        for addition in additions:
            code = addition["code"]
            if code not in requested_add_set:
                continue
            outcome = evaluate_prerequisites(
                prerequisites_by_course.get(code, []),
                actual_passed,
                current_codes - {code},
                strict_passed_only=False,
                earned_credits=earned,
                registered_credits=0,
            )
            if outcome.missing_courses:
                errors.append(
                    {
                        "kind": "ADDED_COURSE_PREREQUISITES_UNMET",
                        "course_code": code,
                        "missing_prerequisites": sorted(outcome.missing_courses),
                    }
                )
            if not outcome.hours_met:
                errors.append(
                    {
                        "kind": "ADDED_COURSE_CREDIT_GATE_UNMET",
                        "course_code": code,
                        "required": outcome.required_hours,
                        "effective": outcome.effective_hours,
                        "remaining": outcome.required_hours - outcome.effective_hours,
                    }
                )
        same_term_edges = accepted_edges
    else:
        # A planning-baseline peer is not a passed prerequisite. The forecast may
        # assume all baseline courses pass before the *next* simulated term, but a
        # replacement being added to that same baseline cannot use a retained course
        # as though it were already completed. Corequisites require an explicit rule;
        # none is represented in this data model.
        satisfied = set(actual_passed)
        for addition in additions:
            code = addition["code"]
            course_prereqs, required_hours = split_hour_prereqs(
                prerequisites_by_course.get(code, [])
            )
            missing = sorted(
                prereq for prereq in course_prereqs if prereq not in satisfied - {code}
            )
            if missing:
                errors.append(
                    {
                        "kind": "ADDED_COURSE_PREREQUISITES_UNMET",
                        "course_code": code,
                        "missing_prerequisites": missing,
                    }
                )
            effective_credits = (
                earned if strict_added_course_hour_gates else earned + modified_credits
            )
            if required_hours and effective_credits < required_hours:
                errors.append(
                    {
                        "kind": "ADDED_COURSE_CREDIT_GATE_UNMET",
                        "course_code": code,
                        "required": required_hours,
                        "effective": effective_credits,
                        "remaining": required_hours - effective_credits,
                    }
                )

    auto_added_prerequisites = [
        course for course in additions if course["code"] in set(auto_added_codes)
    ]

    return {
        "valid": not errors,
        "errors": errors,
        "current_courses": modified_courses,
        "removed_courses": [
            baseline_by_code[code] for code in remove_codes if code in baseline_by_code
        ],
        "added_courses": additions,
        "outside_plan_additions": [course for course in additions if not course["in_degree_plan"]],
        "auto_added_prerequisites": auto_added_prerequisites,
        "same_term_direct_prerequisite_edges": same_term_edges,
    }


def _evaluate_current_term_changes(
    *,
    student_id: int,
    year: int,
    term: int,
    baseline: dict,
    remove_codes: list[str],
    add_codes: list[str],
    max_credits_per_term: int,
    allow_same_term_direct_prerequisites: bool = False,
    query_cache: dict[object, object] | None = None,
) -> dict:
    prepared = _prepare_current_term_changes(
        student_id=student_id,
        year=year,
        term=term,
        program=str(baseline.get("program") or ""),
        baseline=baseline,
        remove_codes=remove_codes,
        add_codes=add_codes,
        max_credits_per_term=max_credits_per_term,
        allow_same_term_direct_prerequisites=allow_same_term_direct_prerequisites,
        query_cache=query_cache,
    )
    if not prepared["valid"]:
        return {**prepared, "scenario_report": None, "comparison": None}

    scenario = build_graduation_report(
        student_id,
        year,
        term,
        planning_baseline_kind=str(baseline.get("planning_baseline_kind") or REGISTERED_TIMETABLE),
        max_credits_per_term=max_credits_per_term,
        _current_courses_override=prepared["current_courses"],
        _excluded_studying_codes=set(remove_codes),
        _prerequisite_map=(
            query_cache.get(
                ("program_prerequisites", str(baseline.get("program") or "").strip().upper())
            )
            if query_cache is not None
            else None
        ),
        _query_cache=query_cache,
    )
    return {
        **prepared,
        "scenario_report": scenario,
        "comparison": _compare_reports(baseline, scenario, remove_codes),
    }


def _replacement_rank(row: dict) -> tuple:
    effect_rank = {
        "EARLIER": 0,
        "FORECAST_COMPLETED": 1,
    }
    comparison = row["comparison"]
    return (
        effect_rank.get(comparison["timing_effect"], 9),
        comparison["term_difference"] if comparison["term_difference"] is not None else 99,
        -len(comparison["blockers_resolved"]),
        -len(comparison["blockers_improved"]),
        row["remove_course"]["code"],
        row["add_course"]["code"],
    )


def build_graduation_must_have_scenario(
    student_id: int,
    year: int,
    term: int,
    *,
    baseline_report: dict,
    must_have_courses: list[str] | tuple[str, ...] | None,
    allow_same_term_direct_prerequisites: bool = False,
    max_credits_per_term: int = DEFAULT_MAX_CREDITS_PER_TERM,
    _query_cache: dict[object, object] | None = None,
) -> dict:
    """Apply admin-only starting-term constraints to an existing forecast.

    This is deliberately a wrapper around the normal simulator, not another
    recommender policy. The supplied report remains the comparison baseline.
    Registered courses are never displaced. For a recommended or optimized
    hypothetical baseline, trailing unprotected courses may be displaced so the
    requested courses fit, but the result is explicitly labelled as a manual
    override rather than a re-optimized recommendation.

    The same-term prerequisite switch is a narrowly scoped, hypothetical waiver:
    it covers direct course edges only. It never relaxes hour gates, recursively
    chains prerequisites, or places verified Graduation Project I and II together.
    """
    from core.models import ProgrammeRequirement

    baseline = dict(baseline_report or {})
    requested_codes = _normalise_code_list(must_have_courses)
    cap = max(1, int(max_credits_per_term))
    allow_concurrent = bool(allow_same_term_direct_prerequisites)
    query_cache: dict[object, object] = _query_cache if _query_cache is not None else {}
    baseline_kind = str(baseline.get("planning_baseline_kind") or "").strip()
    program = str(baseline.get("program") or "").strip()
    baseline_courses = [
        dict(course)
        for course in baseline.get("planning_baseline_courses_assumed_passed") or []
        if isinstance(course, dict) and normalize_code(course.get("code") or "")
    ]
    baseline_by_code = {
        normalize_code(course.get("code") or ""): course for course in baseline_courses
    }

    plan_key = ("scenario_plan_rows", program.upper())
    cached_plan_rows = query_cache.get(plan_key)
    if isinstance(cached_plan_rows, dict):
        plan_rows = cached_plan_rows
    else:
        plan_rows = {
            normalize_code(row["course_code"]): row
            for row in ProgrammeRequirement.objects.filter(program=program).values(
                "course_code",
                "course_name",
                "programme_term",
                "credit_hours",
                "type",
            )
        }
        query_cache[plan_key] = plan_rows

    def display_row(code: str) -> dict:
        row = plan_rows.get(code) or {}
        return {
            "code": code,
            "name": str(row.get("course_name") or ""),
            "credits": int(row.get("credit_hours") or 0),
            "requirement_type": str(row.get("type") or ""),
            "programme_term": int(row.get("programme_term") or 0),
            "elective_slot": bool(row and is_elective_slot(row.get("type"))),
            "must_have": True,
            "auto_added_prerequisite": False,
            "scenario_role": "must_have",
        }

    recognized_requested_rows = [display_row(code) for code in requested_codes if code in plan_rows]

    def result_with_what_if(
        *,
        valid: bool,
        errors: list[dict],
        scenario: dict | None = None,
        already_rows: list[dict] | None = None,
        added_rows: list[dict] | None = None,
        auto_rows: list[dict] | None = None,
        edges: list[dict] | None = None,
        displaced_rows: list[dict] | None = None,
        comparison: dict | None = None,
    ) -> dict:
        output = dict(scenario if valid and scenario is not None else baseline)
        effective_must_have_rows = (
            [
                course
                for code in requested_codes
                for course in output.get("planning_baseline_courses_assumed_passed") or []
                if normalize_code(course.get("code") or "") == code
            ]
            if valid and scenario is not None
            else recognized_requested_rows
        )
        output["what_if"] = {
            "mode": MUST_HAVE_CURRENT_TERM,
            "valid": bool(valid),
            "allow_same_term_direct_prerequisites": allow_concurrent,
            "same_term_direct_prerequisite_approval": bool(valid and edges),
            "requested_must_have_course_codes": requested_codes,
            "must_have_courses": effective_must_have_rows,
            "already_in_baseline_courses": already_rows or [],
            "added_must_have_courses": added_rows or [],
            "auto_added_prerequisites": auto_rows or [],
            "same_term_direct_prerequisite_edges": edges or [],
            "displaced_baseline_courses": displaced_rows or [],
            "validation_errors": errors,
            "baseline": _scenario_summary(baseline) if baseline else None,
            "scenario": _scenario_summary(scenario) if valid and scenario else None,
            "comparison": comparison if valid else None,
            "timetable_check_required": bool(valid and ((added_rows or []) + (auto_rows or []))),
            "note": (
                "Read-only academic what-if. A same-term prerequisite edge is a hypothetical "
                "admin-approved exception, not a recorded corequisite or registration decision. "
                "Offerings, seats, timetable fit, and registration permission are not guaranteed."
            ),
        }
        return output

    validation_errors: list[dict] = []
    if not baseline or not program:
        validation_errors.append({"kind": "GRADUATION_BASELINE_UNAVAILABLE"})
    if baseline_kind not in {
        RECOMMENDED_CURRENT_TERM,
        REGISTERED_TIMETABLE,
        OPTIMIZED_CURRENT_OFFERINGS_KIND,
    }:
        validation_errors.append(
            {
                "kind": "UNSUPPORTED_GRADUATION_BASELINE",
                "planning_baseline_kind": baseline_kind,
            }
        )
    if not requested_codes:
        validation_errors.append({"kind": "NO_MUST_HAVE_COURSES"})
    if len(requested_codes) > MAX_CURRENT_TERM_CHANGES:
        validation_errors.append(
            {
                "kind": "TOO_MANY_CHANGES",
                "maximum_per_list": MAX_CURRENT_TERM_CHANGES,
            }
        )

    passed_today, start = _start_of_a_scenario(
        student_id, year, term, program=program, query_cache=query_cache
    )
    for code in requested_codes:
        plan_row = plan_rows.get(code)
        if plan_row is None:
            validation_errors.append({"kind": "MUST_HAVE_COURSE_NOT_IN_PLAN", "course_code": code})
        elif is_elective_slot(plan_row.get("type")):
            validation_errors.append(
                {"kind": "MUST_HAVE_ELECTIVE_PLACEHOLDER", "course_code": code}
            )
        elif kind := _not_to_be_taken(code, passed_today, start):
            validation_errors.append({"kind": kind, "course_code": code})

    already_rows = [
        dict(baseline_by_code[code]) for code in requested_codes if code in baseline_by_code
    ]
    missing_requested_codes = [code for code in requested_codes if code not in baseline_by_code]
    if validation_errors:
        return result_with_what_if(
            valid=False,
            errors=validation_errors,
            already_rows=already_rows,
        )

    # Resolve automatic direct prerequisites and all strict eligibility checks
    # before deciding whether a hypothetical baseline needs displacement. The
    # temporary cap only suppresses the additive cap error; it never weakens the
    # final configured cap or any academic rule.
    generous_cap = max(
        cap,
        sum(int(course.get("credits") or 0) for course in baseline_courses)
        + sum(int(row.get("credit_hours") or 0) for row in plan_rows.values())
        + cap,
    )
    prepared = _prepare_current_term_changes(
        student_id=student_id,
        year=year,
        term=term,
        program=program,
        baseline=baseline,
        remove_codes=[],
        add_codes=missing_requested_codes,
        max_credits_per_term=generous_cap,
        allow_same_term_direct_prerequisites=allow_concurrent,
        strict_added_course_hour_gates=True,
        query_cache=query_cache,
    )
    if not prepared["valid"]:
        return result_with_what_if(
            valid=False,
            errors=prepared["errors"],
            already_rows=already_rows,
            added_rows=[
                course
                for course in prepared["added_courses"]
                if course["code"] in set(missing_requested_codes)
            ],
            auto_rows=prepared["auto_added_prerequisites"],
            edges=prepared["same_term_direct_prerequisite_edges"],
        )

    added_codes = {course["code"] for course in prepared["added_courses"]}
    auto_codes = {course["code"] for course in prepared["auto_added_prerequisites"]}
    edge_prerequisite_codes = {
        edge["prerequisite_code"] for edge in prepared["same_term_direct_prerequisite_edges"]
    }
    protected_baseline_codes = (set(requested_codes) | edge_prerequisite_codes) & set(
        baseline_by_code
    )
    forced_credits = sum(
        int(course.get("credits") or 0) for course in prepared["added_courses"]
    ) + sum(int(baseline_by_code[code].get("credits") or 0) for code in protected_baseline_codes)
    if forced_credits > cap:
        return result_with_what_if(
            valid=False,
            errors=[
                {
                    "kind": "MUST_HAVE_COURSES_EXCEED_CREDIT_CAP",
                    "credits": forced_credits,
                    "maximum": cap,
                }
            ],
            already_rows=already_rows,
            added_rows=[
                course
                for course in prepared["added_courses"]
                if course["code"] in set(missing_requested_codes)
            ],
            auto_rows=prepared["auto_added_prerequisites"],
            edges=prepared["same_term_direct_prerequisite_edges"],
        )

    retained_baseline = list(baseline_courses)
    displaced_rows: list[dict] = []
    if baseline_kind != REGISTERED_TIMETABLE:
        total_credits = sum(
            int(course.get("credits") or 0) for course in prepared["current_courses"]
        )
        displaced_codes: set[str] = set()
        for course in reversed(baseline_courses):
            if total_credits <= cap:
                break
            code = normalize_code(course.get("code") or "")
            if code in protected_baseline_codes:
                continue
            displaced_codes.add(code)
            displaced_rows.append(dict(course))
            total_credits -= int(course.get("credits") or 0)
        displaced_rows.reverse()
        retained_baseline = [
            course
            for course in baseline_courses
            if normalize_code(course.get("code") or "") not in displaced_codes
        ]

    working_baseline = dict(baseline)
    working_baseline["planning_baseline_courses_assumed_passed"] = retained_baseline
    final_prepared = _prepare_current_term_changes(
        student_id=student_id,
        year=year,
        term=term,
        program=program,
        baseline=working_baseline,
        remove_codes=[],
        add_codes=missing_requested_codes,
        max_credits_per_term=cap,
        allow_same_term_direct_prerequisites=allow_concurrent,
        strict_added_course_hour_gates=True,
        query_cache=query_cache,
    )
    if not final_prepared["valid"]:
        return result_with_what_if(
            valid=False,
            errors=final_prepared["errors"],
            already_rows=already_rows,
            added_rows=[
                course
                for course in final_prepared["added_courses"]
                if course["code"] in set(missing_requested_codes)
            ],
            auto_rows=final_prepared["auto_added_prerequisites"],
            edges=final_prepared["same_term_direct_prerequisite_edges"],
            displaced_rows=displaced_rows,
        )

    prepared_by_code = {
        normalize_code(course.get("code") or ""): dict(course)
        for course in final_prepared["current_courses"]
    }
    ordered_codes: list[str] = []
    for course in retained_baseline:
        code = normalize_code(course.get("code") or "")
        if code and code not in ordered_codes:
            ordered_codes.append(code)
    for code in missing_requested_codes:
        if code in prepared_by_code and code not in ordered_codes:
            ordered_codes.append(code)
    for course in final_prepared["auto_added_prerequisites"]:
        code = normalize_code(course.get("code") or "")
        if code and code not in ordered_codes:
            ordered_codes.append(code)

    annotated_current_courses: list[dict] = []
    requested_set = set(requested_codes)
    for code in ordered_codes:
        course = prepared_by_code[code]
        course["must_have"] = code in requested_set
        course["auto_added_prerequisite"] = code in auto_codes
        if code in requested_set and code not in baseline_by_code:
            course["scenario_role"] = "must_have"
            course["source"] = "admin_override"
        elif code in auto_codes:
            course["scenario_role"] = "auto_prerequisite"
            course["source"] = "same_term_direct_prerequisite"
        else:
            # A requested course already present in the selected baseline keeps
            # its factual/recommendation provenance; the constraint is already
            # satisfied and must not relabel it as a hypothetical registration.
            course["scenario_role"] = "retained_baseline"
        annotated_current_courses.append(course)

    engine_baseline_kind = (
        baseline_kind if baseline_kind in PLANNING_BASELINE_KINDS else RECOMMENDED_CURRENT_TERM
    )
    prerequisite_map = query_cache.get(("program_prerequisites", program.upper()))
    scenario = build_graduation_report(
        student_id,
        year,
        term,
        planning_baseline_kind=engine_baseline_kind,
        max_credits_per_term=cap,
        _current_courses_override=annotated_current_courses,
        _excluded_studying_codes={
            normalize_code(course.get("code") or "") for course in displaced_rows
        },
        _prerequisite_map=prerequisite_map if isinstance(prerequisite_map, dict) else None,
        _query_cache=query_cache,
    )
    if not scenario:
        return result_with_what_if(
            valid=False,
            errors=[{"kind": "GRADUATION_SCENARIO_UNAVAILABLE"}],
            already_rows=already_rows,
            displaced_rows=displaced_rows,
        )

    # Preserve the selected tab as the baseline origin while making it explicit
    # that a manual constraint changed the starting term. In optimized mode the
    # exact optimizer was *not* rerun, so its original result is nested as base
    # evidence and optimization_complete is deliberately false.
    scenario["planning_baseline_kind"] = baseline_kind
    scenario_baseline = dict(scenario.get("planning_baseline") or {})
    scenario_baseline["kind"] = baseline_kind
    scenario["planning_baseline"] = scenario_baseline
    scenario["planning_baseline_provenance"] = {
        "source": "admin_must_have_override",
        "base_planning_baseline_kind": baseline_kind,
        "manual_constraint_applied": True,
        "baseline_reoptimized": False,
        "registered_courses_displaced": False,
        "displaced_baseline_course_codes": [
            normalize_code(course.get("code") or "") for course in displaced_rows
        ],
        "base_provenance": baseline.get("planning_baseline_provenance"),
    }
    if baseline_kind == OPTIMIZED_CURRENT_OFFERINGS_KIND:
        base_optimization = baseline.get("offering_optimization") or baseline.get("optimization")
        manual_optimization = {
            "mode": OPTIMIZED_CURRENT_OFFERINGS_KIND,
            "optimization_complete": False,
            "manual_override_applied": True,
            "reoptimized": False,
            "base_optimization": base_optimization,
        }
        scenario["offering_optimization"] = manual_optimization
        scenario["optimization"] = manual_optimization
    assumptions = list(scenario.get("simulation_assumptions") or [])
    assumptions.insert(
        0,
        "The starting term contains an admin-selected must-have constraint; this is a "
        "read-only scenario and was not re-optimized.",
    )
    if final_prepared["same_term_direct_prerequisite_edges"]:
        assumptions.insert(
            1,
            "Only the displayed direct prerequisite edges are hypothetically allowed in "
            "the same term; prerequisite courses and hour gates remain strict.",
        )
    scenario["simulation_assumptions"] = assumptions

    comparison = _compare_reports(
        baseline,
        scenario,
        [normalize_code(course.get("code") or "") for course in displaced_rows],
    )
    scenario_rows_by_code = {
        normalize_code(course.get("code") or ""): course
        for course in scenario.get("planning_baseline_courses_assumed_passed") or []
    }
    return result_with_what_if(
        valid=True,
        errors=[],
        scenario=scenario,
        already_rows=[
            scenario_rows_by_code.get(code, baseline_by_code[code])
            for code in requested_codes
            if code in baseline_by_code
        ],
        added_rows=[
            scenario_rows_by_code[code]
            for code in requested_codes
            if code in added_codes and code in scenario_rows_by_code
        ],
        auto_rows=[
            scenario_rows_by_code[code] for code in auto_codes if code in scenario_rows_by_code
        ],
        edges=final_prepared["same_term_direct_prerequisite_edges"],
        displaced_rows=displaced_rows,
        comparison=comparison,
    )


def build_graduation_what_if(
    student_id: int,
    year: int,
    term: int,
    *,
    planning_baseline_kind: str = REGISTERED_TIMETABLE,
    remove_current_courses: list[str] | None = None,
    add_current_courses: list[str] | None = None,
    search_better_replacements: bool = False,
    max_credits_per_term: int = DEFAULT_MAX_CREDITS_PER_TERM,
    max_replacement_results: int = MAX_REPLACEMENT_RESULTS,
    allow_same_term_direct_prerequisites: bool = False,
    replacement_remove_course: str | None = None,
    replacement_add_course: str | None = None,
    exact_result_credits: int | None = None,
    max_result_credits: int | None = None,
    _query_cache: dict[object, object] | None = None,
) -> dict:
    """Compare planning-baseline changes without mutating real records.

    Result-credit predicates constrain replacement-search candidates before the
    bounded result slice. They do not broaden the 120-pair evaluation ceiling.
    """
    from core.models import Course

    baseline_kind = _validate_planning_baseline_kind(planning_baseline_kind)
    cap = max(1, int(max_credits_per_term))
    replacement_result_limit = max(
        1,
        min(int(max_replacement_results), MAX_REPLACEMENT_EVALUATIONS),
    )
    exact_replacement_credits = (
        int(exact_result_credits) if exact_result_credits is not None else None
    )
    maximum_replacement_credits = (
        int(max_result_credits) if max_result_credits is not None else None
    )
    if exact_replacement_credits is not None and exact_replacement_credits < 0:
        raise ValueError("exact_result_credits must be zero or greater.")
    if maximum_replacement_credits is not None and maximum_replacement_credits < 0:
        raise ValueError("max_result_credits must be zero or greater.")
    if (
        exact_replacement_credits is not None
        and maximum_replacement_credits is not None
        and exact_replacement_credits > maximum_replacement_credits
    ):
        raise ValueError("exact_result_credits cannot exceed max_result_credits.")
    remove_codes = _normalise_code_list(remove_current_courses)
    add_codes = _normalise_code_list(add_current_courses)
    replacement_remove_filter = normalize_code(replacement_remove_course or "")
    replacement_add_filter = normalize_code(replacement_add_course or "")
    # All candidates in this bounded what-if call observe one immutable database
    # snapshot. Reuse those reads only for the lifetime of this request; a later
    # request always starts from fresh rows.
    query_cache: dict[object, object] = _query_cache if _query_cache is not None else {}
    baseline = build_graduation_report(
        student_id,
        year,
        term,
        planning_baseline_kind=baseline_kind,
        max_credits_per_term=cap,
        _query_cache=query_cache,
    )
    if not baseline:
        return {}

    if search_better_replacements and (remove_codes or add_codes):
        return {
            **baseline,
            "what_if": {
                "mode": "replacement_search",
                "valid": False,
                "validation_errors": [{"kind": "SEARCH_CANNOT_BE_COMBINED_WITH_EXPLICIT_CHANGES"}],
                "baseline": _scenario_summary(baseline),
            },
        }

    if not search_better_replacements:
        evaluated = _evaluate_current_term_changes(
            student_id=student_id,
            year=year,
            term=term,
            baseline=baseline,
            remove_codes=remove_codes,
            add_codes=add_codes,
            max_credits_per_term=cap,
            allow_same_term_direct_prerequisites=allow_same_term_direct_prerequisites,
            query_cache=query_cache,
        )
        scenario = evaluated.get("scenario_report") or baseline
        return {
            **scenario,
            "what_if": {
                "mode": "explicit_changes",
                "valid": bool(evaluated["valid"]),
                "validation_errors": evaluated["errors"],
                "removed_current_courses": evaluated["removed_courses"],
                "added_current_courses": evaluated["added_courses"],
                "outside_plan_additions": evaluated["outside_plan_additions"],
                **(
                    {
                        "allow_same_term_direct_prerequisites": True,
                        "same_term_direct_prerequisite_approval": bool(
                            evaluated["valid"] and evaluated["same_term_direct_prerequisite_edges"]
                        ),
                        "auto_added_prerequisites": evaluated["auto_added_prerequisites"],
                        "same_term_direct_prerequisite_edges": evaluated[
                            "same_term_direct_prerequisite_edges"
                        ],
                    }
                    if allow_same_term_direct_prerequisites
                    else {}
                ),
                "baseline": _scenario_summary(baseline),
                "scenario": _scenario_summary(scenario) if evaluated["valid"] else None,
                "comparison": evaluated["comparison"],
                "timetable_check_required": bool(evaluated["valid"] and add_codes),
                "note": (
                    "Academic what-if only. It does not prove that an added course is "
                    "offered, has a seat, fits the timetable, or may be registered."
                ),
            },
        }

    current_codes = {
        course["code"] for course in baseline.get("planning_baseline_courses_assumed_passed") or []
    }
    # An elective row one of those courses is counted for is in progress too: it
    # is not a course to offer as a replacement.
    current_codes |= {
        str(row.get("row_code") or "")
        for row in baseline.get("baseline_elective_rows_filled") or []
        if row.get("row_code")
    }
    unlock = build_unlock_report(
        student_id,
        year,
        term,
        additional_studying_codes=current_codes,
        registered_credits_override=int(
            baseline.get("registered_credits_at_planning_baseline") or 0
        ),
        _query_cache=query_cache,
    )
    candidates = {course["code"] for course in (unlock.get("open_courses") or [])}
    candidates.update(
        prereq
        for blocker in baseline.get("unresolved_requirements") or []
        for prereq in blocker.get("missing_prerequisites_outside_plan") or []
    )
    known_candidates = set(
        Course.objects.filter(course_code__in=candidates).values_list("course_code", flat=True)
    )
    candidate_codes = sorted(
        normalize_code(code)
        for code in known_candidates
        if normalize_code(code) not in current_codes
    )
    if replacement_add_filter:
        candidate_codes = [code for code in candidate_codes if code == replacement_add_filter]

    removable_courses = list(baseline.get("planning_baseline_courses_assumed_passed") or [])
    if replacement_remove_filter:
        removable_courses = [
            course
            for course in removable_courses
            if normalize_code(course.get("code") or "") == replacement_remove_filter
        ]

    improving = []
    unproven_blocker_progress_pairs = 0
    result_credit_predicate_filtered_count = 0
    evaluated_count = 0
    truncated = False
    for removed in removable_courses:
        for candidate in candidate_codes:
            if evaluated_count >= MAX_REPLACEMENT_EVALUATIONS:
                truncated = True
                break
            evaluated_count += 1
            evaluated = _evaluate_current_term_changes(
                student_id=student_id,
                year=year,
                term=term,
                baseline=baseline,
                remove_codes=[removed["code"]],
                add_codes=[candidate],
                max_credits_per_term=cap,
                query_cache=query_cache,
            )
            comparison = evaluated.get("comparison")
            if not evaluated["valid"] or not comparison:
                continue
            if comparison.get("blocker_progress_only"):
                unproven_blocker_progress_pairs += 1
            if not comparison["proven_improvement"]:
                continue
            scenario_credits_raw = comparison.get("scenario_planning_credits")
            scenario_credits = (
                int(scenario_credits_raw)
                if scenario_credits_raw is not None
                else sum(int(course.get("credits") or 0) for course in evaluated["current_courses"])
            )
            if (
                exact_replacement_credits is not None
                and scenario_credits != exact_replacement_credits
            ) or (
                maximum_replacement_credits is not None
                and scenario_credits > maximum_replacement_credits
            ):
                result_credit_predicate_filtered_count += 1
                continue
            improving.append(
                {
                    "remove_course": evaluated["removed_courses"][0],
                    "add_course": evaluated["added_courses"][0],
                    "outside_plan_addition": bool(evaluated["outside_plan_additions"]),
                    "comparison": comparison,
                    "scenario": _scenario_summary(evaluated["scenario_report"]),
                }
            )
        if truncated:
            break
    improving.sort(key=_replacement_rank)

    result_credit_search: dict[str, object] = {}
    if exact_replacement_credits is not None or maximum_replacement_credits is not None:
        result_credit_search = {
            "result_credit_predicate": {
                "exact_credit_hours": exact_replacement_credits,
                "maximum_credit_hours": maximum_replacement_credits,
            },
            "result_credit_predicate_filtered_count": (result_credit_predicate_filtered_count),
        }

    return {
        **baseline,
        "what_if": {
            "mode": "replacement_search",
            "valid": True,
            "validation_errors": [],
            "baseline": _scenario_summary(baseline),
            "candidate_courses_considered": candidate_codes,
            "requested_remove_course": replacement_remove_filter or None,
            "requested_add_course": replacement_add_filter or None,
            "pairs_evaluated": evaluated_count,
            "search_truncated": truncated,
            "unproven_blocker_progress_pairs": unproven_blocker_progress_pairs,
            "improving_replacements_found": len(improving),
            "replacement_results_truncated": len(improving) > replacement_result_limit,
            "improving_replacements": improving[:replacement_result_limit],
            **result_credit_search,
            "no_proven_improvement": not improving,
            "timetable_check_required": bool(improving),
            "note": (
                "Academic comparison only. Candidates are prerequisite-ready in recorded "
                "data, but offerings, seats, timetable clashes, and registration permission "
                "are not established."
            ),
        },
    }
