"""The tables that hold a student number with no database link to the student, and are of no use
without them: those of a scenario, and the courses that students say they need.

Nothing removes their rows when a student is deleted, so whoever deletes students does.
"""

from typing import Any

from django.db.models import Model, QuerySet

from core.models import (
    BoardStudentLink,
    CourseNeed,
    ScenarioStudentCourseRequest,
    ScenarioStudentMap,
    Student,
)

#: By the name each count is reported under.
LOOSE_STUDENT_TABLES: dict[str, type[Model]] = {
    "scenario_course_requests": ScenarioStudentCourseRequest,
    "scenario_student_maps": ScenarioStudentMap,
    "board_student_links": BoardStudentLink,
    "course_needs": CourseNeed,
}


def delete_rows_of_students(student_ids: list[int]) -> dict[str, int]:
    return {
        name: model._default_manager.filter(student_id__in=student_ids).delete()[0]
        for name, model in LOOSE_STUDENT_TABLES.items()
    }


def leftover_rows(name: str) -> QuerySet[Any]:
    """The rows of one table whose student is not on the roster."""
    model = LOOSE_STUDENT_TABLES[name]
    return model._default_manager.exclude(student_id__in=Student.objects.values("student_id"))
