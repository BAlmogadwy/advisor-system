"""The caretaker's own SQL, asked of the site's real tables (ops/caretaker.py).

The caretaker is no part of the site and writes its SQL by hand: a renamed table, column or
status would blind it. CI runs this in the PostgreSQL job with ``REQUIRE_POSTGRES_TESTS=1``,
where a skip is a failure.
"""

import os
from datetime import timedelta
from uuid import uuid4

import pytest
from django.db import connection
from django.utils import timezone

from core.models import (
    ExamTimetableJob,
    PlannerJob,
    ProgrammeRequirement,
    RateLimitBucket,
    StudentLoginOTP,
    TimetableRepairJob,
    TimetableScenario,
)
from core.services import caretaker_marks, db_admin_ops, transactional_email
from ops import caretaker

pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def _postgres():
    if connection.vendor == "postgresql":
        return
    if os.environ.get("REQUIRE_POSTGRES_TESTS") == "1":
        pytest.fail("this test needs PostgreSQL")
    pytest.skip("the caretaker speaks PostgreSQL only")


def test_what_the_look_at_the_database_finds(monkeypatch):
    class Here:
        def __init__(self, container, database, wait):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *_):
            pass

        def ask(self, sql):
            assert caretaker.DATABASE_LOOK in sql  # without the BEGIN and COMMIT around it
            with connection.cursor() as cursor:
                cursor.execute(caretaker.DATABASE_LOOK)
                return [[str(value) for value in row] for row in cursor.fetchall()]

    monkeypatch.setattr(caretaker, "Conversation", Here)
    now = timezone.now()

    def ago(**long):
        return now - timedelta(**long)

    assert caretaker.look_at_database() == []

    prefix = transactional_email._BREVO_ATTEMPT_PREFIX
    for number in range(241):
        at = ago(hours=25) if number == 0 else now
        RateLimitBucket.objects.create(key=f"{prefix}{number}", window_start=at)
    RateLimitBucket.objects.create(key="another:1", window_start=now)
    status = StudentLoginOTP.DeliveryStatus
    for how, at in (
        (status.FAILED, now),
        (status.FAILED, now),
        (status.FAILED, ago(minutes=31)),
        (status.ACCEPTED, now),
    ):
        code = StudentLoginOTP.objects.create(
            student_id=1, code_hash="", expires_at=now, delivery_status=how
        )
        StudentLoginOTP.objects.filter(pk=code.pk).update(created_at=at)
    scenario = TimetableScenario.objects.create(name="A scenario")
    planner = {"scenario": scenario, "mode": PlannerJob.MODE_FULL_REBUILD}
    repair = {"scenario": scenario, "kind": TimetableRepairJob.KIND_ANALYSIS}
    exam = {"kind": ExamTimetableJob.KIND_BUILD}
    jobs = {
        "failed today": (PlannerJob, "failed", ago(hours=2), ago(hours=1), planner),
        "failed before": (PlannerJob, "failed", ago(hours=26), ago(hours=25), planner),
        "fine": (PlannerJob, "succeeded", ago(hours=5), ago(hours=1), planner),
        "still young": (PlannerJob, "running", ago(hours=2), None, planner),
        "exam": (ExamTimetableJob, "failed", ago(hours=2), ago(hours=1), exam),
        "stuck": (TimetableRepairJob, "running", ago(hours=4), None, repair),
    }
    ids = {}
    for name, (model, how, began, ended, words) in jobs.items():
        ids[name] = str(uuid4())
        model.objects.create(id=ids[name], status=how, started_at=began, finished_at=ended, **words)

    found = {one.key: one.text for one in caretaker.look_at_database()}
    when = caretaker.said(ago(hours=1))
    assert found == {
        "mails": "240 of the 300 emails of a day are used. After the last one no student gets "
        "a sign-in code until the next day.",
        "codes": "Students cannot sign in: 2 emails with a code could not be sent.",
        f"job A timetable {ids['failed today']}": "A timetable job failed "
        f"(number {ids['failed today'][:8]}, {when}).",
        f"job An exam timetable {ids['exam']}": "An exam timetable job failed "
        f"(number {ids['exam'][:8]}, {when}).",
        f"job A repair {ids['stuck']} runs": "A repair job is still running after more than "
        f"3 hours (number {ids['stuck'][:8]}).",
    }


def test_the_marks_for_the_site():
    first, second = "2026-12-24T23:00:00Z", "2026-12-24T23:05:00Z"
    for watch in (first, second):
        with connection.cursor() as cursor:
            cursor.execute(caretaker.marks_sql({"watch": watch, "backup": first}))
    marks = RateLimitBucket.objects.filter(key__startswith="caretaker:")
    assert {(one.key, one.window_start, one.count) for one in marks} == {
        ("caretaker:watch", caretaker.read(second), 0),
        ("caretaker:backup", caretaker.read(first), 0),
    }


def test_the_site_deletes_nothing_before_the_first_backup():
    ProgrammeRequirement.objects.create(program="AI", course_code="CS112", programme_term=1)
    with pytest.raises(caretaker_marks.BackupMissing):
        db_admin_ops.delete_program_catalog("AI")
    assert ProgrammeRequirement.objects.count() == 1

    with connection.cursor() as cursor:
        cursor.execute(caretaker.marks_sql({"backup": caretaker.written(caretaker.now())}))
    db_admin_ops.delete_program_catalog("AI")
    assert not ProgrammeRequirement.objects.exists()
