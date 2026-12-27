"""Two sites in one test database, for the tests of the file that carries a term's timetables.

What is on file is the live site. What a change makes of it is the local copy: that is read, and
the change is taken back, so that the file goes to the live site as it was.
"""

from __future__ import annotations

import sqlite3
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from django.db import connection, transaction

from core.models import (
    Student,
    StudentTermSection,
    TermSection,
    TermSectionMeeting,
    TermSectionProgram,
)
from core.services.academic_settings import save_defaults
from core.services.real_sections import Term
from core.services.student_delta import database_migration_metadata
from core.services.timetable_baseline import (
    build_timetable_baseline,
    capture_current_timetable_state,
    current_student_roster,
    load_timetable_baseline,
)
from core.services.timetable_delta import (
    REGISTRAR_SOURCE,
    CapturedTimetableState,
    build_timetable_delta,
    canonical_json_bytes,
)
from core.services.timetable_delta_import import import_timetable_delta_artifact

FIRST, SECOND = Term("1448", "1"), Term("1448", "2")
WRITTEN_AT = "2026-12-27T00:00:00Z"


def in_state(name: str) -> None:
    """A: 1448/1 runs and is planned. B: it still runs, and 1448/2 is planned. C: 1448/2 runs."""
    planned, running = {"A": (1, 1), "B": (2, 1), "C": (2, 2)}[name]
    save_defaults(1448, planned, 1448, running)


def section(term: Term, course: str, label: str, *times: str, **more: Any) -> TermSection:
    """``section(SECOND, "AI 101", "M1", "SUN 09:00 10:00 R1", ...)``: a class of one term."""
    code, number = course.split()
    values = {"source_tag": "scraper_timetable", "course_name": f"{code}{number}", **more}
    made = TermSection.objects.create(
        academic_year=term.year,
        term=term.term,
        course_code=code,
        course_number=number,
        course_key=f"{code}{number}",
        section=label,
        **values,
    )
    meet(made, *times)
    return made


def meet(at: TermSection, *times: str) -> None:
    for day, start, end, *room in (one.split() for one in times):
        TermSectionMeeting.objects.create(
            term_section=at, day=day, start_time=start, end_time=end, room="".join(room)
        )


def for_programmes(at: TermSection, source: str, *programmes: str) -> None:
    for one in programmes:
        TermSectionProgram.objects.create(term_section=at, program=one, assignment_source=source)


def student(student_id: int, program: str = "AI", section: str = "M") -> Student:
    return Student.objects.create(
        student_id=student_id, program=program, section=section, status="active"
    )


def register(who: Student, *sections: TermSection, source: str = REGISTRAR_SOURCE) -> None:
    for at in sections:
        StudentTermSection.objects.create(
            student_id=who.student_id,
            academic_year=at.academic_year,
            term=at.term,
            term_section=at,
            source=source,
        )


def leave(who: Student, *sections: TermSection) -> None:
    StudentTermSection.objects.filter(
        student_id=who.student_id, term_section__in=sections, source=REGISTRAR_SOURCE
    ).delete()


def rows_of(term: Term) -> dict[str, list[dict[str, Any]]]:
    """Every column of every row of one term, to see that nobody has touched it."""
    own = TermSection.objects.filter(scenario=None, academic_year=term.year, term=term.term)
    inside = {"term_section__in": own}
    links = StudentTermSection.objects.filter(academic_year=term.year, term=term.term)
    return {
        "sections": list(own.order_by("id").values()),
        "programmes": list(TermSectionProgram.objects.filter(**inside).order_by("id").values()),
        "meetings": list(TermSectionMeeting.objects.filter(**inside).order_by("id").values()),
        "links": list(links.order_by("id").values()),
    }


@dataclass(frozen=True)
class File:
    """A file on its way to the live site."""

    path: Path
    document: dict[str, Any]

    def dry_run(self) -> dict[str, Any]:
        return import_timetable_delta_artifact(self.path)

    def apply(self) -> dict[str, Any]:
        """As the runbook has it: a dry run, and what it says is named again."""
        said = self.dry_run()
        return import_timetable_delta_artifact(
            self.path,
            apply=True,
            expected_artifact_sha256=said["artifact_sha256"],
            expected_base_state_sha256=said["base_state_sha256"],
            expected_operations=said["operations"],
        )


def frozen(path: Path) -> Path:
    """A copy of the whole database in a file, as the export reads one. SQLite, and a test that
    is not inside a transaction (``django_db(transaction=True)``)."""
    connection.ensure_connection()
    with sqlite3.connect(path) as copy:
        connection.connection.backup(copy)
    copy.close()
    return path


def write(path: Path, document: dict[str, Any]) -> Path:
    path.write_bytes(canonical_json_bytes(document) + b"\n")
    return path


def file_for(folder: Path, term: Term, change: Callable[[], object]) -> File:
    """The file that brings the live site to what ``change`` makes of it."""
    baseline = write(
        folder / "baseline.json", build_timetable_baseline(term, exported_at_utc=WRITTEN_AT)
    )
    with transaction.atomic():
        change()
        copy = CapturedTimetableState(
            fingerprint={"sha256": "0" * 64, "size_bytes": 1, "modified_at_utc": WRITTEN_AT},
            migrations=database_migration_metadata(),
            state=capture_current_timetable_state(term),
            student_roster=current_student_roster(),
        )
        transaction.set_rollback(True)
    document = build_timetable_delta(load_timetable_baseline(baseline), copy)
    return File(write(folder / "delta.json", document), document)
