from __future__ import annotations

import pytest

from core.models import (
    Course,
    ElectiveCourse,
    ProgrammeRequirement,
    Student,
    StudentCourse,
    StudentTermSection,
    TermSection,
    TimetableScenario,
)
from core.services.academic_settings import save_defaults
from core.services.elective_resolver import (
    _get_timetable_courses,
    resolve_elective_placeholders,
)
from tests.electives_support import map_elective

pytestmark = pytest.mark.django_db


def _section(course_key: str, section: str, *, year: str = "1448", term: str = "1") -> TermSection:
    return TermSection.objects.create(
        academic_year=year,
        term=term,
        course_code=course_key[:2],
        course_number=course_key[2:],
        course_key=course_key,
        course_name=course_key,
        section=section,
    )


def test_timetable_courses_uses_only_the_verified_snapshot_of_the_running_term() -> None:
    """What is studied now is the running term's. The next one's registrations arrive while the
    exams of this one are being held, and they are not it."""
    student_id = 990_303
    save_defaults(1448, 2, 1448, 1)
    previous = _section("OLD101", "M1", year="1447", term="2")
    current_a = _section("NEW201", "M1")
    current_b = _section("NEW202", "M2")
    following = _section("NEXT301", "M1", term="2")
    StudentTermSection.objects.create(
        student_id=student_id,
        academic_year="1448",
        term="2",
        term_section=following,
        source="scraper_timetable",
    )

    StudentTermSection.objects.create(
        student_id=student_id,
        academic_year="1447",
        term="2",
        term_section=previous,
        source="scraper_timetable",
    )
    StudentTermSection.objects.create(
        student_id=student_id,
        academic_year="1448",
        term="1",
        term_section=current_a,
        source="scraper_timetable",
    )
    StudentTermSection.objects.create(
        student_id=student_id,
        academic_year="1448",
        term="1",
        term_section=current_b,
        source="scraper_timetable",
    )

    planned = _section("PLAN301", "M3", year="1449")
    StudentTermSection.objects.create(
        student_id=student_id,
        academic_year="1449",
        term="1",
        term_section=planned,
        source="planner",
    )
    scenario = TimetableScenario.objects.create(
        academic_year="1450",
        term="1",
        name="Future scenario",
    )
    scenario_section = TermSection.objects.create(
        scenario=scenario,
        course_code="SC",
        course_number="401",
        course_key="SC401",
        course_name="Scenario-only course",
        section="M4",
    )
    StudentTermSection.objects.create(
        student_id=student_id,
        academic_year="1450",
        term="1",
        term_section=scenario_section,
        source="scraper_timetable",
    )

    assert _get_timetable_courses(student_id) == {"NEW201", "NEW202"}
    assert _get_timetable_courses(
        student_id,
        academic_year="1448",
        term="1",
    ) == {"NEW201", "NEW202"}
    assert _get_timetable_courses(student_id, academic_year="1448", term="2") == {"NEXT301"}


def test_timetable_courses_is_empty_after_current_snapshot_is_cleared() -> None:
    assert _get_timetable_courses(990_304) == set()


def test_unmapped_training_course_does_not_fulfil_elective_placeholders() -> None:
    student_id = 990_305
    Student.objects.create(
        student_id=student_id,
        registration_no=str(student_id),
        name="Summer trainee",
        program="AI",
        section="M",
    )
    for code in ("AI1", "GSE1"):
        Course.objects.create(course_code=code, department=code.rstrip("1"))
        ProgrammeRequirement.objects.create(
            program="AI",
            course_code=code,
            programme_term=8,
            credit_hours=3,
        )
        StudentCourse.objects.create(
            student_id=student_id,
            course=Course.objects.get(course_code=code),
            status="studying",
            mark=49 if code == "GSE1" else None,
        )

    training = Course.objects.create(
        course_code="AI490",
        department="AI",
        description="Field Training",
        credit_hours=2,
    )
    StudentCourse.objects.create(
        student_id=student_id,
        course=training,
        status="studying",
    )
    training_section = _section("AI490", "M1", year="1447", term="3")
    StudentTermSection.objects.create(
        student_id=student_id,
        academic_year="1447",
        term="3",
        term_section=training_section,
        source="scraper_timetable",
    )

    preview = resolve_elective_placeholders(
        "AI",
        student_ids=[student_id],
        student_snapshots={student_id: ("1447", "3")},
        dry_run=True,
    )

    assert preview["reconciled_count"] == 2
    assert set(
        StudentCourse.objects.filter(student_id=student_id).values_list("status", flat=True)
    ) == {"studying"}

    result = resolve_elective_placeholders(
        "AI",
        student_ids=[student_id],
        student_snapshots={student_id: ("1447", "3")},
    )

    assert result["total_updates"] == 0
    assert result["reconciled_count"] == 2
    statuses = dict(
        StudentCourse.objects.filter(
            student_id=student_id,
            course__course_code__in={"AI1", "GSE1"},
        ).values_list("course__course_code", "status")
    )
    assert statuses == {"AI1": "not_taken", "GSE1": "failed"}


