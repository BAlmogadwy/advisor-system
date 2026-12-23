"""A planner that loses ownership must leave the next editor's timetable intact."""

import pytest
from django.db import connection
from django.utils import timezone

from core.models import DeliveryBoard, PlannerJob, SectionPlacement, TermSection, TimetableScenario
from core.services.planner_job_runner import (
    cancel_planner_job,
    run_planner_job,
    submit_planner_job,
)


@pytest.mark.django_db
@pytest.mark.parametrize("cancel", [False, True])
@pytest.mark.parametrize(
    "result", [{"placements": 1}, {"error": "solver error after losing ownership"}]
)
def test_reconciled_worker_cannot_publish_over_later_manual_edit(monkeypatch, cancel, result):
    scenario = TimetableScenario.objects.create(academic_year="1448", term="1", name="Long run")
    board = DeliveryBoard.objects.create(scenario=scenario, label="AI")
    section = TermSection.objects.create(
        scenario=scenario,
        course_key="AI111",
        course_code="AI111",
        course_number="AI111",
        section="S1",
    )
    placement = SectionPlacement.objects.create(
        board=board,
        term_section=section,
        day="SUN",
        start_time="09:00",
        end_time="10:15",
        room="BEFORE",
    )
    job_id = submit_planner_job(scenario_id=scenario.id, mode=PlannerJob.MODE_OPTIMISE_CURRENT)

    def long_pipeline(*args, **kwargs):
        SectionPlacement.objects.filter(pk=placement.pk).update(room="SOLVER")
        if cancel:
            assert cancel_planner_job(job_id)
        # Simulate an external reconciliation/ownership-loss decision. The old
        # in-process solver is still finishing, but it no longer owns the job.
        PlannerJob.objects.filter(pk=job_id).update(
            status=PlannerJob.STATUS_FAILED,
            error_message="External ownership lost",
            finished_at=timezone.now(),
        )
        # Manual writes are now allowed because there is no queued/running job.
        # They reach the saved table, which the solver's private copy shadows here.
        schema = "public" if connection.vendor == "postgresql" else "main"
        with connection.cursor() as cursor:
            cursor.execute(
                f"UPDATE {schema}.section_placements SET room = %s WHERE id = %s",
                ["MANUAL AFTER FAILED", placement.pk],
            )
        return result

    monkeypatch.setattr("core.services.timetable_autoplace.auto_place_scenario", long_pipeline)
    run_planner_job(job_id)
    placement.refresh_from_db()
    assert placement.room == "MANUAL AFTER FAILED", (
        "A terminal reconciled job no longer owns the scenario"
    )
    job = PlannerJob.objects.get(pk=job_id)
    assert job.status == PlannerJob.STATUS_FAILED
    assert job.error_message == "External ownership lost"
