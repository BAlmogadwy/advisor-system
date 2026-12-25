"""
core/services/credit_shortfall_analysis.py
Credit shortfall analysis for students below minimum recommended credits.

Finds students whose recommended course load is below a threshold (default
12 credits) and identifies:
  - Blocked courses: prerequisites not yet passed/studying
  - Recoverable courses: prerequisites met but not recommended (could be added)

A student's hours are those of the list a timetable is generated from: an elective slot
counts through the course the student takes for it, and a slot nothing is published for
under its own name. A slot that is published but has no course for this student counts
nothing and is named with the reason. Slots beyond the list are recoverable only through
a course published for them in the year and term of the report.

Ported from taibahScraping/utils/analyse_live_shortfall.py to use Django models.
"""

from __future__ import annotations

import logging
from collections import Counter
from collections.abc import Mapping
from functools import partial

from core.models import (
    Course,
    Prerequisite,
    ProgrammeRequirement,
    Student,
    StudentCourse,
)
from core.services.credit_policy import REGULATORY_MIN_CREDITS
from core.services.elective_slots import courses_open_to_student
from core.services.elective_validation import ElectiveMappingError, ElectiveSelection
from core.services.recommender import recommended_credit_limit
from core.services.recommender_batch import batch_recommend
from core.services.reporting import (
    ElectiveTrace,
    get_student_ids,
    resolve_elective_recommendations,
)
from core.services.student_helpers import is_elective_slot

logger = logging.getLogger(__name__)

# Third copy of this literal historically. Shared so the regulatory minimum
# has exactly one definition. See core/services/credit_policy.py.
MIN_CREDITS = REGULATORY_MIN_CREDITS

#: Why no course can fill a slot, where a course says which prerequisite is missing.
_SLOT_STATUS_TEXT = {
    "NOT_PUBLISHED": "not published for this term",
    "INVALID_MAPPING": "mapping is invalid",
}


def _build_credit_maps(programs: list[str]) -> tuple[dict[str, int], dict[str, dict[str, int]]]:
    """Build course_code → credit_hours from Course table + ProgrammeRequirement.

    Returns ``(all, own)``. Plans may disagree about a course: ``own[program]`` has the
    hours of that programme's plan, and those of ``all`` for a course it gives none.
    """
    credit_map: dict[str, int] = {}
    for c in Course.objects.all():
        if c.credit_hours:
            credit_map[c.course_code] = c.credit_hours
    # ProgrammeRequirement may have different credits per program — override
    plans: dict[str, dict[str, int]] = {program: {} for program in programs}
    for pr in ProgrammeRequirement.objects.filter(program__in=programs):
        if pr.credit_hours:
            credit_map[pr.course_code] = plans[pr.program][pr.course_code] = pr.credit_hours
    return credit_map, {program: {**credit_map, **plan} for program, plan in plans.items()}


def _get_student_courses(student_id: int) -> tuple[set[str], set[str]]:
    """Return (passed_codes, studying_codes) for a student."""
    passed = set(
        StudentCourse.objects.filter(student_id=student_id, status="passed")
        .select_related("course")
        .values_list("course__course_code", flat=True)
    )
    studying = set(
        StudentCourse.objects.filter(student_id=student_id, status="studying")
        .select_related("course")
        .values_list("course__course_code", flat=True)
    )
    return passed, studying


def _get_prerequisites(course_code: str, program: str) -> list[str]:
    """Return list of prerequisite course codes for a course in a program."""
    return list(
        Prerequisite.objects.filter(course_code=course_code, program=program).values_list(
            "prerequisite_course_code", flat=True
        )
    )


def _published_electives(program: str, year: int, semester: int) -> ElectiveSelection | None:
    """The programme's elective publications for the term; None while no term is chosen."""
    try:
        return ElectiveSelection(program, str(year), semester)
    except ElectiveMappingError:
        return None


