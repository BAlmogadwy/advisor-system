from __future__ import annotations

import hashlib
from argparse import ArgumentParser
from pathlib import Path
from typing import Any

from django.core.management.base import BaseCommand, CommandError

from core.services.delta_files import (
    DeltaFileError,
    configured_live_sqlite_path,
    refuse_protected_destinations,
    write_file_with_sidecar,
)
from core.services.student_delta import (
    StudentDeltaError,
    build_student_delta,
    canonical_bytes,
    capture_sqlite_target,
    load_student_baseline,
)
from core.services.timetable_delta import TimetableDeltaError, same_file, validate_frozen_snapshot


class Command(BaseCommand):
    help = (
        "Compare a FROZEN SQLite copy of the local database with a production student "
        "baseline and write every new or changed in-scope student, complete, as a "
        "restricted delta. Never reads or writes the live database."
    )

    def add_arguments(self, parser: ArgumentParser) -> None:
        parser.add_argument("baseline", help="Baseline JSON written by export_student_baseline.")
        parser.add_argument("target", help="Frozen SQLite copy of the local database.")
        parser.add_argument("output", help="Destination delta JSON path.")
        parser.add_argument(
            "--force",
            action="store_true",
            help="Atomically replace an existing delta and its SHA-256 sidecar.",
        )

    def handle(self, *args: Any, **options: Any) -> None:
        output_path = Path(str(options["output"])).expanduser().resolve()
        baseline_path = Path(str(options["baseline"])).expanduser().resolve()
        try:
            target_path = validate_frozen_snapshot(Path(str(options["target"])))
            live_database = configured_live_sqlite_path()
            if (
                live_database is not None
                and live_database.exists()
                and same_file(target_path, live_database)
            ):
                raise StudentDeltaError(
                    "Export from a separate frozen SQLite copy, not the live local database."
                )
            refuse_protected_destinations(output_path, protected=[baseline_path, target_path])
            baseline = load_student_baseline(baseline_path)
            target = capture_sqlite_target(target_path)
            artifact = build_student_delta(baseline, target)
            payload = canonical_bytes(artifact) + b"\n"
            digest = hashlib.sha256(payload).hexdigest()
            sidecar = write_file_with_sidecar(
                output_path,
                payload,
                digest,
                force=bool(options["force"]),
                label="student delta",
            )
        except (StudentDeltaError, DeltaFileError, TimetableDeltaError) as exc:
            raise CommandError(str(exc)) from exc
        summary = artifact["summary"]
        self.stdout.write(
            self.style.SUCCESS(f"Exported a student delta to {output_path} (sha256={digest}).")
        )
        self.stdout.write(f"SHA-256 sidecar: {sidecar}")
        self.stdout.write(
            "Students: "
            + ", ".join(f"{key}={summary[key]}" for key in sorted(summary))
            + f"; courses named={len(artifact['courses'])}; advisors named="
            + str(len(artifact["advisors"]))
        )
        self.stdout.write(
            "The file holds student records: keep it out of Git and delete it after import."
        )
