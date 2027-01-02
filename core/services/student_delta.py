"""Student delta: publish locally scraped student records without replacing a database.

Three commands, in order:

1. ``export_student_baseline`` runs where the data is published (production). It
   reads every student and writes one SHA-256 fingerprint per student, and when the
   student was last read from the portal there. The file carries student ids,
   fingerprints and those times only: no names, grades or advisors.
2. ``export_student_delta`` runs on the scraping machine against a FROZEN copy of
   the local database. Every in-scope student whose canonical record differs from
   the baseline fingerprint (or who is absent from it) is written in full, with
   the course rows and advisors those records name. Production reads students from
   the portal too (``/ops/portal-helper/``): one who was read later there is left out.
3. ``import_student_delta`` (``core.services.student_delta_import``) applies it:
   dry-run by default; every touched student must still match its baseline and not
   have been read later in production; the apply is pinned to the artifact SHA, the
   base-state digest and every count.

The canonical record is the scraper-owned part of one student: the ``students``
row without its key, and the complete transcript (``student_courses``) keyed by
course code. An advisor is identified by FULL NAME, never by numeric id: each
database numbers its advisors itself (``seed_advisors``), so one id can name two
different people in two databases. The delta also says how else the local list of
people spells each name; the importer looks for them in production's own list.
Accounts, user scopes, timetables, every runtime table and every production-only
student stay outside the delta.
"""

from __future__ import annotations

import hashlib
import json
import math
import re
import sqlite3
from collections import defaultdict
from collections.abc import Iterable, Iterator, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from django.db import connection
from django.db.migrations.recorder import MigrationRecorder

from core.models import AcademicAdvisor, Student, StudentCourse
from core.services.advisor_names import advisor_display_name, is_numeric_advisor_id
from core.services.people_names import TEACHER_SCREEN, name_key
from core.services.scrape_student_source import PORTAL_PROGRAMS, PORTAL_STUDENT_ID_PATTERN
from core.services.timetable_delta import (
    CANONICALIZATION_VERSION,
    MIGRATION_APP,
    TimetableDeltaError,
    canonical_json_bytes,
    migration_metadata,
    read_at,
    snapshot_fingerprint,
    validate_frozen_snapshot,
)

BASELINE_SCHEMA_VERSION = "academic_student_baseline.v2"
DELTA_SCHEMA_VERSION = "academic_student_delta.v3"
RECORD_SCHEMA_VERSION = "academic_student_record.v1"
BASE_STATE_SCHEMA_VERSION = "academic_student_base_state.v1"
EXPORTER_VERSION = "2"
MAX_BASELINE_BYTES = 8 * 1024 * 1024
MAX_ARTIFACT_BYTES = 64 * 1024 * 1024
UNRESOLVED_ADVISOR_PREFIX = "id:"
STUDENT_SECTIONS = frozenset({"M", "F"})

STUDENT_TEXT_FIELDS = ("registration_no", "name", "nationality", "status", "section")
STUDENT_NULLABLE_TEXT_FIELDS = ("program",)
STUDENT_NULLABLE_INT_FIELDS = (
    "total_registered_credits",
    "total_earned_credits",
    "current_registered_credits",
)
STUDENT_NULLABLE_FLOAT_FIELDS = ("gpa",)
STUDENT_FIELDS = (
    STUDENT_TEXT_FIELDS
    + STUDENT_NULLABLE_TEXT_FIELDS
    + STUDENT_NULLABLE_INT_FIELDS
    + STUDENT_NULLABLE_FLOAT_FIELDS
)
RECORD_STUDENT_KEYS = frozenset(STUDENT_FIELDS) | {"advisor"}
COURSE_ROW_FIELDS = ("course_code", "programme_term", "status", "grade", "mark", "actual_term")
COURSE_CATALOGUE_FIELDS = (
    "course_code",
    "department",
    "description",
    "credit_hours",
    "is_external",
)
TRANSCRIPT_STATUSES = frozenset(StudentCourse.Status.values)
EXCLUDED_PAYLOADS = (
    "accounts",
    "user_scopes",
    "timetables_and_section_links",
    "runtime_state",
    "production_only_students",
    "existing_course_and_advisor_rows",
)

_SHA256 = re.compile(r"[0-9a-f]{64}")
_QUERY_CHUNK = 500