def analyse_student_shortfall(
    student_id: int,
    program: str,
    recommendations: list[str],
    credit_map: dict[str, int],
    selection: ElectiveSelection | None,
    slot_of: Mapping[str, str],
    min_credits: int = MIN_CREDITS,
) -> dict | None:
    """Analyse a single student's credit shortfall.

    ``credit_map`` has the hours of the student's own plan (``_build_credit_maps``),
    ``selection`` holds the programme's elective publications for the term
    (``_published_electives``), ``slot_of`` the slot each recommended elective
    fills (``ElectiveTrace``).
    Returns None if the student has enough credits (>= min_credits).
    Otherwise returns a dict with shortfall details.
    """
    # The plan knows an elective by its slot.
    on_the_plan = [slot_of.get(c, c) for c in recommendations]
    total_credits = sum(credit_map.get(c, 3) for c in on_the_plan)

    if total_credits >= min_credits:
        return None

    passed, studying = _get_student_courses(student_id)

    # All courses in this student's programme plan
    plan_types = dict(
        ProgrammeRequirement.objects.filter(program=program).values_list("course_code", "type")
    )
    plan_courses = set(plan_types)

    # Courses remaining: not passed, not studying, not recommended
    remaining = plan_courses - passed - studying - {*recommendations, *on_the_plan}

    # Student credit hours for hour-based prerequisites like "80(HOURS)"
    import re

    _hour_pattern = re.compile(r"^(\d+)\s*\(?\s*HOURS?\s*\)?$", re.IGNORECASE)
    student = Student.objects.filter(student_id=student_id).first()
    student_earned = (student.total_earned_credits or 0) if student else 0
    student_current = (student.current_registered_credits or 0) if student else 0

    blocked: list[tuple[str, str]] = []
    recoverable: list[str] = []

    for code in sorted(remaining):
        # If this is an elective placeholder (IS3), check the courses published
        # for it (IS481, IS486, IS411) instead.
        if is_elective_slot(plan_types[code]):
            status, options, _ = selection.resolve(code) if selection else ("NOT_PUBLISHED", [], [])
            eligible_electives = courses_open_to_student(
                options,
                passed,
                studying,
                on_the_list=recommendations,
                earned_credits=student_earned,
                registered_credits=student_current,
            )
            if eligible_electives:
                recoverable.append(f"{code} ({'/'.join(eligible_electives)})")
            else:
                blocked.append(
                    (code, _SLOT_STATUS_TEXT.get(status, "no eligible elective courses"))
                )
        else:
            prereqs = _get_prerequisites(code, program)
            missing = []
            for p in prereqs:
                # Handle hour-based prerequisites like "80(HOURS)"
                hour_match = _hour_pattern.match(p)
                if hour_match:
                    req_hours = int(hour_match.group(1))
                    if student_earned + student_current < req_hours:
                        missing.append(f"{p} (have {student_earned}+{student_current})")
                elif p not in passed and p not in studying:
                    missing.append(p)
            if missing:
                blocked.append((code, ", ".join(missing)))
            else:
                recoverable.append(code)

    # For students with 0 recommendations, classify their status:
    # - graduating: no remaining courses in plan (all passed/studying)
    # - near_graduating: only have remaining courses they're currently studying
    # - still_needs: have courses they haven't started yet
    graduation_status = None
    remaining_courses: list[str] = []
    studying_courses: list[str] = []

    if not recommendations:
        studying_codes = studying
        all_remaining = plan_courses - passed - studying
        remaining_courses = sorted(all_remaining)
        studying_courses = sorted(studying_codes & plan_courses)

        if len(all_remaining) == 0:
            graduation_status = "graduating"
        elif all_remaining <= set(r[0] for r in blocked):
            # All remaining are blocked by prerequisites
            graduation_status = "blocked"
        else:
            graduation_status = "still_needs"

    # Student metadata
    student = Student.objects.filter(student_id=student_id).first()

    return {
        "student_id": student_id,
        "program": program,
        "recommended_credits": total_credits,
        "recommended_courses": recommendations,
        "blocked_courses": blocked,
        "recoverable_courses": recoverable,
        "graduation_status": graduation_status,
        "remaining_courses": remaining_courses,
        "studying_courses": studying_courses,
        "gpa": student.gpa if student else None,
        "earned_credits": student.total_earned_credits if student else None,
    }


