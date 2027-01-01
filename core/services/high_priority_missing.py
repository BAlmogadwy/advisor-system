from collections import defaultdict
from dataclasses import asdict
from io import BytesIO
from typing import Any

from core.models import Prerequisite, Student, StudentCourse
from core.services import course_priority, real_sections
from core.services.credit_policy import REGULATORY_MAX_CREDITS
from core.services.elective_slots import courses_open_to_student
from core.services.elective_validation import ElectiveMappingError, ElectiveSelection
from core.services.eligibility import evaluate_prerequisites
from core.services.graduation_gain import GraduationGain, graduation_gains
from core.services.mapped_electives import mapped_electives
from core.services.planner_builder import meetings_complete
from core.services.policy import StudentFilter, students_of_advisor
from core.services.recommender import (
    calculate_real_student_term,
    get_all_department_courses,
)
from core.services.reporting import counts_as_demand
from core.services.section_programmes import filter_sections_for_program
from core.services.student_helpers import (
    is_elective_slot,
    normalize_code,
)
from core.services.student_plan import current_courses_will_be_done
from core.services.student_sections import (
    cohort_of_student_section,
    gender_section_filter,
    section_course_key,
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


def _codes_with_an_open_section(program: str, side: str, year: int, term: int) -> set[str]:
    """The courses with a section these students may take in that term, as their planner says.

    For their programme and their side, not closed by the registrar, and with a day and a
    time for every class. Nothing for a student whose side is not known.
    """
    if not side:
        return set()
    sections = (
        filter_sections_for_program(real_sections.of_term(year, term), program)
        .filter(gender_section_filter(side))
        .prefetch_related("meetings")
    )
    return {
        section_course_key(section).partition("::")[0]
        for section in sections
        if meetings_complete([(m.day, m.start_time, m.end_time) for m in section.meetings.all()])
    }


def _electives_with_an_open_section(
    program: str, side: str, year: int, term: int, open_codes: set[str]
) -> dict[str, list[dict[str, Any]]]:
    """Elective of the plan -> the courses mapped to it for that side and term that are open.

    Every elective of the plan is here. The mapping alone says what it can be (the owner,
    2026-12-26): not a section that is filed under the plan's own code, such as AI1.
    """
    try:
        selection = ElectiveSelection(program, str(year), term, side=side)
    except ElectiveMappingError:
        return {}
    return {
        slot: [row for row in selection.resolve(slot)[1] if row["course_code"] in open_codes]
        for slot, rows in selection.requirements.items()
        if any(is_elective_slot(row["type"]) for row in rows)
    }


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
    leave_out_who_left: bool = False,
    other_only_if_sooner: bool = False,
) -> dict[str, Any]:
    """Students who miss a high-priority course that is due.

    ``advisor_id`` keeps the report to one advisor's students.

    ``leave_out_who_left`` leaves out those who will not come back, by the same rule as
    planning (``counts_as_demand``): students on leave and visitors stay. The report's own
    screen and its Excel file ask for it. The advisors' portfolio does not: it lists every
    student of the advisor, and works out their risk from the same courses.

    The row of an elective of the plan names in ``electives`` the courses mapped to it in the
    term asked about that the student has neither passed nor is taking. It has none where
    nothing is left or mapped, and is then shown by its own code.

    ``other_only_if_sooner`` keeps, of the courses of the other parity, those that have an
    open section for the student and bring graduation forward if added to the timetable
    they have (each row then says by how many terms). An elective of the plan is open
    through the courses mapped to it in that term, and its row names the open ones alone. It is
    a question about a term whose sections are on file: the caller asks it for the running
    one and the one being planned. The courses of this parity stay as they are.
    """
    # What is being studied now is done when a later term starts, and opens courses for it.
    later = current_courses_will_be_done(str(year), str(semester))
    students = _get_all_filtered_students(section, program, join_year_prefixes, advisor_id)
    program_cache: dict[str, dict[str, Any]] = {}
    forecast_cache: dict[object, object] = {}
    #: Of each programme and side.
    open_sections: dict[tuple[str, str], tuple[set[str], dict[str, list[dict[str, Any]]]]] = {}
    electives_named: dict[tuple[str, str], dict[str, list[dict[str, Any]]]] = {}
    per_student_grouped: dict[int, dict[str, Any]] = {}

    # Batch-load student programs AND credits (1 query instead of N). The
    # credits feed the hour-gate half of the prerequisite check; taking them
    # here keeps that check free of per-course queries.
    _student_programs: dict[int, str] = {}
    _student_credits: dict[int, tuple[int, int]] = {}
    _student_sides: dict[int, str] = {}
    for sid_val, prog_val, earned_val, reg_val, status, section_val in Student.objects.filter(
        student_id__in=students
    ).values_list(
        "student_id",
        "program",
        "total_earned_credits",
        "current_registered_credits",
        "status",
        "section",
    ):
        if leave_out_who_left and not counts_as_demand(status):
            continue
        if prog_val:
            _student_programs[sid_val] = prog_val
        _student_credits[sid_val] = (earned_val or 0, reg_val or 0)
        _student_sides[sid_val] = cohort_of_student_section(section_val)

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

        # Equal scores go by code: `universe` is a set, whose order changes from one
        # start of the program to the next.
        candidates.sort(key=lambda x: (-x[1], x[0]))
        in_this: list[tuple[str, float]] = []
        other: list[tuple[str, float]] = []
        for c, s in candidates:
            if _matches_term_parity(term_map.get(c), term_parity):
                in_this.append((c, s))
            else:
                other.append((c, s))

        gains: dict[str, GraduationGain] = {}
        choices: dict[str, list[str]] = {}
        group = (student_program, _student_sides[sid])
        if other_only_if_sooner and other:
            if group not in open_sections:
                codes = _codes_with_an_open_section(*group, year, semester)
                open_sections[group] = (
                    codes,
                    _electives_with_an_open_section(*group, year, semester, codes),
                )
            open_codes, electives = open_sections[group]
            earned, registered = _student_credits[sid]
            # The running term's timetable takes only what passed courses open, whatever the
            # report's eligibility mode counts.
            choices = {
                c: courses_open_to_student(
                    electives[c],
                    passed_n,
                    studying_n,
                    strict_passed_only=not later,
                    earned_credits=earned,
                    registered_credits=registered,
                )
                for c, _s in other
                if c in electives
            }
            open_now = [
                c
                for c, _s in other
                if (choices[c] if c in choices else c in open_codes)
                and _is_eligible(c, prereqs_map, passed_n, studying_n, later, (earned, registered))
            ]
            gains = graduation_gains(sid, year, semester, open_now, query_cache=forecast_cache)
            other = [(c, s) for c, s in other if c in gains]

        ordered = (in_this + other)[:top_k_per_student]
        in_this_ordered = [x for x in ordered if x in in_this]
        other_ordered = [x for x in ordered if x in other]
        if group not in electives_named:
            electives_named[group] = mapped_electives(
                student_program, year, semester, side=group[1]
            )
        mapped = electives_named[group]
        choices = {
            **{
                c: [
                    option["course_code"]
                    for option in mapped[c]
                    if option["course_code"] not in passed_n | studying_n
                ]
                for c, _s in ordered
                if c in mapped
            },
            **choices,
        }

        if in_this_ordered or other_ordered:
            per_student_grouped[int(sid)] = {
                "program": student_program,
                "in_this": in_this_ordered,
                "other": other_ordered,
                "gains": gains,
                "choices": choices,
            }

    items = []
    for sid in sorted(per_student_grouped.keys()):
        grouped_row = per_student_grouped[sid]
        gains, choices = grouped_row["gains"], grouped_row["choices"]
        in_this_rows = [
            {
                "course_code": c,
                "score": float(s),
                **({"electives": choices[c]} if choices.get(c) else {}),
            }
            for c, s in grouped_row.get("in_this", [])
        ]
        other_rows = [
            {
                "course_code": c,
                "score": float(s),
                **(asdict(gains[c]) if c in gains else {}),
                **({"electives": choices[c]} if choices.get(c) else {}),
            }
            for c, s in grouped_row.get("other", [])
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
            "missing_other": "sooner" if other_only_if_sooner else "all",
            "most_hours": REGULATORY_MAX_CREDITS,
        },
        "items": items,
    }


