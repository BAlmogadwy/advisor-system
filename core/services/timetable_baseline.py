"""What the live site has on file for ONE term, written by the live site itself.

``export_timetable_delta`` compares this file with a frozen copy of the local database, and the
importer takes what comes out only while the term is still exactly as this file says. Both read
the term with the one function here, so nothing can differ but the database.

The file holds student numbers and the sections each student is in; no names.
"""

from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Any

from django.db import connection

from core.models import Student, TermSectionMeeting, TermSectionProgram
from core.services import real_sections
from core.services.real_sections import Term
from core.services.student_delta import (
    StudentDeltaError,
    database_migration_metadata,
    exact_keys,
    load_canonical_json,
    validate_migrations,
)
from core.services.timetable_delta import (
    CANONICALIZATION_VERSION,
    EXPORTER_VERSION,
    MEETING_FIELDS,
    TimetableBaseline,
    TimetableDeltaError,
    roster_entry,
    state_sha256,
    timetable_state,
)

MAX_BASELINE_BYTES = 16 * 1024 * 1024
_VERSIONS = {
    "schema_version": "academic_timetable_baseline.v2",
    "canonicalization": CANONICALIZATION_VERSION,
    "exporter_version": EXPORTER_VERSION,
}


def capture_current_timetable_state(term: Term) -> dict[str, Any]:
    """The state of the term in this database, as the frozen copy of another one is read."""

    sections = real_sections.of_term(*term)
    return timetable_state(
        term,
        sections=sections.values(
            "id",
            "source_tag",
            "course_name",
            "available_capacity",
            "registered_count",
            "course_code",
            "course_number",
            "course_key",
            "section",
        ),
        programs=TermSectionProgram.objects.filter(term_section__in=sections).values(
            "term_section_id", "program", "assignment_source"
        ),
        meetings=TermSectionMeeting.objects.filter(term_section__in=sections).values(
            "term_section_id", *MEETING_FIELDS
        ),
        links=real_sections.links_of_term(*term).values("term_section_id", "student_id", "source"),
    )


def current_student_roster() -> dict[int, dict[str, str]]:
    return {
        row["student_id"]: roster_entry(row)
        for row in Student.objects.values(
            "student_id", "program", "section", "status", "portal_read_at"
        )
    }


def build_timetable_baseline(term: Term, *, exported_at_utc: str) -> dict[str, Any]:
    state = capture_current_timetable_state(term)
    roster = current_student_roster()
    return {
        **_VERSIONS,
        "exported_at_utc": exported_at_utc,
        "database_vendor": connection.vendor,
        "migrations": database_migration_metadata(),
        "state": state,
        "state_sha256": state_sha256(state),
        "students": [{"student_id": one, **roster[one]} for one in sorted(roster)],
    }


def load_timetable_baseline(path: Path) -> TimetableBaseline:
    try:
        payload, document = load_canonical_json(
            path, max_bytes=MAX_BASELINE_BYTES, label="timetable baseline"
        )
        if {name: document.get(name) for name in _VERSIONS} != _VERSIONS:
            raise TimetableDeltaError(
                "This is no timetable baseline of this version. Write a new one on the live site "
                "with export_timetable_baseline."
            )
        exact_keys(
            document,
            (
                *_VERSIONS,
                "exported_at_utc",
                "database_vendor",
                "migrations",
                "state",
                "state_sha256",
                "students",
            ),
            "The timetable baseline",
        )
        migrations = validate_migrations(document["migrations"], "baseline.migrations")
    except StudentDeltaError as exc:
        raise TimetableDeltaError(str(exc)) from exc
    if state_sha256(document["state"]) != document["state_sha256"]:
        raise TimetableDeltaError("The timetable baseline does not match its own digest.")
    return TimetableBaseline(
        sha256=hashlib.sha256(payload).hexdigest(),
        exported_at_utc=document["exported_at_utc"],
        database_vendor=document["database_vendor"],
        migrations=migrations,
        state=document["state"],
        student_roster={one["student_id"]: roster_entry(one) for one in document["students"]},
    )