def run_shortfall_analysis(
    year: int,
    semester: int,
    programs: list[str],
    section: str | None = None,
    min_credits: int | None = None,
) -> dict:
    """Run credit shortfall analysis for a set of programs.

    Parameters
    ----------
    year : int
        Academic year (Hijri).
    semester : int
        Semester number (1, 2, or 3).
    programs : list[str]
        Program codes to analyse (e.g. ["IS", "IS2"]).
    section : str | None
        Optional section filter ("M", "F", or None for all).
    min_credits : int | None
        Minimum recommended credits threshold. By default 12, or in the summer
        term the most a list may hold: a full summer list is no shortfall.

    Returns
    -------
    dict with keys:
        total_students, shortfall_count, ok_count,
        shortfall_students (list of per-student dicts),
        top_recoverable (list of (course_code, count, credits)),
        summary_by_program (dict of program → counts)
    """
    if min_credits is None:
        min_credits = min(MIN_CREDITS, recommended_credit_limit(semester))
    student_ids = get_student_ids(
        program=programs if len(programs) > 1 else programs[0],
        section=section,
    )

    logger.info(
        "Shortfall analysis: %d students, programs=%s, section=%s",
        len(student_ids),
        programs,
        section,
    )

    # Get recommendations per program
    trace = ElectiveTrace()
    all_recs: dict[int, list[str]] = {}
    student_program_map: dict[int, str] = {}

    for prog in programs:
        prog_sids = list(
            Student.objects.filter(student_id__in=student_ids, program=prog).values_list(
                "student_id", flat=True
            )
        )
        if prog_sids:
            recommend = partial(
                batch_recommend,
                program=prog,
                current_academic_year=year,
                current_semester=semester,
            )
            recs = resolve_elective_recommendations(
                recommend(prog_sids),
                year=year,
                semester=semester,
                program=prog,
                trace=trace,
                recommend_again=recommend,
                unpublished_by_name=True,
            )
            all_recs.update(recs)
            for sid in prog_sids:
                student_program_map[sid] = prog

    credit_map, own_credit_maps = _build_credit_maps(programs)
    selections = {prog: _published_electives(prog, year, semester) for prog in programs}

    # Analyse each student
    shortfall_students: list[dict] = []
    all_recoverable: Counter[str] = Counter()
    program_counts: dict[str, dict[str, int]] = {
        p: {"total": 0, "shortfall": 0, "ok": 0} for p in programs
    }

    for sid in student_ids:
        prog = student_program_map.get(sid)
        if not prog:
            continue

        program_counts[prog]["total"] += 1
        recs = all_recs.get(sid, [])

        result = analyse_student_shortfall(
            student_id=sid,
            program=prog,
            recommendations=recs,
            credit_map=own_credit_maps[prog],
            selection=selections[prog],
            slot_of=trace.slot_of.get(sid, {}),
            min_credits=min_credits,
        )

        if result:
            shortfall_students.append(result)
            program_counts[prog]["shortfall"] += 1
            for code in result["recoverable_courses"]:
                all_recoverable[code] += 1
        else:
            program_counts[prog]["ok"] += 1

    # Sort by credits ascending (worst first)
    shortfall_students.sort(key=lambda s: (s["recommended_credits"], s["student_id"]))

    # Top recoverable with credit info
    top_recoverable = [
        {
            "course_code": code,
            "count": count,
            "credits": credit_map.get(code, 3),
        }
        for code, count in all_recoverable.most_common(15)
    ]

    total = len(student_ids)
    shortfall_count = len(shortfall_students)

    logger.info(
        "Shortfall analysis complete: %d/%d below %d credits",
        shortfall_count,
        total,
        min_credits,
    )

    # Classify zero-recommendation students
    zero_rec_students = [s for s in shortfall_students if s["recommended_credits"] == 0]
    graduating = [s for s in zero_rec_students if s.get("graduation_status") == "graduating"]
    still_needs = [s for s in zero_rec_students if s.get("graduation_status") == "still_needs"]
    blocked_only = [s for s in zero_rec_students if s.get("graduation_status") == "blocked"]

    zero_recommendation_summary = {
        "total": len(zero_rec_students),
        "graduating_this_term": len(graduating),
        "still_needs_courses": len(still_needs),
        "all_remaining_blocked": len(blocked_only),
        "graduating_students": [
            {
                "student_id": s["student_id"],
                "program": s["program"],
                "gpa": s["gpa"],
                "earned_credits": s["earned_credits"],
                "studying": s["studying_courses"],
            }
            for s in graduating
        ],
        "still_needs_students": [
            {
                "student_id": s["student_id"],
                "program": s["program"],
                "gpa": s["gpa"],
                "earned_credits": s["earned_credits"],
                "remaining": s["remaining_courses"],
                "recoverable": s["recoverable_courses"],
                "studying": s["studying_courses"],
            }
            for s in still_needs
        ],
    }

    return {
        "total_students": total,
        "shortfall_count": shortfall_count,
        "ok_count": total - shortfall_count,
        "min_credits": min_credits,
        "shortfall_students": shortfall_students,
        "top_recoverable": top_recoverable,
        "summary_by_program": program_counts,
        "zero_recommendation_summary": zero_recommendation_summary,
    }