class StudentDeltaError(ValueError):
    """Raised when a student baseline, snapshot or delta cannot be used safely."""


def canonical_bytes(value: Any) -> bytes:
    try:
        return canonical_json_bytes(value)
    except TimetableDeltaError as exc:
        raise StudentDeltaError("Student data is not canonical JSON data.") from exc


def sha256_hex(value: Any) -> str:
    return hashlib.sha256(canonical_bytes(value)).hexdigest()


def is_sha256(value: object) -> bool:
    return isinstance(value, str) and _SHA256.fullmatch(value) is not None


def _normalised_label(value: object) -> str:
    return " ".join(str(value or "").split()).upper()


def in_scope(student_id: object, program: object, section: object) -> bool:
    """The students a delta may carry: real portal ids in the 12 programmes, M/F."""

    if isinstance(student_id, bool) or not isinstance(student_id, int):
        return False
    return (
        PORTAL_STUDENT_ID_PATTERN.fullmatch(str(student_id)) is not None
        and _normalised_label(program) in PORTAL_PROGRAMS
        and _normalised_label(section) in STUDENT_SECTIONS
    )


# --------------------------------------------------------------------------- canonical form


def _text(value: object) -> str:
    return "" if value is None else str(value)


def _nullable_text(value: object) -> str | None:
    return None if value is None else str(value)


def _nullable_int(value: object, label: str) -> int | None:
    if value is None:
        return None
    if isinstance(value, bool):
        raise StudentDeltaError(f"{label} must be an integer.")
    if isinstance(value, float):
        if not value.is_integer():
            raise StudentDeltaError(f"{label} must be an integer.")
        return int(value)
    try:
        return int(str(value))
    except ValueError as exc:
        raise StudentDeltaError(f"{label} must be an integer.") from exc


def _nullable_float(value: object, label: str) -> float | None:
    if value is None:
        return None
    if isinstance(value, bool):
        raise StudentDeltaError(f"{label} must be a number.")
    try:
        result = float(str(value)) if not isinstance(value, int | float) else float(value)
    except ValueError as exc:
        raise StudentDeltaError(f"{label} must be a number.") from exc
    if not math.isfinite(result):
        raise StudentDeltaError(f"{label} must be finite.")
    return result


def advisor_identity(raw_advisor_id: object, names_by_id: Mapping[str, str]) -> str:
    """A student's advisor as both databases can agree on it.

    ``""`` means no advisor. A numeric id becomes that advisor's full name, or
    ``"id:<n>"`` when no advisor row (or only a blank name) carries it. Anything
    else is already a name: the scraper stores the portal's name until
    ``seed_advisors`` replaces it with an id.
    """

    raw = str(raw_advisor_id or "").strip()
    if not raw:
        return ""
    if is_numeric_advisor_id(raw):
        return names_by_id.get(raw) or f"{UNRESOLVED_ADVISOR_PREFIX}{raw}"
    # A placeholder such as the portal's "null" is no advisor, never a name to
    # create in the other database.
    return advisor_display_name(raw)


def _course_row(row: Mapping[str, Any]) -> dict[str, Any]:
    code = _text(row.get("course_code"))
    if not code.strip():
        raise StudentDeltaError("A transcript row has a blank course code.")
    return {
        "course_code": code,
        "programme_term": _nullable_int(row.get("programme_term"), "programme_term"),
        "status": _text(row.get("status")),
        "grade": _text(row.get("grade")),
        "mark": _nullable_float(row.get("mark"), "mark"),
        "actual_term": _text(row.get("actual_term")),
    }


def canonical_record(
    student: Mapping[str, Any],
    advisor: str,
    courses: Iterable[Mapping[str, Any]],
) -> dict[str, Any]:
    """The timestamp- and key-free form both databases hash identically."""

    part: dict[str, Any] = {}
    for field in STUDENT_TEXT_FIELDS:
        part[field] = _text(student.get(field))
    for field in STUDENT_NULLABLE_TEXT_FIELDS:
        part[field] = _nullable_text(student.get(field))
    for field in STUDENT_NULLABLE_INT_FIELDS:
        part[field] = _nullable_int(student.get(field), field)
    for field in STUDENT_NULLABLE_FLOAT_FIELDS:
        part[field] = _nullable_float(student.get(field), field)
    part["advisor"] = advisor
    rows = sorted((_course_row(row) for row in courses), key=lambda row: row["course_code"])
    codes = [row["course_code"] for row in rows]
    if len(codes) != len(set(codes)):
        raise StudentDeltaError("A student's transcript names one course code twice.")
    return {"schema_version": RECORD_SCHEMA_VERSION, "student": part, "courses": rows}


