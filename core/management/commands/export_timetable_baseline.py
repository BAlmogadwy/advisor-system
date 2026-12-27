from __future__ import annotations

import hashlib
from argparse import ArgumentParser
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from django.core.management.base import BaseCommand, CommandError

from core.services import real_sections
from core.services.delta_files import (
    DeltaFileError,
    read_only_view,
    refuse_protected_destinations,
    write_file_with_sidecar,
)
from core.services.timetable_baseline import build_timetable_baseline
from core.services.timetable_delta import canonical_json_bytes, state_counts


class Command(BaseCommand):
    help = (
        "Write down the sections, programmes, meetings and registrations that THIS database has "
        "for ONE term, for export_timetable_delta. Read-only. The file holds student numbers and "
        "the sections of each, no names: keep it out of Git and delete it after the import."
    )

    def add_arguments(self, parser: ArgumentParser) -> None:
        parser.add_argument("--year", required=True, help="Academic year of the term, as 1448.")
        parser.add_argument("--term", required=True, choices=("1", "2", "3"), help="The term.")
        parser.add_argument("--output", required=True, help="Destination baseline JSON path.")
        parser.add_argument(
            "--force",
            action="store_true",
            help="Atomically replace an existing baseline and its SHA-256 sidecar.",
        )

    def handle(self, *args: Any, **options: Any) -> None:
        output_path = Path(str(options["output"])).expanduser().resolve()
        exported_at = datetime.now(UTC).isoformat().replace("+00:00", "Z")
        try:
            term = real_sections.chosen(
                f"{options['year']}/{options['term']}", real_sections.running()
            )
            refuse_protected_destinations(output_path, protected=[])
            with read_only_view():
                document = build_timetable_baseline(term, exported_at_utc=exported_at)
            payload = canonical_json_bytes(document) + b"\n"
            digest = hashlib.sha256(payload).hexdigest()
            sidecar = write_file_with_sidecar(
                output_path,
                payload,
                digest,
                force=bool(options["force"]),
                label="timetable baseline",
            )
        except (ValueError, DeltaFileError) as exc:
            raise CommandError(str(exc)) from exc
        counts = state_counts(document["state"])
        students = {link["student_id"] for link in document["state"]["student_term_sections"]}
        self.stdout.write(
            self.style.SUCCESS(
                f"Exported the baseline of term {term} to {output_path} (sha256={digest})."
            )
        )
        self.stdout.write(f"SHA-256 sidecar: {sidecar}")
        self.stdout.write(
            f"Term {term} here: {counts['sections']} section(s), {counts['meetings']} meeting(s), "
            f"{counts['student_term_sections']} registration(s) of {len(students)} student(s)."
        )
        self.stdout.write(
            "The file holds student numbers: keep it out of Git and delete it after the import."
        )
