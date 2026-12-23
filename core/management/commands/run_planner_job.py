"""Run one queued planner job in this process.

The web service starts this for every timetable job, so that solving and page
requests do not share an interpreter.

Usage::

    python manage.py run_planner_job <job id>
"""

from __future__ import annotations

import os
import uuid

from django.core.management.base import BaseCommand, CommandError

from core.models import PlannerJob
from core.services.planner_job_runner import JOB_TAKEN_EXIT_CODE, _run_seeded_planner_job


class Command(BaseCommand):
    help = "Run one queued planner job in a process of its own."
    requires_system_checks = []  # It must start fast.

    def add_arguments(self, parser) -> None:
        parser.add_argument("job_id", type=uuid.UUID)

    def handle(self, *args, **options) -> None:
        if hasattr(os, "nice"):
            os.nice(10)  # Page requests come first.
        job_id = options["job_id"]
        # Job ids are random, so this also stops a process on the wrong database.
        if not PlannerJob.objects.filter(pk=job_id).exists():
            raise CommandError(f"Planner job {job_id} is not in this database")
        if not _run_seeded_planner_job(job_id):
            raise CommandError(
                f"Another process already has planner job {job_id}",
                returncode=JOB_TAKEN_EXIT_CODE,
            )
