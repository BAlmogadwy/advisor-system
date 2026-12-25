"""Run every clean-up of the project, each on its own.

One that fails does not stop the others; the exit code is 1 when any of them failed.
"""

from __future__ import annotations

import logging
from io import StringIO
from typing import Any

from django.core.management import call_command
from django.core.management.base import BaseCommand, CommandError

logger = logging.getLogger(__name__)

#: Each command with what makes it delete rather than report.
STEPS: tuple[tuple[str, ...], ...] = (
    ("purge_planner_drafts", "--apply"),
    ("purge_student_login_otps", "--apply"),
    ("purge_rate_limit_buckets",),
    ("purge_telegram_tokens", "--apply"),
    ("clearsessions",),
)


class Command(BaseCommand):
    help = "Run every clean-up: expired drafts, sign-in codes, limits, tokens and sessions."

    def handle(self, *args: Any, **options: Any) -> None:
        failed: list[str] = []
        for name, *arguments in STEPS:
            output = StringIO()
            try:
                call_command(name, *arguments, stdout=output, no_color=True)
            except Exception as exc:
                logger.exception("nightly_cleanup: %s failed", name)
                failed.append(name)
                self.stdout.write(f"{name}: FAILED ({type(exc).__name__})")
            else:
                self.stdout.write(f"{name}: {' '.join(output.getvalue().split()) or 'done'}")
        if failed:
            raise CommandError(f"Clean-up failed: {', '.join(failed)}")
