"""Remove rows whose student is no longer on the roster. Dry-run unless --apply."""

from __future__ import annotations

from typing import Any

from django.core.management.base import BaseCommand
from django.db import transaction

from core.services.student_scenario_rows import LOOSE_STUDENT_TABLES, leftover_rows


class Command(BaseCommand):
    help = (
        "Delete rows of scenarios and of needed courses whose student is not on the roster. "
        "Dry-run unless --apply."
    )

    def add_arguments(self, parser: Any) -> None:
        parser.add_argument(
            "--apply",
            action="store_true",
            help="Actually delete. Without it, only report what would go.",
        )

    def handle(self, *args: Any, **options: Any) -> None:
        apply = options["apply"]
        with transaction.atomic():
            for name in LOOSE_STUDENT_TABLES:
                rows = leftover_rows(name)
                students = rows.values("student_id").distinct().count()
                count = rows.delete()[0] if apply else rows.count()
                verb = "Deleted" if apply else "Would delete"
                self.stdout.write(f"{verb} {count} {name} row(s) of {students} student(s).")
        if not apply:
            self.stdout.write("DRY RUN: re-run with --apply to delete.")
