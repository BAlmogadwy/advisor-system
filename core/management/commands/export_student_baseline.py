from __future__ import annotations

import hashlib
from argparse import ArgumentParser
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from django.core.management.base import BaseCommand, CommandError
from django.db import connection, transaction

from core.services.delta_files import (
    DeltaFileError,
    refuse_protected_destinations,
    write_file_with_sidecar,
)
from core.services.student_delta import StudentDeltaError, build_database_baseline, canonical_bytes


class Command(BaseCommand):
    help = (
        "Read every student of THIS database and write one SHA-256 fingerprint per "
        "student, for export_student_delta. Read-only. The file holds student ids and "
        "fingerprints only: no names, grades or advisors."
    )

    def add_arguments(self, parser: ArgumentParser) -> None:
        parser.add_argument("output", help="Destination baseline JSON path.")
        parser.add_argument(
            "--force",
            action="store_true",
            help="Atomically replace an existing baseline and its SHA-256 sidecar.",
        )

    def handle(self, *args: Any, **options: Any) -> None:
        output_path = Path(str(options["output"])).expanduser().resolve()
        exported_at = datetime.now(UTC).isoformat().replace("+00:00", "Z")
        try:
            refuse_protected_destinations(output_path, protected=[])
            with transaction.atomic():
                if connection.vendor == "postgresql":
                    with connection.cursor() as cursor:
                        # One consistent snapshot for every query below; nothing is written.
                        cursor.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
                document = build_database_baseline(exported_at_utc=exported_at)
            payload = canonical_bytes(document) + b"\n"
            digest = hashlib.sha256(payload).hexdigest()
            sidecar = write_file_with_sidecar(
                output_path,
                payload,
                digest,
                force=bool(options["force"]),
                label="student baseline",
            )
        except (StudentDeltaError, DeltaFileError) as exc:
            raise CommandError(str(exc)) from exc
        self.stdout.write(
            self.style.SUCCESS(
                f"Exported a baseline of {document['student_count']} student(s) to "
                f"{output_path} (sha256={digest})."
            )
        )
        self.stdout.write(f"SHA-256 sidecar: {sidecar}")
