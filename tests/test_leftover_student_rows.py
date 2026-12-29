"""Deleting students takes their scenario rows and the courses they said they need with them, and
the command removes rows that are left without a student."""

from io import StringIO

import pytest
from django.core.management import call_command
from django.utils import timezone

from core.models import (
    BoardStudentLink,
    CourseNeed,
    DeliveryBoard,
    ScenarioStudentCourseRequest,
    ScenarioStudentMap,
    Student,
    TimetableScenario,
)
from core.services.db_admin_ops import delete_students

pytestmark = pytest.mark.django_db

TABLES = (ScenarioStudentCourseRequest, ScenarioStudentMap, BoardStudentLink, CourseNeed)


def _rows_for(*student_ids: int) -> None:
    scenario = TimetableScenario.objects.create(name="s", academic_year="1448", term="1")
    board = DeliveryBoard.objects.create(scenario=scenario, label="B1", nominal_term=1)
    for student_id in student_ids:
        for code in ("CS111", "CS112"):
            ScenarioStudentCourseRequest.objects.create(
                scenario=scenario, student_id=student_id, course_code=code, course_key=code
            )
        ScenarioStudentMap.objects.create(scenario=scenario, student_id=student_id, primary_term=1)
        BoardStudentLink.objects.create(board=board, student_id=student_id)
        CourseNeed.objects.create(
            student_id=student_id,
            academic_year="1448",
            term="1",
            course_code="CS111",
            said_at=timezone.now(),
        )


def _students_in_each_table() -> list[set[int]]:
    return [set(model.objects.values_list("student_id", flat=True)) for model in TABLES]


def test_deleting_students_takes_their_scenario_rows(monkeypatch) -> None:
    monkeypatch.setattr("core.services.db_admin_ops.create_backup_snapshot", lambda: {})
    Student.objects.create(student_id=1, name="Goes", program="AI")
    Student.objects.create(student_id=2, name="Stays", program="CS")
    _rows_for(1, 2)

    answer = delete_students(program="AI")

    assert answer["deleted_scenario_course_requests"] == 2
    assert answer["deleted_scenario_student_maps"] == 1
    assert answer["deleted_board_student_links"] == 1
    assert answer["deleted_course_needs"] == 1
    assert _students_in_each_table() == [{2}] * 4


def test_the_command_reports_first_and_deletes_only_with_apply() -> None:
    Student.objects.create(student_id=2, name="Stays", program="CS")
    _rows_for(1, 2, 3)

    out = StringIO()
    call_command("purge_leftover_student_rows", stdout=out)
    assert "Would delete 4 scenario_course_requests row(s) of 2 student(s)." in out.getvalue()
    assert "Would delete 2 board_student_links row(s) of 2 student(s)." in out.getvalue()
    assert "Would delete 2 course_needs row(s) of 2 student(s)." in out.getvalue()
    assert _students_in_each_table() == [{1, 2, 3}] * 4

    out = StringIO()
    call_command("purge_leftover_student_rows", "--apply", stdout=out)
    assert "Deleted 2 scenario_student_maps row(s) of 2 student(s)." in out.getvalue()
    assert _students_in_each_table() == [{2}] * 4
