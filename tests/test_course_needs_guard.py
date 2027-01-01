"""That a student needs a course is display data: no code that makes a timetable reads it, and to
say it writes to its own table alone. The same rule as for a request
(`test_timetable_request_guard`)."""

from __future__ import annotations

import re
from pathlib import Path

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext

from core.services import course_needs
from tests import student_planner_support as sp
from tests import timetable_request_support as tr
from tests.test_timetable_request_guard import WRITE

ROOT = Path(__file__).resolve().parents[1]
#: Everything that may name them: their own three modules, the student's pages that show them (the
#: page of a course and the list of what they asked for), the sums of the staff, and what clears
#: them away with the students.
READERS = {
    "core/course_detail_views.py",
    "core/management/commands/deployment_cutover.py",
    "core/migrations/0103_course_needs.py",
    # Names it only as the migration before its own.
    "core/migrations/0104_saved_class_times.py",
    "core/models.py",
    # The planner's page and the form about the expected timetable lead to where it is said.
    "core/planner_draft_views.py",
    "core/services/access/routes.py",
    "core/services/course_facts.py",
    "core/services/course_need_page.py",
    "core/services/course_need_sums.py",
    "core/services/course_needs.py",
    "core/services/student_asks.py",
    "core/services/student_scenario_rows.py",
    "core/services/timetable_request_demand.py",
    "core/student_auth_views.py",
    "core/student_timetable_feedback_views.py",
    "core/student_timetable_request_views.py",
    "core/urls.py",
}


def test_no_code_that_makes_a_timetable_knows_what_students_need():
    """A new reader is added here by hand, after asking whether it may be one."""
    named = {
        path.relative_to(ROOT).as_posix()
        for folder in ("core", "scheduler", "config")
        for path in (ROOT / folder).rglob("*.py")
        if re.search(r"CourseNeed|course_need", path.read_text(encoding="utf-8"))
    }
    assert named == READERS


@pytest.mark.django_db
def test_saying_it_writes_to_its_own_table_alone(settings):
    tr.switch_on(settings)
    sp.build_world()
    with CaptureQueriesContext(connection) as seen:
        course_needs.say(sp.SID, "SP213")
        course_needs.take_back(sp.SID, "SP213")
        course_needs.say(sp.SID, "SP213")
    written = [found[1] for query in seen.captured_queries if (found := WRITE.match(query["sql"]))]
    assert len(written) == 3 and set(written) == {"course_needs"}
