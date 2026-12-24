"""The scenario tables that hold a student number with no database link to the student.

Nothing removes their rows when a student is deleted, so whoever deletes students does.
"""

from django.db.models import QuerySet

from core.models import (
    BoardStudentLink,
    ScenarioStudentCourseRequest,
    ScenarioStudentMap,
    Student,
)

#: By the name each count is reported under.
SCENARIO_STUDENT_TABLES = {
    "scenario_course_requests": ScenarioStudentCourseRequest,
    "scenario_student_maps": ScenarioStudentMap,
    "board_student_links": BoardStudentLink,
}


def delete_rows_of_students(student_ids: list[int]) -> dict[str, int]:
    return {
        name: model.objects.filter(student_id__in=student_ids).delete()[0]
        for name, model in SCENARIO_STUDENT_TABLES.items()
    }


def leftover_rows(name: str) -> QuerySet:
    """The rows of one table whose student is not on the roster."""
    model = SCENARIO_STUDENT_TABLES[name]
    return model.objects.exclude(student_id__in=Student.objects.values("student_id"))