def record_fingerprint(record: Mapping[str, Any]) -> str:
    return sha256_hex(record)


def base_state_sha256(pairs: Iterable[tuple[int, str | None]]) -> str:
    """One digest over the touched students' expected production fingerprints."""

    students = sorted([int(student_id), fingerprint] for student_id, fingerprint in pairs)
    return sha256_hex({"schema_version": BASE_STATE_SCHEMA_VERSION, "students": students})


# --------------------------------------------------------------------------- the live database


def database_migration_metadata(*, lock: bool = False) -> dict[str, Any]:
    rows = MigrationRecorder.Migration.objects.using(connection.alias).filter(app=MIGRATION_APP)
    if lock:
        rows = rows.select_for_update()
    return migration_metadata(rows.order_by("name").values_list("name", flat=True))


def database_advisor_names() -> dict[str, str]:
    """Numeric-or-not advisor key -> stripped full name.

    Blank and placeholder names ("null") are left out: such a row names nobody,
    so a student pointing at it is unresolved and never published as "null".
    """

    names: dict[str, str] = {}
    for advisor_id, full_name in AcademicAdvisor.objects.values_list("advisor_id", "full_name"):
        name = advisor_display_name(full_name)
        if name:
            names[str(advisor_id).strip()] = name
    return names


def _chunks(values: list[int]) -> Iterator[list[int]]:
    for start in range(0, len(values), _QUERY_CHUNK):
        yield values[start : start + _QUERY_CHUNK]


def _database_rows(student_ids: list[int] | None) -> Iterator[tuple[list[Any], list[Any]]]:
    """(student rows, transcript rows) batches, both ordered by student id."""

    student_values = ("student_id", *STUDENT_FIELDS, "advisor_id")
    course_values = (
        "student_id",
        "course__course_code",
        "programme_term",
        "status",
        "grade",
        "mark",
        "actual_term",
    )
    batches: Iterable[list[int] | None] = [None] if student_ids is None else _chunks(student_ids)
    for batch in batches:
        students = Student.objects.order_by("student_id")
        courses = StudentCourse.objects.order_by("student_id", "course__course_code")
        if batch is not None:
            students = students.filter(student_id__in=batch)
            courses = courses.filter(student_id__in=batch)
        yield (
            list(students.values_list(*student_values)),
            list(courses.values_list(*course_values)),
        )


def iter_database_records(
    student_ids: Iterable[int] | None = None,
) -> Iterator[tuple[int, dict[str, Any]]]:
    """Canonical records of this database's students, in student-id order."""

    names_by_id = database_advisor_names()
    ids = None if student_ids is None else sorted({int(value) for value in student_ids})
    for student_rows, course_rows in _database_rows(ids):
        transcripts: dict[int, list[dict[str, Any]]] = defaultdict(list)
        for sid, code, term, status, grade, mark, actual_term in course_rows:
            transcripts[int(sid)].append(
                {
                    "course_code": code,
                    "programme_term": term,
                    "status": status,
                    "grade": grade,
                    "mark": mark,
                    "actual_term": actual_term,
                }
            )
        for row in student_rows:
            sid = int(row[0])
            values = dict(zip(STUDENT_FIELDS, row[1:-1], strict=True))
            advisor = advisor_identity(row[-1], names_by_id)
            yield sid, canonical_record(values, advisor, transcripts.get(sid, []))


def build_database_baseline(*, exported_at_utc: str) -> dict[str, Any]:
    """Fingerprint every student of the live database (read-only)."""

    read = dict(Student.objects.values_list("student_id", "portal_read_at"))
    students = [
        [student_id, record_fingerprint(record), read_at(read[student_id])]
        for student_id, record in iter_database_records()
    ]
    return {
        "schema_version": BASELINE_SCHEMA_VERSION,
        "canonicalization": CANONICALIZATION_VERSION,
        "record_schema_version": RECORD_SCHEMA_VERSION,
        "exporter_version": EXPORTER_VERSION,
        "exported_at_utc": exported_at_utc,
        "database_vendor": connection.vendor,
        "migrations": database_migration_metadata(),
        "student_count": len(students),
        "students": students,
    }


