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
a course published for them in the year and term of the report. An elective row that a course
of the running term is taken for is being studied: nobody has to add it.

Ported from taibahScraping/utils/analyse_live_shortfall.py to use Django models.
"""

from __future__ import annotations

import logging
from collections import Counter, defaultdict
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
from core.services.elective_rows_taken import elective_rows_taken_now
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
from core.services.student_sections import cohort_of_student_section
from core.services.term_electives import SIDES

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


def _get_student_courses(student_ids: list[int]) -> dict[int, tuple[set[str], set[str]]]:
    """Return {student_id: (passed_codes, studying_codes)}."""
    courses: dict[int, tuple[set[str], set[str]]] = {sid: (set(), set()) for sid in student_ids}
    for sid, code, status in StudentCourse.objects.filter(
        student_id__in=student_ids, status__in=("passed", "studying")
    ).values_list("student_id", "course__course_code", "status"):
        passed, studying = courses[sid]
        (passed if status == "passed" else studying).add(code)
    return courses


def _get_plan_types(programs: list[str]) -> dict[str, dict[str, str]]:
    """Return {program: {course_code: type}} with all courses of each programme's plan."""
    types: dict[str, dict[str, str]] = {program: {} for program in programs}
    for program, code, kind in ProgrammeRequirement.objects.filter(
        program__in=programs
    ).values_list("program", "course_code", "type"):
        types[program][code] = kind
    return types


def _get_prerequisites(programs: list[str]) -> dict[str, dict[str, list[str]]]:
    """Return {program: {course_code: prerequisite course codes}}."""
    prerequisites: dict[str, dict[str, list[str]]] = {p: defaultdict(list) for p in programs}
    for program, code, needed in (
        Prerequisite.objects.filter(program__in=programs)
        .order_by("prerequisite_course_code")
        .values_list("program", "course_code", "prerequisite_course_code")
    ):
        prerequisites[program][code].append(needed)
    return prerequisites


def _published_electives(program: str, year: int, semester: int) -> dict[str, ElectiveSelection]:
    """The programme's elective publications for the term, those of each side; none while no
    term is chosen."""
    try:
        first = ElectiveSelection(program, str(year), semester, side=SIDES[0])
    except ElectiveMappingError:
        return {}
    return {side: first.for_side(side) for side in SIDES}


def analyse_student_shortfall(
    student: Student,
    program: str,
    recommendations: list[str],
    on_the_plan: list[str],
    total_credits: int,
    passed: set[str],
    studying: set[str],
    plan_types: Mapping[str, str],
    prerequisites: Mapping[str, list[str]],
    selection: ElectiveSelection | None,
) -> dict:
    """Analyse the credit shortfall of one student below the minimum.

    Asks nothing of the database: a report can name thousands of students, so the
    caller reads everything once for all of them. ``on_the_plan`` is the list with
    each elective under the name of its slot, ``total_credits`` its hours.
    ``plan_types`` and ``prerequisites`` are those of the programme's plan,
    ``selection`` holds its elective publications for the term and the student's
    side (``_published_electives``).
    """
    # All courses in this student's programme plan
    plan_courses = set(plan_types)

    # Courses remaining: not passed, not studying, not recommended
    remaining = plan_courses - passed - studying - {*recommendations, *on_the_plan}

    # Student credit hours for hour-based prerequisites like "80(HOURS)"
    import re

    _hour_pattern = re.compile(r"^(\d+)\s*\(?\s*HOURS?\s*\)?$", re.IGNORECASE)
    student_earned = student.total_earned_credits or 0
    student_current = student.current_registered_credits or 0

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
            prereqs = prerequisites.get(code, [])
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

    return {
        "student_id": student.student_id,
        "program": program,
        "recommended_credits": total_credits,
        "recommended_courses": recommendations,
        "blocked_courses": blocked,
        "recoverable_courses": recoverable,
        "graduation_status": graduation_status,
        "remaining_courses": remaining_courses,
        "studying_courses": studying_courses,
        "gpa": student.gpa,
        "earned_credits": student.total_earned_credits,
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
    students: dict[int, Student] = {}
    student_program_map: dict[int, str] = {}

    for prog in programs:
        prog_students = Student.objects.filter(student_id__in=student_ids, program=prog)
        prog_sids = [student.student_id for student in prog_students]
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
            for student in prog_students:
                students[student.student_id] = student
                student_program_map[student.student_id] = prog

    credit_map, own_credit_maps = _build_credit_maps(programs)
    plan_types = _get_plan_types(programs)
    prerequisites = _get_prerequisites(programs)
    selections = {prog: _published_electives(prog, year, semester) for prog in programs}

    # The hours of every list. The plan knows an elective by its slot.
    on_the_plan: dict[int, list[str]] = {}
    total_credits: dict[int, int] = {}
    for sid, prog in student_program_map.items():
        slot_of = trace.slot_of.get(sid, {})
        on_the_plan[sid] = [slot_of.get(c, c) for c in all_recs.get(sid, [])]
        total_credits[sid] = sum(own_credit_maps[prog].get(c, 3) for c in on_the_plan[sid])
    student_courses = _get_student_courses(
        [sid for sid, credits in total_credits.items() if credits < min_credits]
    )
    for prog in programs:
        of_the_plan = {
            sid: courses
            for sid, courses in student_courses.items()
            if student_program_map[sid] == prog
        }
        for sid, rows in elective_rows_taken_now(prog, of_the_plan).items():
            student_courses[sid][1].update(rows)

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

        if total_credits[sid] < min_credits:
            passed, studying = student_courses[sid]
            result = analyse_student_shortfall(
                student=students[sid],
                program=prog,
                recommendations=all_recs.get(sid, []),
                on_the_plan=on_the_plan[sid],
                total_credits=total_credits[sid],
                passed=passed,
                studying=studying,
                plan_types=plan_types[prog],
                prerequisites=prerequisites[prog],
                selection=selections[prog].get(cohort_of_student_section(students[sid].section)),
            )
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