def test_exact_term_mapping_resolves_versioned_programme_placeholder() -> None:
    student_id = 990_306
    Student.objects.create(
        student_id=student_id,
        registration_no=str(student_id),
        name="Mapped elective",
        program="CS2",
        section="M",
    )
    placeholder = Course.objects.create(course_code="CS1", department="CS")
    ProgrammeRequirement.objects.create(
        program="CS2",
        course_code="CS1",
        programme_term=7,
        credit_hours=3,
    )
    StudentCourse.objects.create(
        student_id=student_id,
        course=placeholder,
        status="not_taken",
    )
    elective = ElectiveCourse.objects.create(
        course_code="CS403",
        course_name="Mapped CS Elective",
        programme="CS",
        credit_hours=3,
    )
    map_elective(
        academic_year="1448",
        term=1,
        programme="CS",
        placeholder_code="CS1",
        elective=elective,
    )
    actual = Course.objects.create(course_code="CS403", department="CS")
    StudentCourse.objects.create(
        student_id=student_id,
        course=actual,
        status="studying",
    )
    actual_section = _section("CS403", "M2")
    StudentTermSection.objects.create(
        student_id=student_id,
        academic_year="1448",
        term="1",
        term_section=actual_section,
        source="scraper_timetable",
    )

    result = resolve_elective_placeholders(
        "CS2",
        student_ids=[student_id],
        student_snapshots={student_id: ("1448", "1")},
    )

    assert result["updates"] == [
        {
            "student_id": student_id,
            "placeholder": "CS1",
            "placeholder_type": "program_elective",
            "term": 7,
            "resolved_with": "CS403",
        }
    ]
    assert (
        StudentCourse.objects.get(
            student_id=student_id,
            course__course_code="CS1",
        ).status
        == "studying"
    )


def _taking(student_id: int, side: str, course: str) -> None:
    """A student of CS2 whose CS1 is open, registered in that course this term."""
    Student.objects.create(
        student_id=student_id, registration_no=str(student_id), program="CS2", section=side
    )
    for code, status in (("CS1", "not_taken"), (course, "studying")):
        StudentCourse.objects.create(
            student_id=student_id,
            course=Course.objects.get_or_create(course_code=code)[0],
            status=status,
        )
    StudentTermSection.objects.create(
        student_id=student_id,
        academic_year="1448",
        term="1",
        term_section=_section(course, f"{side or 'X'}{student_id % 10}"),
        source="scraper_timetable",
    )


def _row_of(student_id: int) -> str:
    return StudentCourse.objects.get(student_id=student_id, course__course_code="CS1").status


def test_a_course_stands_for_the_row_it_has_on_the_list_of_the_students_own_side() -> None:
    """Each side has its own course for CS1. The other side's is a course like any other."""
    ProgrammeRequirement.objects.create(
        program="CS2", course_code="CS1", programme_term=7, credit_hours=3
    )
    for side, code in (("M", "CS403"), ("F", "CS404")):
        elective = ElectiveCourse.objects.create(course_code=code, programme="CS", credit_hours=3)
        map_elective(
            sides=side,
            academic_year="1448",
            term=1,
            programme="CS",
            placeholder_code="CS1",
            elective=elective,
        )
    taken = {
        990_311: ("M", "CS403"),
        990_312: ("M", "CS404"),
        990_313: ("F", "CS403"),
        990_314: ("F", "CS404"),
        990_315: ("", "CS403"),
    }
    for student_id, (side, course) in taken.items():
        _taking(student_id, side, course)

    resolve_elective_placeholders("CS2")

    marked = {student_id for student_id in taken if _row_of(student_id) == "studying"}
    assert marked == {990_311, 990_314}


