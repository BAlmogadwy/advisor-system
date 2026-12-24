from collections import defaultdict
from io import BytesIO
from typing import Any

from core.models import Prerequisite, Student, StudentCourse
from core.services import course_priority
from core.services.eligibility import evaluate_prerequisites
from core.services.policy import StudentFilter, students_of_advisor
from core.services.recommender import (
    calculate_real_student_term,
    get_all_department_courses,
)
from core.services.student_helpers import (
    normalize_code,
)


def _get_all_filtered_students(
    section: str | None,
    program: str | None,
    join_year_prefixes: list[str] | None,
    advisor_id: StudentFilter,
) -> list[int]:
    qs = students_of_advisor(Student.objects.all(), advisor_id)
    if section:
        qs = qs.filter(section=section)
    if program:
        qs = qs.filter(program=program)
    if join_year_prefixes:
        from django.db.models import Q

        parts = Q()
        for p in join_year_prefixes:
            if p and p.isdigit():
                low = int(p) * (10 ** (7 - len(p)))
                high = (int(p) + 1) * (10 ** (7 - len(p)))
                parts |= Q(student_id__gte=low, student_id__lt=high)
        if parts:
            qs = qs.filter(parts)
    return list(qs.values_list("student_id", flat=True))


def _build_unlock_graph_for_program(program: str) -> dict[str, set[str]]:
    """Compatibility wrapper for the canonical programme dependency graph."""

    return course_priority.build_program_dependency_graph(program)


def _single_source_dist(graph: dict[str, set[str]], source: str) -> dict[str, int]:
    """Compatibility wrapper for callers of the former local helper."""

    return course_priority.dependency_distances(graph, source)


def _compute_priority_scores(
    graph: dict[str, set[str]], discount: str = "1_over_d"
) -> dict[str, float]:
    """Compatibility wrapper preserving the report's unrounded float values."""

    return course_priority.compute_downstream_importance_scores(graph, discount=discount)


def _build_course_term_map(program: str) -> dict[str, int | None]:
    rows = get_all_department_courses(program)
    out: dict[str, int | None] = {}
    for r in rows:
        c = normalize_code(r.get("code"))
        t = r.get("term")
        out[c] = int(t) if t is not None else None
    return out


def _matches_term_parity(course_term: int | None, term_parity: int) -> bool:
    if course_term is None:
        return False
    desired_remainder = 1 if term_parity == 0 else 0
    return (course_term % 2) == desired_remainder


def _current_curriculum_term(
    student_id: int,
    current_academic_year: int,
    current_semester: int,
) -> int | None:
    """Return the student's 1-based plan term for a main semester.

    ``calculate_real_student_term`` returns the number of main terms completed
    at the supplied calendar point.  The course plan is 1-based, so the term
    currently due is one greater.  Summer and implausible pre-enrolment dates
    are deliberately not assigned a plan term for this report.
    """

    if current_semester not in {1, 2}:
        return None
    term = (
        calculate_real_student_term(
            student_id,
            current_academic_year,
            current_semester,
        )
        + 1
    )
    return term if term >= 1 else None


def _prereqs_visual_style(course: str, program: str) -> set[str]:
    rows = Prerequisite.objects.filter(
        course_code=course,
        program=program,
    ).values_list("prerequisite_course_code", flat=True)
    out: set[str] = set()
    for cell in rows:
        if cell is None:
            continue
        for p in str(cell).split(","):
            n = normalize_code(p)
            if n:
                out.add(n)
    return out


def _is_eligible(
    course: str,
    prereqs_map: dict[str, set[str]],
    passed: set[str],
    studying: set[str],
    studying_counts_as_passed: bool,
    credits: tuple[int, int] = (0, 0),
) -> bool:
    """Delegates to THE shared prerequisite check.

    This used to be a plain ``prereqs.issubset(satisfied)``, which silently
    treated the curriculum's ``90(HOURS)`` gate as a course code that can never
    be satisfied — so every hour-gated capstone was reported "missing but not
    eligible" no matter how many credits the student had earned. The shared
    helper splits the gate out and evaluates it properly; ``credits`` is passed
    in because this runs over a whole cohort and must not query per course.
    """
    earned, registered = credits
    return evaluate_prerequisites(
        prereqs_map.get(course, set()),
        passed,
        studying,
        strict_passed_only=not studying_counts_as_passed,
        earned_credits=earned,
        registered_credits=registered,
    ).met


