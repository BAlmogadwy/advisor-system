"""The elective rows of the plan that the courses of the running term are taken for.

A student registers in CS486 to meet CS2, "Program Elective II". CS486 is in no plan, and the
record calls CS2 "not taken" until the result is posted there. Whoever goes by the record alone
asks the student for CS2 again, in the very term it is being taken and in the next one.

Which course is taken for which row is `elective_row_filling`'s to say, and the courses are those
the graduation forecast counts (`student_graduation.taken_now`): registered in the running term,
with no result yet. `taken_now` reads one student. The recommenders ask for a whole college, so
here the students of a programme are read together; `tests/test_elective_rows_taken.py` holds the
two to one answer.

AN ASSUMPTION, NEVER A RECORD. It says what need not be taken again. It is no reason to call the
row passed: it brings no hours and opens no course. The reading that brings the result of the row
ends the course (`scrape_students._studied_until_its_result`): a failed row is open again then.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Collection, Mapping
from typing import Any

from core.models import ProgrammeRequirement, StudentCourse
from core.services import real_sections
from core.services.elective_row_filling import elective_rows_filled, is_elective_row
from core.services.student_helpers import normalize_code
from core.services.student_sections import courses_taken_now, sides_on_file


def _bare(course: str) -> str:
    """A section may call its course CODE::NAME. The plan and the record know it by the code."""
    return course.partition("::")[0]


def _with_a_result(
    courses: Mapping[int, Collection[str]], studied: Mapping[int, Collection[str]]
) -> dict[int, set[str]]:
    """The codes the record no longer calls studied, for the students registered in such a course.

    A registration stays on file when its result comes in.
    """
    students = [
        sid for sid, mine in courses.items() if {_bare(one) for one in mine} - {*studied[sid]}
    ]
    ended: dict[int, set[str]] = defaultdict(set)
    if students:
        rows = StudentCourse.objects.filter(student_id__in=students)
        for sid, code in rows.exclude(status__iexact="studying").values_list(
            "student_id", "course__course_code"
        ):
            ended[sid].add(normalize_code(code))
    return ended


def elective_rows_taken_now(
    program: str, record: Mapping[int, tuple[Collection[str], Collection[str]]]
) -> dict[int, dict[str, str]]:
    """Student -> the open elective rows of the plan being taken, each with its course.

    ``record`` names the students, all of ``program``, each with the passed and the studied codes.
    One who takes a course for no such row is not in the answer. The number of questions to the
    database does not grow with the number of students.
    """
    plan: dict[str, dict[str, Any]] = {
        normalize_code(code): {
            "credits": int(hours or 0),
            "term": int(term or 0),
            "type": str(kind or ""),
        }
        for code, term, hours, kind in ProgrammeRequirement.objects.filter(program=program)
        .order_by("programme_term", "course_code")
        .values_list("course_code", "programme_term", "credit_hours", "type")
    }
    if not record or not any(is_elective_row(row["type"]) for row in plan.values()):
        return {}

    running = real_sections.running()
    studied = {sid: codes for sid, (_passed, codes) in record.items()}
    sides = sides_on_file(studied)
    courses = {
        sid: mine
        for sid, mine in courses_taken_now(
            program,
            studied,
            running,
            sides=sides,
            plan_hours={code: row["credits"] for code, row in plan.items()},
        ).items()
        # Only a course outside the plan is taken for a row of it.
        if any(_bare(course) not in plan for course in mine)
    }
    ended = _with_a_result(courses, studied)

    read_once: dict[object, object] = {}
    found: dict[int, dict[str, str]] = {}
    for sid, mine in courses.items():
        over = ended.get(sid, ())
        filling = elective_rows_filled(
            program,
            running.year,
            running.term,
            side=sides.get(sid, ""),
            current={course: hours for course, hours in mine.items() if _bare(course) not in over},
            plan_rows=plan,
            passed=set(record[sid][0]),
            query_cache=read_once,
        )
        if filling.filled:
            found[sid] = {one.row_code: _bare(one.course_code) for one in filling.filled}
    return found