def _course_text(row: dict[str, Any]) -> str:
    """The course, or for an elective of the plan the courses to choose from."""
    return "/".join(row.get("electives") or [row["course_code"]])


def _scored_text(row: dict[str, Any]) -> str:
    slot = f" elective {row['course_code']}" if row.get("electives") else ""
    return f"{_course_text(row)}({row['score']:.2f}){slot}"


def _gain_text(row: dict[str, Any]) -> str:
    terms = row["terms_sooner"]
    slot = f" (elective {row['course_code']})" if row.get("electives") else ""
    text = f"{_course_text(row)}{slot}: {terms} term{'' if terms == 1 else 's'} sooner"
    return f"{text}, in place of another course" if row["needs_swap"] else text


def export_missing_high_priority_xlsx(**kwargs: Any) -> BytesIO:
    """The report as an XLSX workbook, in memory.

    Never a file: two people exporting at the same time each get their own. A report of
    the courses that bring graduation forward has one more column, saying by how much.
    """
    report = run_missing_high_priority_report(**kwargs)

    try:
        from openpyxl import Workbook  # type: ignore
    except Exception as exc:
        raise RuntimeError("openpyxl is required for XLSX export") from exc

    wb = Workbook()
    ws = wb.active
    ws.title = "Flagged Students"
    sooner = report["params"]["missing_other"] == "sooner"
    ws.append(
        ["student_id", "program", "missing_this_parity", "missing_other", "missing_total"]
        + (["graduation"] if sooner else [])
    )
    for item in report.get("items", []):
        ws.append(
            [
                item.get("student_id"),
                item.get("program"),
                ";".join(map(_scored_text, item.get("missing_this_parity", []))),
                ";".join(map(_scored_text, item.get("missing_other", []))),
                item.get("missing_total"),
            ]
            + ([";".join(map(_gain_text, item["missing_other"]))] if sooner else [])
        )
    out = BytesIO()
    wb.save(out)
    out.seek(0)
    return out
