"""Who is a REGULAR student of a timetable scenario (owner, 2026-12-15).

A student is regular when they take every course of their own plan term that is
timetabled in the scenario and that they have not already passed:

* their own term is the scenario's ``primary_term`` for them (the plan term most
  of their requested courses belong to, a chosen elective counting at the term of
  the slot it fills);
* a plan course counts only when the scenario has a section of it, so elective
  placeholders and courses with no section (the graduation project) never do;
* a course they have passed (an exempt grade or a transfer is stored as passed)
  is not asked of them, so a student ahead of their plan stays regular;
* nor is an elective row that a course of the running term is taken for
  (``elective_rows_taken``): no recommender asks for it any more;
* an extra course from another term does not make anyone irregular.

Courses are compared by their bare code, as the agreed counts were (live
scenario 61: Term 8 31 of 101, Term 10 65 of 74). A programme's plan names each
code once and a student's requests come from their own plan, so a code that two
programmes use for different courses (CS112) cannot mix their plans up here.

This is NOT the cross-term "visitor" of ``TIMETABLE_GAP_REGULAR_STUDENTS_ONLY``
(``StudentProfile.is_visitor``): a student whose chosen elective sits in another
term's slot is cross-term there and regular here. Read by the regular-first re-seating
(``timetable_regular_first``), by the counting of each department's sections
(``section_home_plan``, ``section_home_report``), by the planner of whole weeks
(``timetable_group_week_candidates``), each only under its switch, and by the student
groups that the Excel and the boards show.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Collection, Iterable, Mapping

from core.models import ProgrammeRequirement, StudentCourse, TermSection
from core.services.elective_row_filling import is_elective_row
from core.services.elective_rows_taken import elective_rows_taken_now
from core.services.student_helpers import normalize_code
from core.services.timetable_demand import StudentCourseDemand


def _code(value: object) -> str:
    """The bare course code, normalised: ``"cs 114::Name"`` -> ``"CS114"``."""
    return normalize_code(str(value or "").split("::", 1)[0])


def regular_student_ids(
    scenario_id: int,
    demand_rows: Iterable[StudentCourseDemand],
    programs: Mapping[int, str],
    *,
    offered: Collection[str] | None = None,
) -> set[int]:
    """The ids of the scenario's regular students (see the module docstring).

    ``demand_rows`` are the scenario's demand rows (``load_scenario_course_demands``);
    ``programs`` maps each student id to their programme (``Student.program``). A
    student with no own term, or whose programme has no plan courses at that term,
    cannot be shown to take their term and is not regular.

    ``offered``: the courses that get sections, for whoever counts the sections before
    there are any; without it, those the scenario has a section of.
    """
    own_term: dict[int, int] = {}
    requested: dict[int, set[str]] = defaultdict(set)
    for row in demand_rows:
        student_id = int(row.student_id)
        requested[student_id].add(_code(row.course_code or row.course_key))
        if row.primary_term is not None:
            own_term.setdefault(student_id, int(row.primary_term))
    if not own_term:
        return set()

    student_programs = {sid: str(programs.get(sid) or "") for sid in own_term}
    plan: dict[tuple[str, int], set[str]] = defaultdict(set)
    elective_rows: dict[str, set[str]] = defaultdict(set)
    for program, code, term, kind in ProgrammeRequirement.objects.filter(
        program__in={p for p in student_programs.values() if p},
        programme_term__isnull=False,
    ).values_list("program", "course_code", "programme_term", "type"):
        plan[(program, int(term))].add(_code(code))
        if is_elective_row(kind):
            elective_rows[program].add(_code(code))
    if offered is None:
        offered = set(
            TermSection.objects.filter(scenario_id=scenario_id).values_list(
                "course_code", flat=True
            )
        )
    timetabled = {_code(code) for code in offered}
    passed: dict[int, set[str]] = defaultdict(set)
    studying: dict[int, set[str]] = defaultdict(set)
    record: dict[str, dict[int, set[str]]] = {
        StudentCourse.Status.PASSED: passed,
        StudentCourse.Status.STUDYING: studying,
    }
    for student_id, code, status in StudentCourse.objects.filter(
        student_id__in=list(own_term), status__in=list(record)
    ).values_list("student_id", "course__course_code", "status"):
        record[status][int(student_id)].add(_code(code))

    regular: set[int] = set()
    only_electives: dict[str, dict[int, set[str]]] = defaultdict(dict)
    for student_id, term in own_term.items():
        program = student_programs[student_id]
        own = plan.get((program, term))
        if not own:
            continue
        missing = (own & timetabled) - passed[student_id] - requested[student_id]
        if not missing:
            regular.add(student_id)
        elif missing <= elective_rows[program]:
            only_electives[program][student_id] = missing
    for program, students in only_electives.items():
        taken = elective_rows_taken_now(
            program, {sid: (passed[sid], studying[sid]) for sid in students}
        )
        regular |= {sid for sid, missing in students.items() if missing <= {*taken.get(sid, ())}}
    return regular