def run_missing_high_priority_report(
    year: int,
    semester: int,
    section: str | None,
    program: str | None,
    join_year_prefixes: list[str] | None,
    term_parity: int,
    discount: str,
    min_score: float,
    top_k_per_student: int,
    studying_counts_as_passed: bool,
    advisor_id: StudentFilter = None,
) -> dict[str, Any]:
    """Students who miss a high-priority course that is due.

    ``advisor_id`` keeps the report to one advisor's students.
    """
    students = _get_all_filtered_students(section, program, join_year_prefixes, advisor_id)
    program_cache: dict[str, dict[str, Any]] = {}
    per_student_grouped: dict[int, dict[str, Any]] = {}

    # An advisor may well have nobody in the chosen part of a programme: that is an
    # ordinary answer without rows, which the page shows as such.
    if not students and advisor_id is None:
        return {"count": 0, "results": [], "filters": {}}

    # Batch-load student programs AND credits (1 query instead of N). The
    # credits feed the hour-gate half of the prerequisite check; taking them
    # here keeps that check free of per-course queries.
    _student_programs: dict[int, str] = {}
    _student_credits: dict[int, tuple[int, int]] = {}
    for sid_val, prog_val, earned_val, reg_val in Student.objects.filter(
        student_id__in=students
    ).values_list("student_id", "program", "total_earned_credits", "current_registered_credits"):
        if prog_val:
            _student_programs[sid_val] = prog_val
        _student_credits[sid_val] = (earned_val or 0, reg_val or 0)

    # Batch-load passed/studying (1 query instead of N)
    _sc_rows = list(
        StudentCourse.objects.filter(student_id__in=students)
        .select_related("course")
        .values_list("student_id", "course__course_code", "status")
    )
    _student_passed: dict[int, set[str]] = defaultdict(set)
    _student_studying: dict[int, set[str]] = defaultdict(set)
    for sid_val, code, status in _sc_rows:
        c = normalize_code(code)
        if status == "passed":
            _student_passed[sid_val].add(c)
        elif status == "studying":
            _student_studying[sid_val].add(c)

    for sid in students:
        student_program = _student_programs.get(sid)
        if not student_program:
            continue
        if program and student_program != program:
            continue

        if student_program not in program_cache:
            g = _build_unlock_graph_for_program(student_program)
            scores = _compute_priority_scores(g, discount=discount)
            term_map = _build_course_term_map(student_program)
            universe = set(term_map.keys())
            # Pre-load all prerequisites for this program in one query
            prereqs_map: dict[str, set[str]] = {}
            for row in Prerequisite.objects.filter(
                program=student_program,
            ).values_list("course_code", "prerequisite_course_code"):
                cc = normalize_code(row[0])
                if row[1] is None:
                    continue
                for p in str(row[1]).split(","):
                    pn = normalize_code(p)
                    if pn:
                        prereqs_map.setdefault(cc, set()).add(pn)
            program_cache[student_program] = {
                "scores": scores,
                "term_map": term_map,
                "universe": universe,
                "prereqs_map": prereqs_map,
            }

        scores = program_cache[student_program]["scores"]
        term_map = program_cache[student_program]["term_map"]
        universe = program_cache[student_program]["universe"]
        prereqs_map = program_cache[student_program]["prereqs_map"]

        passed_n = _student_passed.get(sid, set())
        studying_n = _student_studying.get(sid, set())
        current_curriculum_term = _current_curriculum_term(sid, year, semester)
        if current_curriculum_term is None:
            continue

        candidates: list[tuple[str, float]] = []
        for course in universe:
            if course in passed_n or course in studying_n:
                continue
            course_term = term_map.get(course)
            # "Missing" is a due-state, not merely prerequisite readiness.
            # A high-impact course from a later plan term must not flag a
            # student who is fully registered for the term they are in.
            if course_term is None or course_term > current_curriculum_term:
                continue
            score = float(scores.get(course, 0.0))
            if score < min_score:
                continue
            if _is_eligible(
                course,
                prereqs_map,
                passed_n,
                studying_n,
                studying_counts_as_passed,
                _student_credits.get(sid, (0, 0)),
            ):
                candidates.append((course, score))

        candidates.sort(key=lambda x: x[1], reverse=True)
        in_this: list[tuple[str, float]] = []
        other: list[tuple[str, float]] = []
        for c, s in candidates:
            if _matches_term_parity(term_map.get(c), term_parity):
                in_this.append((c, s))
            else:
                other.append((c, s))

        ordered = (in_this + other)[:top_k_per_student]
        in_this_ordered = [x for x in ordered if x in in_this]
        other_ordered = [x for x in ordered if x in other]

        if in_this_ordered or other_ordered:
            per_student_grouped[int(sid)] = {
                "program": student_program,
                "in_this": in_this_ordered,
                "other": other_ordered,
            }

    items = []
    for sid in sorted(per_student_grouped.keys()):
        grouped_row = per_student_grouped[sid]
        in_this_rows = [
            {"course_code": c, "score": float(s)} for c, s in grouped_row.get("in_this", [])
        ]
        other_rows = [
            {"course_code": c, "score": float(s)} for c, s in grouped_row.get("other", [])
        ]
        items.append(
            {
                "student_id": sid,
                "program": grouped_row.get("program", ""),
                "missing_this_parity": in_this_rows,
                "missing_other": other_rows,
                "missing_total": len(in_this_rows) + len(other_rows),
            }
        )

    return {
        "count": len(items),
        "params": {
            "year": year,
            "semester": semester,
            "section": section,
            "program": program,
            "join_year_prefixes": join_year_prefixes or [],
            "term_parity": term_parity,
            "discount": discount,
            "min_score": min_score,
            "top_k_per_student": top_k_per_student,
            "studying_counts_as_passed": studying_counts_as_passed,
        },
        "items": items,
    }


def export_missing_high_priority_xlsx(**kwargs: Any) -> BytesIO:
    """The report as an XLSX workbook, in memory.

    Never a file: two people exporting at the same time each get their own.
    """
    report = run_missing_high_priority_report(**kwargs)

    try:
        from openpyxl import Workbook  # type: ignore
    except Exception as exc:
        raise RuntimeError("openpyxl is required for XLSX export") from exc

    wb = Workbook()
    ws = wb.active
    ws.title = "Flagged Students"
    ws.append(["student_id", "program", "missing_this_parity", "missing_other", "missing_total"])
    for item in report.get("items", []):
        ws.append(
            [
                item.get("student_id"),
                item.get("program"),
                ";".join(
                    f"{x['course_code']}({x['score']:.2f})"
                    for x in item.get("missing_this_parity", [])
                ),
                ";".join(
                    f"{x['course_code']}({x['score']:.2f})" for x in item.get("missing_other", [])
                ),
                item.get("missing_total"),
            ]
        )
    out = BytesIO()
    wb.save(out)
    out.seek(0)
    return out