# --------------------------------------------------------------------------- strict JSON files


def _reject_duplicate_keys(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise StudentDeltaError(f"The file contains the key {key!r} twice.")
        result[key] = value
    return result


def _reject_non_finite(value: str) -> Any:
    raise StudentDeltaError(f"The file contains the non-finite number {value!r}.")


def load_canonical_json(path: Path, *, max_bytes: int, label: str) -> tuple[bytes, dict[str, Any]]:
    resolved = path.expanduser().resolve()
    if not resolved.is_file():
        raise StudentDeltaError(f"The {label} does not exist: {resolved}")
    if resolved.stat().st_size > max_bytes:
        raise StudentDeltaError(f"The {label} is larger than the {max_bytes // 2**20} MiB limit.")
    payload = resolved.read_bytes()
    if len(payload) > max_bytes:
        raise StudentDeltaError(f"The {label} is larger than the {max_bytes // 2**20} MiB limit.")
    try:
        document = json.loads(
            payload.decode("utf-8"),
            object_pairs_hook=_reject_duplicate_keys,
            parse_constant=_reject_non_finite,
        )
    except UnicodeDecodeError as exc:
        raise StudentDeltaError(f"The {label} must be UTF-8 JSON.") from exc
    except json.JSONDecodeError as exc:
        raise StudentDeltaError(f"The {label} is not valid JSON.") from exc
    if not isinstance(document, dict):
        raise StudentDeltaError(f"The {label} must be a JSON object.")
    if payload != canonical_bytes(document) + b"\n":
        raise StudentDeltaError(f"The {label} must use the exporter's canonical JSON encoding.")
    return payload, document


def exact_keys(value: object, keys: Iterable[str], label: str) -> dict[str, Any]:
    if not isinstance(value, dict) or set(value) != set(keys):
        raise StudentDeltaError(f"{label} must be an object with exactly the expected keys.")
    return value


def strict_int(value: object, label: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise StudentDeltaError(f"{label} must be an integer.")
    return value


def validate_migrations(value: object, label: str) -> dict[str, Any]:
    migrations = exact_keys(
        value, ("app", "applied_count", "applied_sha256", "highest_name"), label
    )
    if migrations["app"] != MIGRATION_APP or not is_sha256(migrations["applied_sha256"]):
        raise StudentDeltaError(f"{label} is not a core-migration summary.")
    if strict_int(migrations["applied_count"], f"{label}.applied_count") < 0:
        raise StudentDeltaError(f"{label}.applied_count cannot be negative.")
    if not isinstance(migrations["highest_name"], str):
        raise StudentDeltaError(f"{label}.highest_name must be text.")
    return migrations


def checked_read_at(value: object, label: str) -> str:
    """The time of a reading as ``read_at`` writes it, or "" where there was none."""

    try:
        if isinstance(value, str) and read_at(value) == value:
            return value
    except TimetableDeltaError:
        pass
    raise StudentDeltaError(f"{label} must be a time in UTC or empty.")


@dataclass(frozen=True)
class LoadedBaseline:
    path: Path
    sha256: str
    document: dict[str, Any]
    fingerprints: dict[int, str]
    #: When each student was last read from the portal there, "" if never.
    read_at: dict[int, str]


def load_student_baseline(path: Path) -> LoadedBaseline:
    payload, document = load_canonical_json(
        path, max_bytes=MAX_BASELINE_BYTES, label="student baseline"
    )
    exact_keys(
        document,
        (
            "schema_version",
            "canonicalization",
            "record_schema_version",
            "exporter_version",
            "exported_at_utc",
            "database_vendor",
            "migrations",
            "student_count",
            "students",
        ),
        "The student baseline",
    )
    if (
        document["schema_version"] != BASELINE_SCHEMA_VERSION
        or document["canonicalization"] != CANONICALIZATION_VERSION
        or document["record_schema_version"] != RECORD_SCHEMA_VERSION
        or document["exporter_version"] != EXPORTER_VERSION
    ):
        raise StudentDeltaError("The student baseline was written by an unsupported version.")
    if not isinstance(document["exported_at_utc"], str) or not isinstance(
        document["database_vendor"], str
    ):
        raise StudentDeltaError("The student baseline's provenance fields must be text.")
    validate_migrations(document["migrations"], "baseline.migrations")
    entries = document["students"]
    if not isinstance(entries, list):
        raise StudentDeltaError("baseline.students must be a list.")
    fingerprints: dict[int, str] = {}
    read: dict[int, str] = {}
    previous = -1
    for entry in entries:
        if not isinstance(entry, list) or len(entry) != 3:
            raise StudentDeltaError(
                "Each baseline entry must be [student_id, fingerprint, time of the reading]."
            )
        student_id = strict_int(entry[0], "baseline student id")
        if student_id <= previous:
            raise StudentDeltaError("Baseline students must be unique and in ascending order.")
        if not is_sha256(entry[1]):
            raise StudentDeltaError("Each baseline fingerprint must be a SHA-256 hex digest.")
        fingerprints[student_id] = entry[1]
        read[student_id] = checked_read_at(entry[2], "The time of a baseline's reading")
        previous = student_id
    if strict_int(document["student_count"], "baseline.student_count") != len(fingerprints):
        raise StudentDeltaError("baseline.student_count does not match its entries.")
    return LoadedBaseline(
        path=path.expanduser().resolve(),
        sha256=hashlib.sha256(payload).hexdigest(),
        document=document,
        fingerprints=fingerprints,
        read_at=read,
    )


# --------------------------------------------------------------------------- the frozen snapshot


@dataclass(frozen=True)
class CapturedTarget:
    path: Path
    snapshot: dict[str, Any]
    migrations: dict[str, Any]
    records: dict[int, dict[str, Any]]
    #: When each of them was last read from the portal here, "" if nobody noted it.
    read_at: dict[int, str]
    all_student_ids: frozenset[int]
    excluded_count: int
    courses: dict[str, dict[str, Any]]
    #: By full name: whom each advisor has, and what else they are called.
    advisors: dict[str, dict[str, Any]]


def _read(connection_: sqlite3.Connection, sql: str) -> list[sqlite3.Row]:
    try:
        return list(connection_.execute(sql).fetchall())
    except sqlite3.DatabaseError as exc:
        raise StudentDeltaError("The snapshot does not have the expected student schema.") from exc


class _LocalAdvisors:
    """What the snapshot calls its advisors."""

    def __init__(self, connection_: sqlite3.Connection) -> None:
        self.names: dict[str, str] = {}
        #: The numbered advisors who have a name, on their row or in a sure spelling.
        self._ids: dict[str, set[str]] = defaultdict(set)
        #: The spellings of nobody else, by the advisor's id.
        self._spellings: dict[str, dict[str, str]] = defaultdict(dict)
        advisor_of: dict[int, str] = {}
        people: dict[str, set[int]] = defaultdict(set)
        for row in _read(
            connection_, "SELECT advisor_id, full_name, person_id FROM academic_advisors"
        ):
            advisor_id = str(row["advisor_id"]).strip()
            name = advisor_display_name(row["full_name"])
            if not name_key(name):
                continue
            self.names[advisor_id] = name
            people[name_key(name)].add(row["person_id"])
            if is_numeric_advisor_id(advisor_id):
                self._ids[name_key(name)].add(advisor_id)
                advisor_of[row["person_id"]] = advisor_id
        spelled = _read(connection_, "SELECT person_id, key, spelling, source FROM person_names")
        for row in spelled:
            people[row["key"]].add(row["person_id"])
        for row in spelled:
            advisor = advisor_of.get(row["person_id"])
            # As in a scrape, what only the teacher screen knows says nothing here.
            if advisor is not None and row["source"] != TEACHER_SCREEN:
                self._ids[row["key"]].add(advisor)
                if len(people[row["key"]]) == 1:
                    self._spellings[advisor][row["key"]] = row["spelling"]

    def name_of(self, stored: object) -> str:
        """``advisor_identity``, but a name that one advisor has is that advisor, as for
        the scraper."""
        name = advisor_identity(stored, self.names)
        if name.startswith(UNRESOLVED_ADVISOR_PREFIX):
            return name
        if not name_key(name):
            return ""
        ids = sorted(self._ids.get(name_key(name), ()))
        own = str(stored).strip()
        if own in ids:
            ids = [one for one in ids if name_key(self.names[one]) == name_key(name)]
        if len(ids) > 1:
            raise StudentDeltaError(
                f"Advisors {' and '.join(ids)} are or were both called {name}, so production "
                "could not tell their students apart. If it is the full name of both, change "
                "one. Give each student who has only that name an advisor, then export again."
            )
        return self.names[ids[0]] if ids else name

    def spellings(self, name: str) -> list[str]:
        """What else the advisor with this full name is called."""
        key = name_key(name)
        return sorted(
            spelling
            for one in self._ids.get(key, ())
            if self.names[one] == name
            for at, spelling in self._spellings[one].items()
            if at != key
        )


def _capture_snapshot(connection_: sqlite3.Connection) -> dict[str, Any]:
    migrations = migration_metadata(
        row["name"]
        # The literal is MIGRATION_APP ("core").
        for row in _read(connection_, "SELECT name FROM django_migrations WHERE app = 'core'")
    )
    advisors = _LocalAdvisors(connection_)
    courses = {
        str(row["course_code"]): {
            "course_code": str(row["course_code"]),
            "department": _text(row["department"]),
            "description": _text(row["description"]),
            "credit_hours": _nullable_int(row["credit_hours"], "credit_hours"),
            "is_external": bool(row["is_external"]),
        }
        for row in _read(
            connection_,
            "SELECT course_code, department, description, credit_hours, is_external FROM courses",
        )
    }
    transcripts: dict[int, list[dict[str, Any]]] = defaultdict(list)
    for row in _read(
        connection_,
        "SELECT sc.student_id, c.course_code, sc.programme_term, sc.status, sc.grade, "
        "sc.mark, sc.actual_term FROM student_courses sc "
        "JOIN courses c ON c.course_id = sc.course_id",
    ):
        transcripts[int(row["student_id"])].append(
            {
                "course_code": row["course_code"],
                "programme_term": row["programme_term"],
                "status": row["status"],
                "grade": row["grade"],
                "mark": row["mark"],
                "actual_term": row["actual_term"],
            }
        )
    columns = ", ".join(("student_id", *STUDENT_FIELDS, "advisor_id", "portal_read_at"))
    records: dict[int, dict[str, Any]] = {}
    read: dict[int, str] = {}
    all_ids: set[int] = set()
    excluded = 0
    dangling = 0
    programmes: dict[str, set[str]] = defaultdict(set)
    sides: dict[str, set[str]] = defaultdict(set)
    for row in _read(connection_, f"SELECT {columns} FROM students"):  # nosec B608
        sid = int(row["student_id"])
        all_ids.add(sid)
        if not in_scope(sid, row["program"], row["section"]):
            excluded += 1
            continue
        advisor = advisors.name_of(row["advisor_id"])
        if advisor.startswith(UNRESOLVED_ADVISOR_PREFIX):
            dangling += 1
            continue
        record = canonical_record(
            {field: row[field] for field in STUDENT_FIELDS}, advisor, transcripts.get(sid, [])
        )
        bad_status = {r["status"] for r in record["courses"]} - TRANSCRIPT_STATUSES
        if bad_status:
            raise StudentDeltaError(
                f"The snapshot holds transcript statuses outside {sorted(TRANSCRIPT_STATUSES)}."
            )
        records[sid] = record
        read[sid] = read_at(row["portal_read_at"])
        if advisor:
            programmes[advisor].add(_normalised_label(row["program"]))
            sides[advisor].add(_normalised_label(row["section"]))
    if dangling:
        raise StudentDeltaError(
            f"{dangling} in-scope student(s) name an advisor id that no advisor row carries; "
            "fix the advisor list (seed_advisors) before exporting."
        )
    return {
        "migrations": migrations,
        "records": records,
        "read_at": read,
        "all_student_ids": frozenset(all_ids),
        "excluded_count": excluded,
        "courses": courses,
        "advisors": {
            name: {
                "full_name": name,
                "department": ";".join(sorted(programmes[name])),
                "sides": sorted(sides[name]),
                "spellings": advisors.spellings(name),
            }
            for name in programmes
        },
    }


def capture_sqlite_target(path: Path) -> CapturedTarget:
    """Read the in-scope students of a frozen SQLite copy, read-only and immutable."""

    try:
        resolved = validate_frozen_snapshot(path)
        before = snapshot_fingerprint(resolved)
    except TimetableDeltaError as exc:
        raise StudentDeltaError(str(exc)) from exc
    uri = f"{resolved.as_uri()}?mode=ro&immutable=1"
    try:
        with sqlite3.connect(uri, uri=True) as connection_:
            connection_.row_factory = sqlite3.Row
            connection_.execute("PRAGMA query_only = ON")
            quick_check = connection_.execute("PRAGMA quick_check").fetchone()
            if quick_check is None or quick_check[0] != "ok":
                raise StudentDeltaError("The frozen SQLite snapshot failed PRAGMA quick_check.")
            captured = _capture_snapshot(connection_)
    except sqlite3.DatabaseError as exc:
        raise StudentDeltaError("Could not read the frozen SQLite snapshot.") from exc
    try:
        validate_frozen_snapshot(resolved)
        after = snapshot_fingerprint(resolved)
    except TimetableDeltaError as exc:
        raise StudentDeltaError(str(exc)) from exc
    if before != after:
        raise StudentDeltaError("The frozen SQLite snapshot changed while it was being read.")
    return CapturedTarget(path=resolved, snapshot=after, **captured)


# --------------------------------------------------------------------------- the delta


def build_student_delta(baseline: LoadedBaseline, target: CapturedTarget) -> dict[str, Any]:
    """Every in-scope target student that is new or differs from the baseline, and was not read
    from the portal later in production."""

    if target.migrations != baseline.document["migrations"]:
        raise StudentDeltaError(
            "The snapshot and the baseline are on different core migrations; bring both "
            "databases to the same code, then export a new baseline and snapshot."
        )
    students: list[dict[str, Any]] = []
    unchanged = later = 0
    for student_id in sorted(target.records):
        record = target.records[student_id]
        fingerprint = record_fingerprint(record)
        base = baseline.fingerprints.get(student_id)
        if base == fingerprint:
            unchanged += 1
            continue
        read = target.read_at[student_id]
        if baseline.read_at.get(student_id, "") > read:
            later += 1
            continue
        students.append(
            {
                "student_id": student_id,
                "base_fingerprint": base,
                "target_fingerprint": fingerprint,
                "read_at": read,
                "record": record,
            }
        )
    if not students:
        raise StudentDeltaError(
            "Nothing to publish: every in-scope student of the snapshot already matches "
            "the baseline"
            + (f", or was read from the portal later in production ({later})." if later else ".")
        )
    codes = sorted({row["course_code"] for item in students for row in item["record"]["courses"]})
    names = sorted({item["record"]["student"]["advisor"] for item in students} - {""})
    created = sum(1 for item in students if item["base_fingerprint"] is None)
    return {
        "schema_version": DELTA_SCHEMA_VERSION,
        "canonicalization": CANONICALIZATION_VERSION,
        "record_schema_version": RECORD_SCHEMA_VERSION,
        "exporter_version": EXPORTER_VERSION,
        "baseline": {
            "sha256": baseline.sha256,
            "exported_at_utc": baseline.document["exported_at_utc"],
            "database_vendor": baseline.document["database_vendor"],
            "migrations": baseline.document["migrations"],
            "student_count": baseline.document["student_count"],
        },
        "target": {"snapshot": target.snapshot, "migrations": target.migrations},
        "base_state_sha256": base_state_sha256(
            (item["student_id"], item["base_fingerprint"]) for item in students
        ),
        "students": students,
        "courses": [target.courses[code] for code in codes],
        "advisors": [target.advisors[name] for name in names],
        "summary": {
            "students_new": created,
            "students_changed": len(students) - created,
            "students_unchanged": unchanged,
            "students_read_later_in_production": later,
            "students_out_of_scope": target.excluded_count,
            "students_production_only": len(
                set(baseline.fingerprints) - set(target.all_student_ids)
            ),
        },
        "excluded_payloads": list(EXCLUDED_PAYLOADS),
    }