@pytest.mark.parametrize("typed", ["F", ""], ids=["only the women's", "neither"])
def test_a_mark_stays_while_only_the_other_side_has_its_list(typed: str) -> None:
    """The men's list is still to be typed, so nothing can be said against the mark of a man.
    Where no side has a list nobody named a course for the row, and the mark goes, as always."""
    ProgrammeRequirement.objects.create(
        program="CS2", course_code="CS1", programme_term=7, credit_hours=3
    )
    _taking(990_321, "M", "CS403")
    StudentCourse.objects.filter(course__course_code="CS1").update(status="studying")
    if typed:
        map_elective(
            sides=typed,
            academic_year="1448",
            term=1,
            programme="CS",
            placeholder_code="CS1",
            elective=ElectiveCourse.objects.create(course_code="CS404", programme="CS"),
        )

    resolve_elective_placeholders("CS2")

    assert _row_of(990_321) == ("studying" if typed else "not_taken")


def test_a_course_that_is_over_stands_for_no_row() -> None:
    """The next term is planned and the results come: CS1 has one, and CS403 is no longer
    studied, though the portal keeps it in the week."""
    student_id = 990_308
    save_defaults(1448, 2, 1448, 1)
    Student.objects.create(
        student_id=student_id,
        registration_no=str(student_id),
        name="Elective with a result",
        program="CS2",
        section="M",
    )
    elective = ElectiveCourse.objects.create(
        course_code="CS403", course_name="CS403", programme="CS", credit_hours=3
    )
    for row, term in (("CS1", 7), ("CS2", 8)):
        ProgrammeRequirement.objects.create(
            program="CS2", course_code=row, programme_term=term, credit_hours=3
        )
        map_elective(
            academic_year="1448",
            term=1,
            programme="CS",
            placeholder_code=row,
            elective=elective,
        )
    for code, status, grade, mark in (
        ("CS1", "failed", "F", 30),
        ("CS2", "not_taken", "", None),
        ("CS403", "not_taken", "", None),
    ):
        StudentCourse.objects.create(
            student_id=student_id,
            course=Course.objects.create(course_code=code, department="CS"),
            status=status,
            grade=grade,
            mark=mark,
        )
    StudentTermSection.objects.create(
        student_id=student_id,
        academic_year="1448",
        term="1",
        term_section=_section("CS403", "M2"),
        source="scraper_timetable",
    )

    def rows() -> dict[str, str]:
        return dict(
            StudentCourse.objects.filter(student_id=student_id).values_list(
                "course__course_code", "status"
            )
        )

    before = rows()
    assert resolve_elective_placeholders("CS2", student_ids=[student_id])["total_updates"] == 0
    assert rows() == before

    # While it is studied it stands for the row that is due first.
    StudentCourse.objects.filter(course__course_code="CS403").update(status="studying")
    assert resolve_elective_placeholders("CS2", student_ids=[student_id])["total_updates"] == 1
    assert rows() == {**before, "CS1": "studying", "CS403": "studying"}


def test_without_a_named_snapshot_the_next_term_does_not_undo_what_is_being_studied() -> None:
    """The next term's electives are not mapped yet when its first registrations arrive."""
    student_id = 990_307
    save_defaults(1448, 2, 1448, 1)
    Student.objects.create(
        student_id=student_id,
        registration_no=str(student_id),
        name="Two terms on file",
        program="CS2",
        section="M",
    )
    placeholder = Course.objects.create(course_code="CS1", department="CS")
    ProgrammeRequirement.objects.create(
        program="CS2", course_code="CS1", programme_term=7, credit_hours=3
    )
    StudentCourse.objects.create(student_id=student_id, course=placeholder, status="studying")
    map_elective(
        academic_year="1448",
        term=1,
        programme="CS",
        placeholder_code="CS1",
        elective=ElectiveCourse.objects.create(
            course_code="CS403", course_name="CS403", programme="CS", credit_hours=3
        ),
    )
    for number, term in (("CS403", 1), ("CS404", 2)):
        StudentTermSection.objects.create(
            student_id=student_id,
            academic_year="1448",
            term=str(term),
            term_section=_section(number, "M2", term=str(term)),
            source="scraper_timetable",
        )

    result = resolve_elective_placeholders("CS2", student_ids=[student_id])

    # CS403 of the running term stands behind the row: it stays what is being studied.
    assert (result["total_updates"], result["reconciled_count"]) == (0, 0)
    assert StudentCourse.objects.get(student_id=student_id).status == "studying"
