from collections import Counter
from collections.abc import Collection, Iterable, Mapping

from core.models import ProgrammeRequirement
from core.services.credit_policy import RECOMMENDED_MAX_CREDITS
from core.services.elective_rows_taken import elective_rows_taken_now
from core.services.eligibility import (
    evaluate_prerequisites,
    hour_gate,
    split_hour_prereqs,
)
from core.services.student_helpers import (
    get_program_prerequisites,
    get_student_passed_and_studying,
    get_student_program,
    normalize_code,
)

# This is the ADVISORY cap the recommender fills up to — not the university's limit,
# which is higher. See core/services/credit_policy.py for why the two must stay apart.
# Re-exported under the old name so existing callers keep working.
MAX_CREDITS = RECOMMENDED_MAX_CREDITS


def recommended_credit_limit(semester: int) -> int:
    """The credit hours a recommendation may fill in this term.

    Our own advisory cap, or the term's ceiling where that is lower: the summer
    term. Semester 0 means no term has been chosen yet, so only the cap applies.
    """
    # Imported when asked: the planner's drafts read this module.
    from core.services.planner_drafts import credit_ceiling

    return min(MAX_CREDITS, credit_ceiling(semester)) if semester else MAX_CREDITS


def calculate_real_student_term(
    student_id: int | str,
    current_academic_year: int,
    current_semester: int,
) -> int:
    """Return completed main-term offset at the supplied calendar term.

    The value is zero based: for a student entering in 1445, 1448/1 returns 6.
    Adding one therefore gives programme level 7 for that same calendar term.
    The public name is retained because other services already import it.
    """
    join_year_hijri = int(str(student_id)[:2]) + 1400
    years_difference = current_academic_year - join_year_hijri
    terms_so_far = years_difference * 2 + current_semester - 1
    return terms_so_far


def get_all_department_courses(program: str) -> list[dict]:
    rows = (
        ProgrammeRequirement.objects.filter(
            program=program,
        )
        .order_by("programme_term")
        .values_list("course_code", "programme_term", "credit_hours")
    )
    return [{"code": normalize_code(r[0]), "term": r[1], "credits": r[2]} for r in rows]


def count_unlocks(prereqs_by_course: Mapping[str, Iterable[str]]) -> Counter[str]:
    """How many courses of a plan ask for each code as a prerequisite.

    Whole codes only: the elective slot ``CS1`` is not the course ``CS111``, and a
    slot must never be ranked by the courses whose codes start like its own. Both
    recommenders rank with this one count (``recommender_batch`` too).
    """
    unlocks: Counter[str] = Counter()
    for prerequisites in prereqs_by_course.values():
        unlocks.update(set(prerequisites))
    return unlocks


def _next_term_candidates(
    student_id: int | str,
    current_academic_year: int,
    current_semester: int,
    program: str,
    passed: set,
    studying: set,
    effective_credits: int | None = None,
    prerequisite_map: dict[str, list[str]] | None = None,
    all_courses: list[dict] | None = None,
    strict_passed_only: bool = False,
    taken_rows: Collection[str] = (),
) -> list[dict]:
    """Courses the student may take in the coming term, ranked, BEFORE the credit cap.

    A candidate is not already passed/studying, has its prerequisites satisfied, sits
    on the coming term's odd/even parity, and is not a future-term course (due now or
    overdue). Nor is it one of ``taken_rows``, the elective rows that a course of the
    running term is taken for (``elective_rows_taken``). This is the single definition
    of "registrable this term" — shared by the recommendation list and by the
    eligible-count shown to students.
    """
    programme_courses = (
        all_courses if all_courses is not None else get_all_department_courses(program)
    )

    completed_main_terms = calculate_real_student_term(
        student_id, current_academic_year, current_semester
    )
    target_programme_term = completed_main_terms + 1
    target_term_parity = target_programme_term % 2

    # Batch-load all prerequisite_course_code values for this program (1 query
    # instead of N).  Used to compute unlock counts without per-candidate
    # queries.
    prereqs_by_course = (
        prerequisite_map if prerequisite_map is not None else get_program_prerequisites(program)
    )
    unlocks = count_unlocks(prereqs_by_course)

    # Resolved ONCE per request. The gate is a property of the student, not of
    # the candidate course, so calling hour_gate() inside prereqs_ok re-queried
    # the same two credit columns for every hour-gated course considered.
    _effective = effective_credits
    if _effective is None and any(split_hour_prereqs(v)[1] for v in prereqs_by_course.values()):
        _effective = int(
            hour_gate(student_id, 0, strict_passed_only=strict_passed_only)["effective"]
        )

    def prereqs_ok(course_code: str) -> bool:
        return evaluate_prerequisites(
            prereqs_by_course.get(course_code, []),
            passed if isinstance(passed, set) else set(passed),
            studying if isinstance(studying, set) else set(studying),
            strict_passed_only=strict_passed_only,
            earned_credits=int(_effective or 0),
            registered_credits=0,
        ).met

    def is_gs_course(course_code: str) -> bool:
        return normalize_code(course_code).startswith("GS")

    candidates: list[dict] = []
    for c in programme_courses:
        code = c["code"]
        if code in passed or code in studying or code in taken_rows:
            continue
        if not prereqs_ok(code):
            continue
        if c["term"] % 2 != target_term_parity:
            continue
        if c["term"] > target_programme_term:
            continue

        is_past = c["term"] < target_programme_term
        cc = dict(c)
        cc["_unlock"] = unlocks[code]
        cc["_past_rank"] = 0 if is_past else 1
        cc["_gs_rank"] = 1 if is_gs_course(code) else 0
        candidates.append(cc)

    candidates.sort(
        key=lambda x: (-x["_unlock"], x["_past_rank"], x["term"], x["_gs_rank"], x["code"])
    )
    return candidates


