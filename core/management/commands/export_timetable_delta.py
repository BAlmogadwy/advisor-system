from __future__ import annotations

import hashlib
from argparse import ArgumentParser
from pathlib import Path
from typing import Any

from django.core.management.base import BaseCommand, CommandError

from core.services.delta_files import (
    DeltaFileError,
    frozen_copy,
    refuse_protected_destinations,
    write_file_with_sidecar,
)
from core.services.real_sections import Term, as_term
from core.services.timetable_baseline import load_timetable_baseline
from core.services.timetable_delta import (
    LEFT_OUT,
    PROGRAMMES,
    REGISTRAR_SOURCE,
    CapturedTimetableState,
    TimetableDeltaError,
    build_timetable_delta,
    canonical_json_bytes,
    capture_sqlite_timetable_state,
    summary_lines,
)


class Command(BaseCommand):
    help = (
        "Compare ONE term of a FROZEN SQLite copy of the local database with the baseline that "
        "the live site wrote for it (export_timetable_baseline), and write what has to change "
        "online, for import_timetable_delta. Never reads or writes the live database. The file "
        "holds student numbers and the sections of each, no names."
    )

    def add_arguments(self, parser: ArgumentParser) -> None:
        parser.add_argument("--year", required=True, help="Academic year of the term, as 1448.")
        parser.add_argument("--term", required=True, choices=("1", "2", "3"), help="The term.")
        parser.add_argument(
            "--baseline",
            required=True,
            help="Baseline JSON written on the live site by export_timetable_baseline.",
        )
        parser.add_argument(
            "--target", required=True, help="Frozen SQLite copy of the local database."
        )
        parser.add_argument("--output", required=True, help="Destination delta JSON path.")
        parser.add_argument(
            "--left-with-none",
            type=int,
            default=0,
            metavar="NUMBER",
            help="How many students lose every registration of the term that they have online. "
            "Where there are any, the command says how many and stops until you name the number.",
        )
        parser.add_argument(
            "--force",
            action="store_true",
            help="Atomically replace an existing delta and its SHA-256 sidecar.",
        )

    def handle(self, *args: Any, **options: Any) -> None:
        output_path = Path(str(options["output"])).expanduser().resolve()
        baseline_path = Path(str(options["baseline"])).expanduser().resolve()
        try:
            term = as_term(options["year"], options["term"])
            target_path = frozen_copy(Path(str(options["target"])))
            refuse_protected_destinations(output_path, protected=[baseline_path, target_path])
            baseline = load_timetable_baseline(baseline_path)
            target = capture_sqlite_timetable_state(target_path, term)
            artifact = build_timetable_delta(baseline, target)
            self._say(term, artifact, target)
            _refuse_to_empty_weeks_unasked(term, artifact, options["left_with_none"])
            if not any(artifact["expected_operations"].values()):
                raise TimetableDeltaError(
                    f"Nothing to publish: what can be sent of term {term} is online already."
                )
            payload = canonical_json_bytes(artifact) + b"\n"
            digest = hashlib.sha256(payload).hexdigest()
            sidecar = write_file_with_sidecar(
                output_path,
                payload,
                digest,
                force=bool(options["force"]),
                label="timetable delta",
            )
        except (ValueError, DeltaFileError) as exc:
            raise CommandError(str(exc)) from exc
        self.stdout.write(
            self.style.SUCCESS(
                f"Exported the timetable delta of term {term} to {output_path} (sha256={digest})."
            )
        )
        self.stdout.write(f"SHA-256 sidecar: {sidecar}")
        self.stdout.write(
            "The file holds student numbers: keep it out of Git and delete it after the import."
        )

    def _say(self, term: Term, artifact: dict[str, Any], target: CapturedTimetableState) -> None:
        lines = summary_lines(term, artifact["expected_operations"])
        for title, texts, counts in (
            ("Programmes:", PROGRAMMES, artifact["metadata"]["programmes"]),
            ("Left as it is online:", LEFT_OUT, artifact["metadata"]["left_out"]),
        ):
            said = [f"  {counts[name]} {text}" for name, text in texts.items() if counts[name]]
            lines += [title, *said] if said else []
        registered = {
            link["student_id"]
            for link in target.state["student_term_sections"]
            if link["source"] == REGISTRAR_SOURCE
        }
        without = len(target.student_roster.keys() - registered)
        if without:
            lines.append(
                f"{without} of the {len(target.student_roster)} student(s) in the local copy have "
                f"no registration of term {term} there: they have none, or their page of this "
                "term was not read."
            )
        for line in lines:
            self.stdout.write(line)


def _refuse_to_empty_weeks_unasked(term: Term, artifact: dict[str, Any], named: int) -> None:
    """Nobody loses a whole week because their page was not read.

    A read takes away the timetable of a student whose page shows none, and leaves no mark that
    the page was read. So the copy looks the same for a student who dropped everything and for
    one whose page nobody has read for this term.
    """

    count = artifact["expected_operations"]["students_left_with_none"]
    if count == named:
        return
    if not count:
        raise TimetableDeltaError("This file leaves nobody with none: drop --left-with-none.")
    raise TimetableDeltaError(
        f"{count} student(s) have registrations of term {term} online and none in the local copy: "
        "this file would take their whole week away. The copy does not say why. They may have "
        "dropped everything: the portal shows an empty timetable. Or their page of this term was "
        "not read: they were in no run, the portal still showed another term, or the read failed "
        "(data/failed_scrapes.csv has those of the last run). Read their pages again first. If "
        f"the number is right, run this again with --left-with-none {count}."
    )
