"""The department behind the tests of the page "Term setup": AI, and AI2, a later version of it.

Its students and what they are recommended are invented.
"""

from __future__ import annotations

from collections.abc import Iterable

import pytest

from core.models import Course, ElectiveCourse, ProgrammeRequirement, StudentCourse
from tests.electives_support import map_elective
from tests.test_section_planning_sizing import _recommend_each, _students

YEAR, TERM = 1448, 1
#: The men and the women of AI, and the men of AI2.
MEN, WOMEN, LATER = (
    range(541000001, 541000041),
    range(541000041, 541000071),
    range(543000001, 543000021),
)


def build(monkeypatch: pytest.MonkeyPatch) -> dict[int, list[str]]:
    """40 men and 30 women of AI, and 20 men of AI2 with half of their courses.

    AI1 and AI3 are electives of both plans. AI1 has AI471 on both lists, AI3 nothing, and
    nobody needs AI5. AI331 has 4 hours, MATH205 is another college's, and AI492 is a project.
    Half of the men of AI have passed what AI472 asks for. Answers what each student is
    recommended.
    """
    Course.objects.create(course_code="MATH205", description="CALCULUS II", is_external=True)
    for program in ("AI", "AI2"):
        in_plan(program, "AI331", hours=4)
        in_plan(program, "MATH205")
        in_plan(program, "AI492")
        for slot in ("AI1", "AI3", "AI5"):
            in_plan(program, slot, kind="Program Elective")
    for code, asks in (("AI471", ""), ("AI472", "AI331"), ("AI473", "AI999"), ("AI474", "")):
        ElectiveCourse.objects.create(
            programme="AI",
            course_code=code,
            course_name=f"{code} NAME",
            credit_hours=3,
            prerequisites_csv=asks,
        )
    on_the_list("AI1", "AI471")
    _students("AI", MEN[0], len(MEN), section="M")
    _students("AI", WOMEN[0], len(WOMEN), section="F")
    _students("AI2", LATER[0], len(LATER), section="M")
    passed("AI331", MEN[:20])
    wants = {sid: ["AI331", "MATH205", "AI1", "AI3", "AI492"] for sid in (*MEN, *WOMEN)}
    wants |= {sid: ["MATH205", "AI1"] for sid in LATER}
    _recommend_each(monkeypatch, wants, builder=True)
    return wants


def beside_other_departments(monkeypatch: pytest.MonkeyPatch, wants: dict[int, list[str]]) -> None:
    """The men of AI need two courses that IS teaches, and 20 men of IS need AI331."""
    in_plan("IS", "AI331", hours=4)
    for code in ("IS201", "IS202"):
        in_plan("AI", code)
    theirs = dict.fromkeys(_students("IS", 545000001, 20, section="M"), ["AI331"])
    ours = {sid: [*codes, "IS201", "IS202"] for sid, codes in wants.items() if sid in MEN}
    _recommend_each(monkeypatch, wants | ours | theirs, builder=True)


def in_plan(program: str, code: str, *, hours: int = 3, kind: str = "Mandatory") -> None:
    ProgrammeRequirement.objects.create(
        program=program,
        course_code=code,
        course_name=f"{code} NAME",
        credit_hours=hours,
        type=kind,
        programme_term=7,
    )


def with_plans(*programs: str) -> None:
    """These programmes have a degree plan too, of one course."""
    for program in programs:
        in_plan(program, "STAT101")


def on_the_list(slot: str, code: str, *, sides: str = "MF") -> None:
    """The elective ``slot`` of AI has the course ``code`` in this term, as if it was saved."""
    map_elective(
        sides=sides,
        academic_year=str(YEAR),
        term=TERM,
        programme="AI",
        placeholder_code=slot,
        elective=ElectiveCourse.objects.get(course_code=code),
    )


def passed(code: str, students: Iterable[int], status: str = "passed") -> None:
    course, _ = Course.objects.get_or_create(course_code=code)
    StudentCourse.objects.bulk_create(
        StudentCourse(student_id=sid, course=course, status=status) for sid in students
    )
