from __future__ import annotations

import json
from argparse import ArgumentParser
from typing import Any

from django.core.management.base import BaseCommand, CommandError

from core.services.delta_files import DeltaFileError
from core.services.student_delta import StudentDeltaError
from core.services.student_delta_import import (
    EXPECTED_OPERATION_KEYS,
    import_student_delta_artifact,
)


def _parse_expected_counts(values: list[str]) -> dict[str, int]:
    result: dict[str, int] = {}
    for raw in values:
        key, separator, value = str(raw).partition("=")
        if not separator or key not in EXPECTED_OPERATION_KEYS:
            raise CommandError(
                "--expect-count must use a supported KEY=COUNT; supported keys: "
                + ", ".join(EXPECTED_OPERATION_KEYS)
            )
        if key in result:
            raise CommandError(f"Duplicate --expect-count for {key}.")
        try:
            count = int(value)
        except ValueError as exc:
            raise CommandError(f"Expected count for {key} must be an integer.") from exc
        if count < 0:
            raise CommandError(f"Expected count for {key} cannot be negative.")
        result[key] = count
    return result


class Command(BaseCommand):
    help = (
        "Dry-run or atomically apply a SHA-pinned student delta. Dry-run is the default; "
        "the output holds counts only."
    )

    def add_arguments(self, parser: ArgumentParser) -> None:
        parser.add_argument("artifact", help="Path to the student delta JSON artifact.")
        parser.add_argument(
            "--apply",
            action="store_true",
            help="Apply the validated delta; without this flag no rows are changed.",
        )
        parser.add_argument(
            "--expect-sha256", default=None, help="Exact artifact SHA-256; required with --apply."
        )
        parser.add_argument(
            "--expect-base-state-sha256",
            default=None,
            help="Exact base-state digest printed by the dry-run; required with --apply.",
        )
        parser.add_argument(
            "--expect-count",
            action="append",
            default=[],
            metavar="KEY=COUNT",
            help="Expected count; repeat once for every key the dry-run prints (all required).",
        )

    def handle(self, *args: Any, **options: Any) -> None:
        expected_counts = _parse_expected_counts(list(options["expect_count"]))
        try:
            summary = import_student_delta_artifact(
                options["artifact"],
                apply=bool(options["apply"]),
                expected_artifact_sha256=options["expect_sha256"],
                expected_base_state_sha256=options["expect_base_state_sha256"],
                expected_operations=expected_counts or None,
            )
        except (StudentDeltaError, DeltaFileError) as exc:
            raise CommandError(str(exc)) from exc
        serialized = json.dumps(summary, ensure_ascii=True, sort_keys=True)
        if options["apply"]:
            self.stdout.write(self.style.SUCCESS(serialized))
        elif summary["mode"] == "already_applied":
            self.stdout.write(serialized)
            self.stdout.write(
                "TARGET ALREADY PRESENT: every touched student already matches the delta; "
                "zero writes."
            )
        else:
            self.stdout.write(serialized)
            self.stdout.write(
                "DRY RUN ONLY: re-run with --apply, --expect-sha256, "
                "--expect-base-state-sha256 and every --expect-count KEY=COUNT shown above."
            )