def _select_within_credit_cap(
    candidates: list[dict], max_credits: int, leave_out: Collection[str] = ()
) -> list[str]:
    recommendations: list[str] = []
    total_credits = 0
    for course in candidates:
        if course["code"] in leave_out:
            continue
        credits = int(course.get("credits") or 0)
        if total_credits + credits <= max_credits:
            recommendations.append(course["code"])
            total_credits += credits
    return recommendations


def recommend_next_courses_for_state(
    student_id: int | str,
    current_academic_year: int,
    current_semester: int,
    *,
    passed: set[str],
    studying: set[str] | None = None,
    effective_credits: int | None = None,
    max_credits: int = MAX_CREDITS,
    program: str | None = None,
    prerequisite_map: dict[str, list[str]] | None = None,
    all_courses: list[dict] | None = None,
) -> list[str]:
    """Run the normal recommender against an in-memory academic state.

    This is used for read-only scenarios such as graduation forecasting. It never
    writes simulated passes to ``StudentCourse`` and deliberately leaves elective
    placeholders unresolved instead of inventing a concrete elective selection.

    The state is all it goes by. For a later term the forecast, its only caller, has the
    elective rows being taken among ``passed`` (``student_graduation.record_by_then``). For
    the running term it plans as if nothing were registered: what is studied is listed then,
    and so are these rows.
    """
    program_name = program or get_student_program(student_id)
    if not program_name:
        return []
    passed_n = {normalize_code(code) for code in passed if normalize_code(code)}
    studying_n = {normalize_code(code) for code in (studying or set()) if normalize_code(code)}
    candidates = _next_term_candidates(
        student_id,
        current_academic_year,
        current_semester,
        program_name,
        passed_n,
        studying_n,
        effective_credits,
        prerequisite_map,
        all_courses,
    )
    return _select_within_credit_cap(candidates, max(0, int(max_credits)))


def _rows_taken_now(
    student_id: int | str, program: str, passed: set[str], studying: set[str]
) -> Collection[str]:
    """The elective rows of the plan that the student takes a course for in the running term."""
    sid = int(student_id)
    return elective_rows_taken_now(program, {sid: (passed, studying)}).get(sid, {})


def eligible_next_term_courses(
    student_id: int | str, current_academic_year: int, current_semester: int
) -> list[str]:
    """Codes the student may register in for the coming term (no credit-load cap).

    Same rule as the recommendation list, minus the MAX_CREDITS trim — so it answers
    "what am I allowed to take this term", not "what should I take".
    """
    program = get_student_program(student_id)
    if not program:
        return []
    passed, studying = get_student_passed_and_studying(student_id)
    return [
        c["code"]
        for c in _next_term_candidates(
            student_id,
            current_academic_year,
            current_semester,
            program,
            passed,
            studying,
            taken_rows=_rows_taken_now(student_id, program, passed, studying),
        )
    ]


def recommend_next_courses(
    student_id: int | str,
    current_academic_year: int,
    current_semester: int,
    *,
    resolve_electives: bool = True,
    strict_passed_only: bool = False,
) -> list[str]:
    """Return the student's credit-capped recommendation list.

    ``strict_passed_only`` is opt-in at the shared-service boundary for backward
    compatibility with existing non-screen callers.  Request handlers that expose
    the Student Recommender choose their own explicit default and always pass this
    flag.  In strict mode, only passed courses satisfy course prerequisites and only
    earned credits satisfy hour gates; courses already being studied remain excluded
    from the candidate list in both modes, and so does an elective row of the plan that
    one of them is taken for (CS486 for "Program Elective II").

    With ``resolve_electives`` every elective slot becomes a course this student can
    take, and a slot that cannot leaves its hours to the next course in line.
    Without it the list keeps the plan's slots by name.
    """
    program = get_student_program(student_id)
    if not program:
        return []

    passed, studying = get_student_passed_and_studying(student_id)
    candidates = _next_term_candidates(
        student_id,
        current_academic_year,
        current_semester,
        program,
        passed,
        studying,
        strict_passed_only=strict_passed_only,
        taken_rows=_rows_taken_now(student_id, program, passed, studying),
    )

    limit = recommended_credit_limit(current_semester)
    recommended_codes = _select_within_credit_cap(candidates, limit)
    if not resolve_electives:
        return recommended_codes

    from core.services.reporting import resolve_elective_recommendations

    resolved = resolve_elective_recommendations(
        {int(student_id): recommended_codes},
        year=current_academic_year,
        semester=current_semester,
        program=program,
        strict_passed_only=strict_passed_only,
        recommend_again=lambda student_ids, leave_out: {
            sid: _select_within_credit_cap(candidates, limit, leave_out[sid]) for sid in student_ids
        },
    )
    return resolved.get(int(student_id), recommended_codes)
