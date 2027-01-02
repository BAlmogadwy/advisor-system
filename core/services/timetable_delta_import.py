"""Dry-run or atomically apply one term's timetable file (see ``core.services.timetable_delta``).

THE TERM IS THE FILE'S. It is read from the file's ``scope`` and handed to every helper: nothing of
another term is read, locked, digested, counted or written. The live site has two of them side by
side for weeks, and the other one may change while this file is on its way. A term that is over
on this database is history and takes no file.

Under one transaction the importer takes the section-operation guard, a non-blocking PostgreSQL
advisory lock and bounded write-blocking table locks, and reads the term again:

* it is as the baseline has it -> the plan is worked out once more and compared with the file's; it
  is applied with ``apply=True``, pinned to the file's SHA, the base-state digest and every count;
* it is as the file wants it -> ``mode=already_applied``, zero writes;
* anything else -> refused, nothing written: export a new baseline and make the file again.
"""

from __future__ import annotations

import hashlib
from collections import defaultdict
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from django.db import DatabaseError, connection, transaction
from django.db.migrations.recorder import MigrationRecorder

from core.models import (
    BoardSectionVisibility,
    DeliveryBoard,
    SectionPlacement,
    Student,
    StudentTermSection,
    TermSection,
    TermSectionMeeting,
    TermSectionProgram,
)
from core.services import real_sections
from core.services.real_sections import Term, as_term
from core.services.section_programmes import (
    normalize_section_program,
    reconcile_observed_section_programs,
)
from core.services.section_snapshot_guard import section_snapshot_operation_guard
from core.services.student_delta import (
    StudentDeltaError,
    database_migration_metadata,
    is_sha256,
    load_canonical_json,
    validate_migrations,
)
from core.services.timetable_baseline import (
    capture_current_timetable_state,
    current_student_roster,
)
from core.services.timetable_delta import (
    CANONICALIZATION_VERSION,
    DELTA_SCHEMA_VERSION,
    EXPORTER_VERSION,
    LEFT_OUT,
    MEETING_FIELDS,
    PROGRAMMES,
    REGISTRAR_SOURCE,
    SectionKey,
    TimetableDeltaError,
    canonical_json_bytes,
    canonical_state_document,
    check_meeting_slot,
    delta_scope,
    derived_course_key,
    normalise_section_key,
    observed_basis,
    read_at,
    registrar_link,
    section_key_dict,
    state_counts,
    state_sha256,
)

MeetingKey = tuple[SectionKey, str, str, str, str, str]
ProgramKey = tuple[SectionKey, str]

EXPECTED_OPERATION_KEYS = (
    "sections_created",
    "sections_updated",
    "section_upserts",
    "programs_added",
    "programs_updated",
    "meetings_added",
    "meetings_updated",
    "meetings_removed",
    "students_replaced",
    "students_left_with_none",
    "student_term_sections_added",
    "student_term_sections_removed",
)

_POSTGRES_ADVISORY_LOCK_KEY = 0x41545631444C5441  # "ATV1DLTA"
_POSTGRES_LOCK_TIMEOUT = "5s"
_MAX_ARTIFACT_BYTES = 16 * 1024 * 1024

_SECTION_KEY_FIELDS = frozenset({"course_code", "course_number", "section"})
_MEETING_NESTED_FIELDS = frozenset(MEETING_FIELDS)
_MEETING_RECORD_FIELDS = _SECTION_KEY_FIELDS | _MEETING_NESTED_FIELDS
_COUNT_FIELDS = frozenset({"sections", "programs", "meetings", "student_term_sections"})


@dataclass(frozen=True)
class LoadedDelta:
    sha256: str
    term: Term
    document: dict[str, Any]


@dataclass(frozen=True)
class DeltaPlan:
    operations: dict[str, int]
    base_state_sha256: str
    #: What sections without a programme of their own take from the file.
    programmes: tuple[ProgramKey, ...]
    observed_programs_added: int
    observed_programs_removed: int


@dataclass(frozen=True)
class TouchedStudent:
    #: Programme, side and status, the same on both sides when the file was made.
    expected: dict[str, str]
    base_sections: frozenset[SectionKey]
    target_sections: frozenset[SectionKey]


def load_timetable_delta(path: str | Path) -> LoadedDelta:
    artifact_path = Path(path).expanduser().resolve()
    try:
        payload, document = load_canonical_json(
            artifact_path, max_bytes=_MAX_ARTIFACT_BYTES, label="timetable delta"
        )
        version = document.get("schema_version")
        if version != DELTA_SCHEMA_VERSION:
            raise TimetableDeltaError(
                f"This file was written by another version of the export: it says {version!r}, and "
                f"{DELTA_SCHEMA_VERSION} is read here. Export a new baseline and make the file again."
            )
        term = _validate_artifact_shape(document)
    except StudentDeltaError as exc:
        raise TimetableDeltaError(str(exc)) from exc
    return LoadedDelta(
        sha256=hashlib.sha256(payload).hexdigest(),
        term=term,
        document=document,
    )


def _mapping(value: Any, label: str) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise TimetableDeltaError(f"{label} must be an object.")
    return value


def _strict_object(value: Any, label: str, fields: set[str] | frozenset[str]) -> dict[str, Any]:
    result = _mapping(value, label)
    if set(result) != set(fields):
        raise TimetableDeltaError(f"{label} does not match the strict artifact schema.")
    return result


def _record_list(value: Any, label: str) -> list[dict[str, Any]]:
    if not isinstance(value, list) or any(not isinstance(item, dict) for item in value):
        raise TimetableDeltaError(f"{label} must be a list of objects.")
    return value


def _strict_record_list(
    value: Any,
    label: str,
    fields: set[str] | frozenset[str],
) -> list[dict[str, Any]]:
    records = _record_list(value, label)
    for index, record in enumerate(records):
        if set(record) != set(fields):
            raise TimetableDeltaError(
                f"{label}[{index}] does not match the strict artifact schema."
            )
    return records


def _validate_count_object(value: Any, label: str, fields: frozenset[str]) -> None:
    counts = _strict_object(value, label, fields)
    for count in counts.values():
        if isinstance(count, bool) or not isinstance(count, int) or count < 0:
            raise TimetableDeltaError(f"{label} values must be non-negative integers.")


def _validate_strict_artifact_schema(document: dict[str, Any]) -> None:
    _strict_object(
        document,
        "artifact root",
        {
            "schema_version",
            "metadata",
            "scope",
            "base",
            "target",
            "expected_operations",
            "sections",
            "meetings",
            "student_term_sections",
        },
    )
    metadata = _strict_object(
        document.get("metadata"),
        "metadata",
        {
            "exporter_version",
            "canonicalization_version",
            "generated_at_utc",
            "generated_at_basis",
            "data_classification",
            "contains_student_identifiers",
            "integrity_note",
            "left_out",
            "programmes",
        },
    )
    _validate_count_object(metadata["left_out"], "metadata.left_out", frozenset(LEFT_OUT))
    _validate_count_object(metadata["programmes"], "metadata.programmes", frozenset(PROGRAMMES))

    base = _strict_object(
        document.get("base"),
        "base",
        {
            "baseline",
            "migrations",
            "counts",
            "state_sha256",
            "state_program_scope",
            "scoped_state_sha256",
            "scoped_counts",
            "observed_basis_sha256",
            "observed_basis_counts",
        },
    )
    target = _strict_object(
        document.get("target"),
        "target",
        {
            "database",
            "migrations",
            "source_counts",
            "source_state_sha256",
            "state_sha256",
            "state_program_scope",
            "scoped_counts",
        },
    )
    _strict_object(
        base["baseline"], "base.baseline", {"sha256", "exported_at_utc", "database_vendor"}
    )
    _strict_object(
        target["database"], "target.database", {"sha256", "size_bytes", "modified_at_utc"}
    )
    _validate_count_object(base["counts"], "base.counts", _COUNT_FIELDS)
    _validate_count_object(base["scoped_counts"], "base.scoped_counts", _COUNT_FIELDS)
    _validate_count_object(target["source_counts"], "target.source_counts", _COUNT_FIELDS)
    _validate_count_object(target["scoped_counts"], "target.scoped_counts", _COUNT_FIELDS)
    _validate_count_object(
        base["observed_basis_counts"],
        "base.observed_basis_counts",
        frozenset({"students", "missing_programs"}),
    )

    sections = _strict_object(document.get("sections"), "sections", {"upserts", "removals"})
    section_fields = _SECTION_KEY_FIELDS | {
        "source_tag",
        "course_name",
        "available_capacity",
        "registered_count",
        "programs",
        "programs_complete",
        "meetings",
        "meetings_complete",
        "meeting_mode",
    }
    section_upserts = _strict_record_list(sections["upserts"], "sections.upserts", section_fields)
    _strict_record_list(sections["removals"], "sections.removals", _SECTION_KEY_FIELDS)
    for index, section in enumerate(section_upserts):
        _strict_record_list(
            section["programs"],
            f"sections.upserts[{index}].programs",
            {"program_code", "assignment_source"},
        )
        _strict_record_list(
            section["meetings"],
            f"sections.upserts[{index}].meetings",
            _MEETING_NESTED_FIELDS,
        )

    meetings = _strict_object(
        document.get("meetings"), "meetings", {"additions", "updates", "removals"}
    )
    _strict_record_list(meetings["additions"], "meetings.additions", _MEETING_RECORD_FIELDS)
    _strict_record_list(meetings["removals"], "meetings.removals", _MEETING_RECORD_FIELDS)
    meeting_updates = _strict_record_list(
        meetings["updates"], "meetings.updates", {"before", "after"}
    )
    for index, update in enumerate(meeting_updates):
        _strict_object(
            update["before"], f"meetings.updates[{index}].before", _MEETING_RECORD_FIELDS
        )
        _strict_object(update["after"], f"meetings.updates[{index}].after", _MEETING_RECORD_FIELDS)

    student_changes = _strict_object(
        document.get("student_term_sections"),
        "student_term_sections",
        {"touched_students"},
    )
    touched_students = _strict_record_list(
        student_changes["touched_students"],
        "student_term_sections.touched_students",
        {
            "student_id",
            "expected_program",
            "expected_section",
            "expected_status",
            "base_sections",
            "target_sections",
        },
    )
    for index, student in enumerate(touched_students):
        _strict_record_list(
            student["base_sections"],
            f"student_term_sections.touched_students[{index}].base_sections",
            _SECTION_KEY_FIELDS,
        )
        _strict_record_list(
            student["target_sections"],
            f"student_term_sections.touched_students[{index}].target_sections",
            _SECTION_KEY_FIELDS,
        )


def _nonblank(value: Any, label: str) -> str:
    if not isinstance(value, str):
        raise TimetableDeltaError(f"{label} must be a string.")
    result = value.strip()
    if not result:
        raise TimetableDeltaError(f"{label} must be nonblank.")
    return result


def _text(value: Any, label: str) -> str:
    if not isinstance(value, str):
        raise TimetableDeltaError(f"{label} must be a string.")
    return value


def _sha256(value: Any, label: str) -> str:
    if not is_sha256(value):
        raise TimetableDeltaError(f"{label} must be a lowercase SHA-256 digest.")
    return str(value)


def _integer_or_none(value: Any, label: str) -> int | None:
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise TimetableDeltaError(f"{label} must be a non-negative integer or null.")
    return int(value)


def _nonnegative_integer(value: Any, label: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise TimetableDeltaError(f"{label} must be a non-negative integer.")
    return int(value)


def _boolean(value: Any, label: str) -> bool:
    if not isinstance(value, bool):
        raise TimetableDeltaError(f"{label} must be a boolean.")
    return value


def _utc_timestamp(value: Any, label: str) -> str:
    raw = _text(value, label)
    if not raw.endswith("Z"):
        raise TimetableDeltaError(f"{label} must be an ISO-8601 UTC timestamp ending in Z.")
    try:
        parsed = datetime.fromisoformat(raw[:-1] + "+00:00")
    except ValueError as exc:
        raise TimetableDeltaError(f"{label} must be a valid ISO-8601 UTC timestamp.") from exc
    if parsed.utcoffset() != UTC.utcoffset(parsed):
        raise TimetableDeltaError(f"{label} must be a UTC timestamp.")
    return raw


def _validate_database_fingerprint(value: Mapping[str, Any], label: str) -> None:
    _sha256(value.get("sha256"), f"{label}.sha256")
    _nonnegative_integer(value.get("size_bytes"), f"{label}.size_bytes")
    _utc_timestamp(value.get("modified_at_utc"), f"{label}.modified_at_utc")


def _validate_meeting_record_scalars(record: Mapping[str, Any], label: str) -> None:
    _meeting_key(record, label)
    _meeting_text(record, "building", label)
    _meeting_text(record, "floor_wing", label)


def _file_term(document: Mapping[str, Any]) -> Term:
    """The term the file is of. Its scope says it, and says nothing but what is applied here."""

    scope = _mapping(document.get("scope"), "scope")
    try:
        term = as_term(scope.get("academic_year"), scope.get("term"))
    except ValueError as exc:
        raise TimetableDeltaError("The file does not say which term it is of.") from exc
    if scope != delta_scope(term):
        raise TimetableDeltaError("The file's scope is not the one that this importer applies.")
    return term


def _validate_artifact_semantics(document: Mapping[str, Any]) -> None:
    metadata = _mapping(document.get("metadata"), "metadata")
    exact_metadata = {
        "exporter_version": EXPORTER_VERSION,
        "canonicalization_version": CANONICALIZATION_VERSION,
        "generated_at_basis": "target_snapshot_mtime",
        "data_classification": "restricted_student_timetable",
        "integrity_note": "sha256_requires_an_operator_supplied_expected_digest",
    }
    for field, expected in exact_metadata.items():
        if metadata.get(field) != expected:
            raise TimetableDeltaError(f"metadata.{field} is not supported by this importer.")
    _utc_timestamp(metadata.get("generated_at_utc"), "metadata.generated_at_utc")
    contains_student_identifiers = _boolean(
        metadata.get("contains_student_identifiers"),
        "metadata.contains_student_identifiers",
    )

    base = _mapping(document.get("base"), "base")
    target = _mapping(document.get("target"), "target")
    baseline = _mapping(base.get("baseline"), "base.baseline")
    _sha256(baseline.get("sha256"), "base.baseline.sha256")
    _utc_timestamp(baseline.get("exported_at_utc"), "base.baseline.exported_at_utc")
    _nonblank(baseline.get("database_vendor"), "base.baseline.database_vendor")
    _validate_database_fingerprint(
        _mapping(target.get("database"), "target.database"), "target.database"
    )
    if validate_migrations(base.get("migrations"), "base.migrations") != target.get("migrations"):
        raise TimetableDeltaError("Base and target migration metadata must match exactly.")
    for field in ("state_sha256", "scoped_state_sha256", "observed_basis_sha256"):
        _sha256(base.get(field), f"base.{field}")
    for field in ("source_state_sha256", "state_sha256"):
        _sha256(target.get(field), f"target.{field}")
    if base.get("state_program_scope") != "all_rows_of_the_term":
        raise TimetableDeltaError("base.state_program_scope is not supported.")
    if target.get("state_program_scope") != "import_only_with_observed_rebuilt_separately":
        raise TimetableDeltaError("target.state_program_scope is not supported.")

    sections = _mapping(document.get("sections"), "sections")
    for index, record in enumerate(sections.get("upserts", [])):
        label = f"sections.upserts[{index}]"
        _section_key(record, label)
        _nonblank(record.get("source_tag"), f"{label}.source_tag")
        _text(record.get("course_name"), f"{label}.course_name")
        _integer_or_none(record.get("available_capacity"), f"{label}.available_capacity")
        _integer_or_none(record.get("registered_count"), f"{label}.registered_count")
        _boolean(record.get("programs_complete"), f"{label}.programs_complete")
        _boolean(record.get("meetings_complete"), f"{label}.meetings_complete")
        if not isinstance(record.get("meeting_mode"), str):
            raise TimetableDeltaError(f"{label}.meeting_mode must be a string.")
        for program_index, program in enumerate(record.get("programs", [])):
            program_label = f"{label}.programs[{program_index}]"
            _program_code(program, program_label)
            _nonblank(program.get("assignment_source"), f"{program_label}.assignment_source")
        for meeting_index, meeting in enumerate(record.get("meetings", [])):
            full_meeting = {**section_key_dict(_section_key(record, label)), **meeting}
            _validate_meeting_record_scalars(
                full_meeting,
                f"{label}.meetings[{meeting_index}]",
            )

    meetings = _mapping(document.get("meetings"), "meetings")
    for action in ("additions", "removals"):
        for index, record in enumerate(meetings.get(action, [])):
            _validate_meeting_record_scalars(record, f"meetings.{action}[{index}]")
    for index, update in enumerate(meetings.get("updates", [])):
        for side in ("before", "after"):
            _validate_meeting_record_scalars(
                update[side],
                f"meetings.updates[{index}].{side}",
            )

    touched_records = document["student_term_sections"]["touched_students"]
    if contains_student_identifiers != bool(touched_records):
        raise TimetableDeltaError(
            "metadata.contains_student_identifiers does not match the artifact payload."
        )
    for index, record in enumerate(touched_records):
        label = f"student_term_sections.touched_students[{index}]"
        student_id = record.get("student_id")
        if isinstance(student_id, bool) or not isinstance(student_id, int):
            raise TimetableDeltaError(f"{label}.student_id must be an integer.")
        _program_code({"program_code": record.get("expected_program")}, label)
        _nonblank(record.get("expected_section"), f"{label}.expected_section")
        _nonblank(record.get("expected_status"), f"{label}.expected_status")
        for field in ("base_sections", "target_sections"):
            for section_index, section_record in enumerate(record.get(field, [])):
                _section_key(section_record, f"{label}.{field}[{section_index}]")


def _section_key(record: Mapping[str, Any], label: str) -> SectionKey:
    try:
        course_code = _nonblank(record.get("course_code"), f"{label}.course_code")
        course_number = _nonblank(record.get("course_number"), f"{label}.course_number")
        section = _nonblank(record.get("section"), f"{label}.section")
        key = normalise_section_key(course_code, course_number, section)
        if key != (course_code, course_number, section):
            raise TimetableDeltaError("section natural key fields must be canonical")
        return key
    except TimetableDeltaError as exc:
        raise TimetableDeltaError(f"{label}: {exc}") from exc


def _meeting_text(record: Mapping[str, Any], field: str, label: str) -> str:
    return _text(record.get(field), f"{label}.{field}")


def _program_code(record: Mapping[str, Any], label: str) -> str:
    raw_program = _nonblank(record.get("program_code"), f"{label}.program_code")
    program = normalize_section_program(raw_program)
    if raw_program != program:
        raise TimetableDeltaError(
            f"{label}.program_code must use its canonical uppercase representation."
        )
    return program


def _meeting_key(record: Mapping[str, Any], label: str) -> MeetingKey:
    section_key = _section_key(record, label)
    day, start_time, end_time, room, instructor = (
        _meeting_text(record, field, label)
        for field in ("day", "start_time", "end_time", "room", "instructor")
    )
    check_meeting_slot(record, label)
    return section_key, day, start_time, end_time, room, instructor


def _program_key(record: Mapping[str, Any], label: str) -> ProgramKey:
    section_key = _section_key(record, label)
    return section_key, _program_code(record, label)


def _index_unique(
    records: list[dict[str, Any]],
    key_builder: Any,
    *,
    label: str,
) -> dict[Any, dict[str, Any]]:
    result: dict[Any, dict[str, Any]] = {}
    for index, record in enumerate(records):
        item_label = f"{label}[{index}]"
        key = key_builder(record, item_label)
        if key in result:
            raise TimetableDeltaError(f"{label} contains duplicate natural key {key!r}.")
        result[key] = record
    return result


def _validate_artifact_shape(document: dict[str, Any]) -> Term:
    _validate_strict_artifact_schema(document)
    term = _file_term(document)
    _validate_artifact_semantics(document)
    base = _mapping(document.get("base"), "base")
    _sha256(base.get("state_sha256"), "base.state_sha256")
    target = _mapping(document.get("target"), "target")
    _sha256(target.get("state_sha256"), "target.state_sha256")

    sections = _mapping(document.get("sections"), "sections")
    upserts = _record_list(sections.get("upserts"), "sections.upserts")
    removals = _record_list(sections.get("removals"), "sections.removals")
    if removals:
        raise TimetableDeltaError("Section removals are forbidden; the artifact must contain none.")
    section_index = _index_unique(upserts, _section_key, label="sections.upserts")
    database_keys: set[tuple[str, str]] = set()
    for key, record in section_index.items():
        database_key = (derived_course_key(key[0], key[1]), key[2])
        if database_key in database_keys:
            raise TimetableDeltaError(
                "Artifact split section identities collapse to one course_key/section: "
                f"{database_key!r}."
            )
        database_keys.add(database_key)
        _nonblank(record.get("source_tag"), f"section {key!r}.source_tag")
        _integer_or_none(record.get("available_capacity"), "available_capacity")
        _integer_or_none(record.get("registered_count"), "registered_count")
        if "source_file" in record or "created_at" in record or "updated_at" in record:
            raise TimetableDeltaError(
                "Section upserts must not transport source_file or local timestamps."
            )
        meeting_mode = record.get("meeting_mode")
        if meeting_mode not in {"replace", "preserve"}:
            raise TimetableDeltaError(
                f"Section {key!r} meeting_mode must be 'replace' or 'preserve'."
            )
        if meeting_mode == "replace" and record.get("meetings_complete") is not True:
            raise TimetableDeltaError(
                f"Section {key!r} replacement must declare meetings_complete=true."
            )
        if meeting_mode == "preserve" and record.get("meetings_complete") is not False:
            raise TimetableDeltaError(
                f"Section {key!r} preserve mode must declare meetings_complete=false."
            )
        if record.get("programs_complete") is not True:
            raise TimetableDeltaError(f"Section {key!r} must declare programs_complete=true.")
        meetings = _record_list(record.get("meetings"), f"section {key!r}.meetings")
        programs = _record_list(record.get("programs"), f"section {key!r}.programs")
        _index_unique(
            [{**section_key_dict(key), **item} for item in meetings],
            _meeting_key,
            label=f"section {key!r}.meetings",
        )
        indexed_programs = _index_unique(
            [{**section_key_dict(key), **item} for item in programs],
            _program_key,
            label=f"section {key!r}.programs",
        )
        for program_key, program in indexed_programs.items():
            source = _text(
                program.get("assignment_source"),
                f"program {program_key!r}.assignment_source",
            )
            if source != "import":
                raise TimetableDeltaError(
                    "Artifacts may mutate only assignment_source='import'; "
                    "observed memberships are rebuilt from production registrations."
                )

    _validate_explicit_operations(document, section_index)
    _validate_student_operations(document)
    _validate_expected_operations(document)
    return term


def _validate_explicit_operations(
    document: dict[str, Any],
    section_index: Mapping[SectionKey, dict[str, Any]],
) -> None:
    meetings = _mapping(document.get("meetings"), "meetings")
    for action in ("additions", "removals"):
        records = _record_list(meetings.get(action), f"meetings.{action}")
        indexed = _index_unique(records, _meeting_key, label=f"meetings.{action}")
        for key in indexed:
            if key[0] not in section_index:
                raise TimetableDeltaError(
                    f"Meeting {action[:-1]} targets no section upsert: {key!r}."
                )
    updates = _record_list(meetings.get("updates"), "meetings.updates")
    for index, update in enumerate(updates):
        before = _mapping(update.get("before"), f"meetings.updates[{index}].before")
        after = _mapping(update.get("after"), f"meetings.updates[{index}].after")
        if _meeting_key(before, "meeting update before") != _meeting_key(
            after, "meeting update after"
        ):
            raise TimetableDeltaError("Meeting updates cannot change their natural key.")


def _validate_student_operations(document: dict[str, Any]) -> None:
    changes = _mapping(document.get("student_term_sections"), "student_term_sections")
    _record_list(changes.get("touched_students"), "student_term_sections.touched_students")
    unexpected = set(changes) - {"touched_students"}
    if unexpected:
        raise TimetableDeltaError(
            "Student changes must use complete touched-student snapshots, not row-level ops."
        )


def _validate_expected_operations(document: dict[str, Any]) -> None:
    expected = _mapping(document.get("expected_operations"), "expected_operations")
    if set(expected) != set(EXPECTED_OPERATION_KEYS):
        raise TimetableDeltaError(
            "expected_operations must contain exactly: " + ", ".join(EXPECTED_OPERATION_KEYS)
        )
    for key in EXPECTED_OPERATION_KEYS:
        value = expected[key]
        if isinstance(value, bool) or not isinstance(value, int) or value < 0:
            raise TimetableDeltaError(f"expected_operations.{key} must be non-negative integer.")


def _artifact_touched_student_ids(document: Mapping[str, Any]) -> tuple[int, ...]:
    result: set[int] = set()
    for record in document["student_term_sections"]["touched_students"]:
        student_id = record.get("student_id")
        if isinstance(student_id, bool) or not isinstance(student_id, int):
            raise TimetableDeltaError("Touched-student identifiers must be integers.")
        result.add(student_id)
    return tuple(sorted(result))


def _lock_current_timetable_state(term: Term, touched_student_ids: Iterable[int]) -> None:
    section_ids = list(
        real_sections.of_term(*term).select_for_update().order_by("id").values_list("id", flat=True)
    )
    for rows in (TermSectionProgram, TermSectionMeeting):
        list(
            rows.objects.select_for_update()
            .filter(term_section_id__in=section_ids)
            .order_by("id")
            .values_list("id", flat=True)
        )
    registered = {
        link.student_id
        for link in real_sections.links_of_term(*term)
        .select_for_update(of=("self",))
        .order_by("id")
        .only("student_id")
    }
    list(
        Student.objects.select_for_update()
        .filter(student_id__in=sorted(registered.union(touched_student_ids)))
        .order_by("student_id")
        .values_list("student_id", flat=True)
    )
    for on_a_board in (SectionPlacement, BoardSectionVisibility):
        list(
            on_a_board.objects.select_for_update()
            .filter(term_section_id__in=section_ids)
            .order_by("id")
            .values_list("id", flat=True)
        )


def _assert_current_migration_state(document: Mapping[str, Any]) -> None:
    if database_migration_metadata(lock=True) != document["base"]["migrations"]:
        raise TimetableDeltaError(
            "Production is on other core migrations than the baseline and the frozen copy."
        )


def _take_database_import_lock() -> None:
    if connection.vendor != "postgresql":
        return
    table_models = (
        TermSection,
        TermSectionProgram,
        TermSectionMeeting,
        StudentTermSection,
        Student,
        SectionPlacement,
        BoardSectionVisibility,
        DeliveryBoard,
        MigrationRecorder.Migration,
    )
    table_names = sorted({model._meta.db_table for model in table_models})
    quoted_tables = ", ".join(connection.ops.quote_name(name) for name in table_names)
    try:
        with connection.cursor() as cursor:
            cursor.execute(
                "SELECT pg_try_advisory_xact_lock(%s)",
                [_POSTGRES_ADVISORY_LOCK_KEY],
            )
            acquired = bool(cursor.fetchone()[0])
            if not acquired:
                raise TimetableDeltaError(
                    "Another database timetable import owns the transaction lock."
                )
            cursor.execute(
                "SELECT set_config('lock_timeout', %s, true)",
                [_POSTGRES_LOCK_TIMEOUT],
            )
            # Identifiers come only from installed Django model metadata and are
            # backend-quoted above; no artifact or operator text enters this SQL.
            lock_sql = (  # nosec B608
                f"LOCK TABLE {quoted_tables} IN SHARE ROW EXCLUSIVE MODE"
            )
            cursor.execute(lock_sql)
    except DatabaseError as exc:
        raise TimetableDeltaError(
            "Could not acquire the bounded PostgreSQL timetable table locks."
        ) from exc


def _sorted_records(records: Iterable[Mapping[str, Any]]) -> list[dict[str, Any]]:
    return sorted((dict(record) for record in records), key=canonical_json_bytes)


def _artifact_section_index(document: Mapping[str, Any]) -> dict[SectionKey, dict[str, Any]]:
    upserts = document["sections"]["upserts"]
    return {_section_key(record, "section upsert"): record for record in upserts}


def _current_section_index(term: Term) -> dict[SectionKey, TermSection]:
    """The sections by label. Reading the state has refused two that have the same one."""

    return {
        normalise_section_key(section.course_code, section.course_number, section.section): section
        for section in real_sections.of_term(*term)
    }


def _meeting_record(section_key: SectionKey, meeting: TermSectionMeeting) -> dict[str, Any]:
    return {
        **section_key_dict(section_key),
        **{field: getattr(meeting, field) for field in MEETING_FIELDS},
    }


def _nested_meeting_record(section_key: SectionKey, record: Mapping[str, Any]) -> dict[str, Any]:
    return {**section_key_dict(section_key), **record}


def _expected_meeting_operations(
    section_index: Mapping[SectionKey, dict[str, Any]],
    current_sections: Mapping[SectionKey, TermSection],
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]]]:
    additions: list[dict[str, Any]] = []
    removals: list[dict[str, Any]] = []
    updates: list[dict[str, Any]] = []
    for section_key, target_section in section_index.items():
        if target_section.get("meeting_mode") == "preserve":
            if target_section.get("meetings"):
                raise TimetableDeltaError(
                    f"Preserve-mode section {section_key!r} cannot carry meeting rows."
                )
            continue
        target_records = [
            _nested_meeting_record(section_key, row) for row in target_section["meetings"]
        ]
        target_by_key = {
            _meeting_key(record, "target meeting"): record for record in target_records
        }
        current = current_sections.get(section_key)
        current_records = (
            [_meeting_record(section_key, meeting) for meeting in current.meetings.all()]
            if current is not None
            else []
        )
        current_by_key = {
            _meeting_key(record, "current meeting"): record for record in current_records
        }
        additions.extend(target_by_key[key] for key in set(target_by_key) - set(current_by_key))
        removals.extend(current_by_key[key] for key in set(current_by_key) - set(target_by_key))
        updates.extend(
            {"before": current_by_key[key], "after": target_by_key[key]}
            for key in set(current_by_key).intersection(target_by_key)
            if current_by_key[key] != target_by_key[key]
        )
    return _sorted_records(additions), _sorted_records(updates), _sorted_records(removals)


def _touched_student_targets(
    document: Mapping[str, Any],
) -> dict[int, TouchedStudent]:
    changes = document["student_term_sections"]
    records = _record_list(changes.get("touched_students"), "touched_students")
    result: dict[int, TouchedStudent] = {}
    for index, record in enumerate(records):
        label = f"student_term_sections.touched_students[{index}]"
        student_id = record.get("student_id")
        if isinstance(student_id, bool) or not isinstance(student_id, int):
            raise TimetableDeltaError(f"{label}.student_id must be an integer.")
        if student_id in result:
            raise TimetableDeltaError("A touched-student record is duplicated.")
        sets: dict[str, set[SectionKey]] = {}
        for field in ("base_sections", "target_sections"):
            rows = _record_list(record.get(field), f"{label}.{field}")
            keys: set[SectionKey] = set()
            for target_index, target in enumerate(rows):
                key = _section_key(target, f"{label}.{field}[{target_index}]")
                if key in keys:
                    raise TimetableDeltaError(
                        f"A touched-student record has a duplicate {field} section key."
                    )
                keys.add(key)
            sets[field] = keys
        if sets["base_sections"] == sets["target_sections"]:
            raise TimetableDeltaError("A touched-student record has no registrar snapshot change.")
        result[student_id] = TouchedStudent(
            expected={
                field: record[f"expected_{field}"] for field in ("program", "section", "status")
            },
            base_sections=frozenset(sets["base_sections"]),
            target_sections=frozenset(sets["target_sections"]),
        )
    return result


def _current_links(term: Term) -> dict[int, set[SectionKey]]:
    """The scraped registrations of the term, by student."""

    result: dict[int, set[SectionKey]] = defaultdict(set)
    for student_id, *label in (
        real_sections.links_of_term(*term)
        .filter(source=REGISTRAR_SOURCE)
        .values_list(
            "student_id",
            "term_section__course_code",
            "term_section__course_number",
            "term_section__section",
        )
    ):
        result[student_id].add(normalise_section_key(*label))
    return dict(result)


def _capture_scoped_state(
    term: Term,
    *,
    current_state: Mapping[str, Any],
    touched: Mapping[int, TouchedStudent],
) -> dict[str, Any]:
    links = [
        record
        for record in current_state["student_term_sections"]
        if record["source"] == REGISTRAR_SOURCE
    ]
    relevant_keys = {_section_key(record, "registration") for record in links}
    for target in touched.values():
        relevant_keys.update(target.base_sections)
        relevant_keys.update(target.target_sections)
    return canonical_state_document(
        term,
        sections=(
            record
            for record in current_state["sections"]
            if _section_key(record, "scoped section") in relevant_keys
        ),
        programs=(
            record
            for record in current_state["programs"]
            if _section_key(record, "scoped program") in relevant_keys
            and record.get("assignment_source") == "import"
        ),
        meetings=(
            record
            for record in current_state["meetings"]
            if _section_key(record, "scoped meeting") in relevant_keys
        ),
        student_term_sections=links,
    )


def _expected_student_operations(
    touched: Mapping[int, TouchedStudent],
    current_links: Mapping[int, set[SectionKey]],
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    additions: list[dict[str, Any]] = []
    removals: list[dict[str, Any]] = []
    for student_id, target in touched.items():
        current_keys = current_links.get(student_id, set())
        additions.extend(
            registrar_link(student_id, key) for key in target.target_sections - current_keys
        )
        removals.extend(
            registrar_link(student_id, key) for key in current_keys - target.target_sections
        )
    return _sorted_records(additions), _sorted_records(removals)


def _assert_exact_records(
    actual: Iterable[Mapping[str, Any]],
    expected: Iterable[Mapping[str, Any]],
    *,
    label: str,
) -> None:
    actual_sorted = _sorted_records(actual)
    expected_sorted = _sorted_records(expected)
    if actual_sorted != expected_sorted:
        raise TimetableDeltaError(
            f"Artifact {label} do not exactly match the locked production base-to-target diff."
        )


def _validate_touched_students(
    touched: Mapping[int, TouchedStudent], roster: Mapping[int, Mapping[str, str]]
) -> None:
    unknown = sum(student_id not in roster for student_id in touched)
    if unknown:
        raise TimetableDeltaError(
            f"Artifact references {unknown} unknown production student record(s)."
        )
    mismatched = sum(
        any(roster[student_id][field] != value for field, value in one.expected.items())
        for student_id, one in touched.items()
    )
    if mismatched:
        raise TimetableDeltaError(
            "Touched-student programme/cohort/status does not match production for "
            f"{mismatched} record(s)."
        )


def _expected_operations(
    *,
    section_index: Mapping[SectionKey, dict[str, Any]],
    current_sections: Mapping[SectionKey, TermSection],
    programme_additions: list[ProgramKey],
    programme_updates: list[ProgramKey],
    meeting_additions: list[dict[str, Any]],
    meeting_updates: list[dict[str, Any]],
    meeting_removals: list[dict[str, Any]],
    student_additions: list[dict[str, Any]],
    student_removals: list[dict[str, Any]],
    touched: Mapping[int, TouchedStudent],
) -> dict[str, int]:
    created = len(set(section_index) - set(current_sections))
    return {
        "sections_created": created,
        "sections_updated": len(section_index) - created,
        "section_upserts": len(section_index),
        "programs_added": len(programme_additions),
        "programs_updated": len(programme_updates),
        "meetings_added": len(meeting_additions),
        "meetings_updated": len(meeting_updates),
        "meetings_removed": len(meeting_removals),
        "students_replaced": len(touched),
        "students_left_with_none": sum(not one.target_sections for one in touched.values()),
        "student_term_sections_added": len(student_additions),
        "student_term_sections_removed": len(student_removals),
    }


def _stored_programmes(
    sections: Mapping[SectionKey, TermSection],
) -> dict[SectionKey, dict[str, str]]:
    """The programmes these sections have here, each with where it comes from."""

    key_by_id = {section.id: key for key, section in sections.items()}
    stored: dict[SectionKey, dict[str, str]] = defaultdict(dict)
    for section_id, program, source in TermSectionProgram.objects.filter(
        term_section_id__in=key_by_id
    ).values_list("term_section_id", "program", "assignment_source"):
        stored[key_by_id[section_id]][normalize_section_program(program)] = source
    return stored


def _file_programmes(
    section_index: Mapping[SectionKey, dict[str, Any]],
) -> dict[SectionKey, set[str]]:
    return {
        key: {program["program_code"] for program in record["programs"]}
        for key, record in section_index.items()
    }


def _programme_operations(
    section_index: Mapping[SectionKey, dict[str, Any]],
    current_sections: Mapping[SectionKey, TermSection],
) -> tuple[list[ProgramKey], list[ProgramKey]]:
    """The programmes that sections take from the file: those they have not, and those that only
    their students had given them.

    A section with a programme of its own here takes none, and there the file has to have what
    production has: what an import or a person gave a section online is never changed by a file.
    """

    stored = _stored_programmes(
        {key: section for key, section in current_sections.items() if key in section_index}
    )
    additions: list[ProgramKey] = []
    updates: list[ProgramKey] = []
    mismatched = 0
    for key, offered in _file_programmes(section_index).items():
        own = {one: source for one, source in stored[key].items() if source != "observed"}
        if own:
            mismatched += offered != {one for one, source in own.items() if source == "import"}
            continue
        additions.extend((key, one) for one in sorted(offered - stored[key].keys()))
        updates.extend((key, one) for one in sorted(offered & stored[key].keys()))
    if mismatched:
        raise TimetableDeltaError(
            f"{mismatched} section(s) of the file have other programmes than an import or a "
            "person gave them here."
        )
    return additions, updates


def _predict_programmes(
    *,
    section_index: Mapping[SectionKey, dict[str, Any]],
    current_sections: Mapping[SectionKey, TermSection],
    touched: Mapping[int, TouchedStudent],
    current_links: Mapping[int, set[SectionKey]],
) -> tuple[dict[SectionKey, set[str]], int, int]:
    """The programmes that each section with a changed registration has in the end, and how many
    observed ones that adds and removes.

    An observed one is a programme of the section's students that nothing else gives it, as
    ``reconcile_observed_section_programs`` rebuilds them once the registrations are written.
    """

    affected_keys = {
        key
        for student_id, target in touched.items()
        for key in current_links.get(student_id, set()) | target.target_sections
    }
    affected_existing = {
        key: current_sections[key] for key in affected_keys if key in current_sections
    }
    section_key_by_id = {int(section.id): key for key, section in affected_existing.items()}
    registrations: dict[SectionKey, set[int]] = {key: set() for key in affected_keys}
    for section_id, student_id in StudentTermSection.objects.filter(
        term_section_id__in=section_key_by_id
    ).values_list("term_section_id", "student_id"):
        registrations[section_key_by_id[int(section_id)]].add(int(student_id))
    for student_id, target in touched.items():
        for key in current_links.get(student_id, set()):
            registrations[key].discard(student_id)
        for key in target.target_sections:
            registrations[key].add(student_id)
    program_by_student = {
        int(student_id): normalize_section_program(program)
        for student_id, program in Student.objects.filter(
            student_id__in=set().union(*registrations.values())
        ).values_list("student_id", "program")
    }
    stored = _stored_programmes(affected_existing)
    from_the_file = _file_programmes(section_index)
    final: dict[SectionKey, set[str]] = {}
    added = removed = 0
    for key, student_ids in registrations.items():
        own = from_the_file.get(key, set()) | {
            one for one, source in stored[key].items() if source != "observed"
        }
        wanted = {program_by_student.get(student_id, "") for student_id in student_ids}
        desired = wanted - own - {""}
        observed = stored[key].keys() - own
        added += len(desired - observed)
        removed += len(observed - desired)
        final[key] = own | desired
    return final, added, removed


def _assert_board_eligibility(
    *,
    current_sections: Mapping[SectionKey, TermSection],
    final_programs: Mapping[SectionKey, set[str]],
) -> None:
    section_by_id = {
        int(section.id): key for key, section in current_sections.items() if key in final_programs
    }
    placements = SectionPlacement.objects.filter(term_section_id__in=section_by_id).select_related(
        "board"
    )
    visibility = BoardSectionVisibility.objects.filter(
        term_section_id__in=section_by_id
    ).select_related("board")

    def assert_reference(reference: Any) -> None:
        key = section_by_id[int(reference.term_section_id)]
        board_program = normalize_section_program(reference.board.program)
        if board_program and board_program not in final_programs[key]:
            raise TimetableDeltaError(
                "Observed-membership reconciliation would make a placed/visible "
                f"section ineligible for board programme {board_program}: {key!r}."
            )

    for placement in placements:
        assert_reference(placement)
    for visible_section in visibility:
        assert_reference(visible_section)


def _assert_placed_meetings_preserved(
    *,
    section_index: Mapping[SectionKey, dict[str, Any]],
    current_sections: Mapping[SectionKey, TermSection],
) -> None:
    target_slots_by_id: dict[int, set[tuple[str, str, str, str]]] = {}
    for section_key, target in section_index.items():
        section = current_sections.get(section_key)
        if section is None or target.get("meeting_mode") != "replace":
            continue
        target_slots_by_id[int(section.id)] = {
            (
                meeting["day"],
                meeting["start_time"],
                meeting["end_time"],
                meeting["room"],
            )
            for meeting in (_nested_meeting_record(section_key, row) for row in target["meetings"])
        }
    if not target_slots_by_id:
        return
    stale_count = 0
    for placement in SectionPlacement.objects.filter(term_section_id__in=target_slots_by_id).only(
        "term_section_id", "day", "start_time", "end_time", "room"
    ):
        slot = (
            str(placement.day or ""),
            str(placement.start_time or ""),
            str(placement.end_time or ""),
            str(placement.room or ""),
        )
        if slot not in target_slots_by_id[int(placement.term_section_id)]:
            stale_count += 1
    if stale_count:
        raise TimetableDeltaError(
            f"Meeting replacement would invalidate {stale_count} existing section placement(s)."
        )


def _validate_section_scope(
    *,
    section_index: Mapping[SectionKey, dict[str, Any]],
    current_sections: Mapping[SectionKey, TermSection],
    current_links: Mapping[int, set[SectionKey]],
    touched: Mapping[int, TouchedStudent],
) -> None:
    available = set(current_sections) | set(section_index)
    targets = {student_id: target.target_sections for student_id, target in touched.items()}
    target_touched_keys: set[SectionKey] = set().union(*targets.values())
    unresolved = sorted(target_touched_keys - available)
    if unresolved:
        raise TimetableDeltaError(
            f"Touched student target references unknown section(s): {unresolved[:10]!r}."
        )
    # Student by student: one who leaves a section takes nobody else out of it.
    final_scope_keys: set[SectionKey] = set().union(*{**current_links, **targets}.values())
    unreferenced_existing = sorted(
        key for key in section_index if key in current_sections and key not in final_scope_keys
    )
    if unreferenced_existing:
        raise TimetableDeltaError(
            "Existing section upserts must be referenced by the final production "
            f"scraper scope: {unreferenced_existing[:10]!r}."
        )
    orphan_new = sorted(
        key
        for key in section_index
        if key not in current_sections and key not in target_touched_keys
    )
    if orphan_new:
        raise TimetableDeltaError(
            "New sections require an explicit touched-student target reference: "
            f"{orphan_new[:10]!r}."
        )


def _section_target_metadata_matches(
    section: TermSection,
    record: Mapping[str, Any],
) -> bool:
    return (
        str(section.source_tag or ""),
        str(section.course_name or ""),
        section.available_capacity,
        section.registered_count,
    ) == (
        _nonblank(record.get("source_tag"), "section.source_tag"),
        _text(record.get("course_name"), "section.course_name"),
        record.get("available_capacity"),
        record.get("registered_count"),
    )


def _verify_already_applied_target(
    loaded: LoadedDelta,
    *,
    current_state: Mapping[str, Any],
) -> str:
    """Prove that the term is exactly as the file wants it. Says what differs where it is not."""

    document = loaded.document
    section_index = _artifact_section_index(document)
    current_sections = _current_section_index(loaded.term)
    touched = _touched_student_targets(document)
    _validate_touched_students(touched, current_student_roster())
    current_links = _current_links(loaded.term)
    stale_touched = sum(
        current_links.get(student_id, set()) != set(target.target_sections)
        for student_id, target in touched.items()
    )
    if stale_touched:
        raise TimetableDeltaError(
            f"{stale_touched} student(s) of the file are registered in other sections."
        )
    _validate_section_scope(
        section_index=section_index,
        current_sections=current_sections,
        current_links=current_links,
        touched=touched,
    )
    missing_sections = sum(key not in current_sections for key in section_index)
    metadata_mismatches = sum(
        key in current_sections
        and not _section_target_metadata_matches(current_sections[key], record)
        for key, record in section_index.items()
    )
    if missing_sections or metadata_mismatches:
        raise TimetableDeltaError(
            f"{missing_sections + metadata_mismatches} section(s) of the file differ."
        )
    if any(_programme_operations(section_index, current_sections)):
        raise TimetableDeltaError("The programmes of its sections differ.")
    meeting_ops = _expected_meeting_operations(section_index, current_sections)
    if any(meeting_ops):
        raise TimetableDeltaError("The times of its sections differ.")
    _assert_placed_meetings_preserved(
        section_index=section_index,
        current_sections=current_sections,
    )
    scoped_state = _capture_scoped_state(
        loaded.term,
        current_state=current_state,
        touched=touched,
    )
    result_digest = state_sha256(scoped_state)
    if result_digest != _sha256(document["target"]["state_sha256"], "target.state_sha256"):
        raise TimetableDeltaError("A section or a registration outside the file differs.")
    if state_counts(scoped_state) != document["target"]["scoped_counts"]:
        raise TimetableDeltaError("The counts of the file are not those of its own target.")
    final_programs, observed_added, observed_removed = _predict_programmes(
        section_index=section_index,
        current_sections=current_sections,
        touched=touched,
        current_links=current_links,
    )
    if observed_added or observed_removed:
        raise TimetableDeltaError("The observed programmes of its sections are not rebuilt.")
    _assert_board_eligibility(
        current_sections=current_sections,
        final_programs=final_programs,
    )
    return result_digest


def _build_delta_plan(
    loaded: LoadedDelta,
    *,
    current_state: Mapping[str, Any],
    current_digest: str,
) -> DeltaPlan:
    """Work the file out once more against the term, which is as its baseline had it."""

    document = loaded.document
    if document["base"]["counts"] != state_counts(current_state):
        raise TimetableDeltaError("Production timetable base-state counts are stale.")
    section_index = _artifact_section_index(document)
    current_sections = _current_section_index(loaded.term)
    programme_additions, programme_updates = _programme_operations(section_index, current_sections)
    touched = _touched_student_targets(document)
    roster = current_student_roster()
    written = read_at(document["base"]["baseline"]["exported_at_utc"])
    read_since = sum(one["portal_read_at"] > written for one in roster.values())
    if read_since:
        raise TimetableDeltaError(
            f"{read_since} student(s) were read from the portal here after the baseline was "
            "written. Export a new baseline and make the file again."
        )
    _validate_touched_students(touched, roster)
    basis_digest, basis_counts = observed_basis(current_state, roster)
    expected_basis = _sha256(
        document["base"].get("observed_basis_sha256"),
        "base.observed_basis_sha256",
    )
    if basis_digest != expected_basis:
        raise TimetableDeltaError(
            "A student who is registered in the term has another programme here than when the "
            "baseline was written. Export a new baseline and make the file again."
        )
    if document["base"].get("observed_basis_counts") != basis_counts:
        raise TimetableDeltaError("Observed-basis counts do not match production.")
    scoped_state = _capture_scoped_state(
        loaded.term,
        current_state=current_state,
        touched=touched,
    )
    if state_sha256(scoped_state) != _sha256(
        document["base"].get("scoped_state_sha256"),
        "base.scoped_state_sha256",
    ):
        raise TimetableDeltaError("Production registrar scoped-state digest is stale.")
    if document["base"].get("scoped_counts") != state_counts(scoped_state):
        raise TimetableDeltaError("Production registrar scoped counts are stale.")
    current_links = _current_links(loaded.term)
    stale_students = sorted(
        student_id
        for student_id, target in touched.items()
        if current_links.get(student_id, set()) != set(target.base_sections)
    )
    if stale_students:
        raise TimetableDeltaError(
            "Touched-student base section set does not match production for "
            f"{len(stale_students)} record(s)."
        )
    _validate_section_scope(
        section_index=section_index,
        current_sections=current_sections,
        current_links=current_links,
        touched=touched,
    )

    meeting_additions, meeting_updates, meeting_removals = _expected_meeting_operations(
        section_index, current_sections
    )
    _assert_exact_records(
        document["meetings"]["additions"], meeting_additions, label="meeting additions"
    )
    _assert_exact_records(document["meetings"]["updates"], meeting_updates, label="meeting updates")
    _assert_exact_records(
        document["meetings"]["removals"], meeting_removals, label="meeting removals"
    )
    _assert_placed_meetings_preserved(
        section_index=section_index,
        current_sections=current_sections,
    )

    student_additions, student_removals = _expected_student_operations(touched, current_links)
    operations = _expected_operations(
        section_index=section_index,
        current_sections=current_sections,
        programme_additions=programme_additions,
        programme_updates=programme_updates,
        meeting_additions=meeting_additions,
        meeting_updates=meeting_updates,
        meeting_removals=meeting_removals,
        student_additions=student_additions,
        student_removals=student_removals,
        touched=touched,
    )
    if document["expected_operations"] != operations:
        raise TimetableDeltaError(
            "Artifact expected operation counts do not match the locked production plan."
        )
    final_programs, observed_added, observed_removed = _predict_programmes(
        section_index=section_index,
        current_sections=current_sections,
        touched=touched,
        current_links=current_links,
    )
    _assert_board_eligibility(
        current_sections=current_sections,
        final_programs=final_programs,
    )
    return DeltaPlan(
        operations=operations,
        base_state_sha256=current_digest,
        programmes=(*programme_additions, *programme_updates),
        observed_programs_added=observed_added,
        observed_programs_removed=observed_removed,
    )


def _validate_operator_expectations(
    *,
    loaded: LoadedDelta,
    plan: DeltaPlan,
    expected_artifact_sha256: str | None,
    expected_base_state_sha256: str | None,
    expected_operations: Mapping[str, int] | None,
    apply: bool,
) -> None:
    if not apply:
        if expected_artifact_sha256 is not None and (
            _sha256(expected_artifact_sha256, "expected artifact SHA-256") != loaded.sha256
        ):
            raise TimetableDeltaError("Artifact SHA-256 expectation does not match the file.")
        return
    if expected_artifact_sha256 is None:
        raise TimetableDeltaError("--apply requires --expect-sha256.")
    if _sha256(expected_artifact_sha256, "expected artifact SHA-256") != loaded.sha256:
        raise TimetableDeltaError("Artifact SHA-256 expectation does not match the file.")
    if expected_base_state_sha256 is None:
        raise TimetableDeltaError("--apply requires --expect-base-state-sha256.")
    if _sha256(expected_base_state_sha256, "expected base-state SHA-256") != plan.base_state_sha256:
        raise TimetableDeltaError("Base-state SHA-256 expectation does not match production.")
    if expected_operations is None or set(expected_operations) != set(EXPECTED_OPERATION_KEYS):
        raise TimetableDeltaError("--apply requires one --expect-count for every operation key.")
    normalized: dict[str, int] = {}
    for key, value in expected_operations.items():
        if isinstance(value, bool) or not isinstance(value, int) or value < 0:
            raise TimetableDeltaError(f"Expected count {key!r} must be non-negative.")
        normalized[key] = value
    if normalized != plan.operations:
        raise TimetableDeltaError("Operator expected counts do not match the locked plan.")


def _validate_already_applied_expectations(
    *,
    loaded: LoadedDelta,
    expected_artifact_sha256: str | None,
    expected_base_state_sha256: str | None,
    expected_operations: Mapping[str, int] | None,
    apply: bool,
) -> None:
    if expected_artifact_sha256 is not None and (
        _sha256(expected_artifact_sha256, "expected artifact SHA-256") != loaded.sha256
    ):
        raise TimetableDeltaError("Artifact SHA-256 expectation does not match the file.")
    if not apply:
        return
    if expected_artifact_sha256 is None:
        raise TimetableDeltaError("--apply requires --expect-sha256.")
    if expected_base_state_sha256 is None:
        raise TimetableDeltaError("--apply requires --expect-base-state-sha256.")
    artifact_base = _sha256(
        loaded.document["base"]["state_sha256"],
        "base.state_sha256",
    )
    if (
        _sha256(
            expected_base_state_sha256,
            "expected base-state SHA-256",
        )
        != artifact_base
    ):
        raise TimetableDeltaError(
            "Base-state SHA-256 expectation does not match the artifact's original base."
        )
    if expected_operations is None or set(expected_operations) != set(EXPECTED_OPERATION_KEYS):
        raise TimetableDeltaError("--apply requires one --expect-count for every operation key.")
    normalized: dict[str, int] = {}
    for key, value in expected_operations.items():
        normalized[key] = _nonnegative_integer(value, f"Expected count {key!r}")
    if normalized != loaded.document["expected_operations"]:
        raise TimetableDeltaError(
            "Operator expected counts do not match the artifact's original operation counts."
        )


def _apply_section_upserts(
    loaded: LoadedDelta,
    *,
    now: str,
) -> dict[SectionKey, TermSection]:
    current = _current_section_index(loaded.term)
    provenance = f"timetable_delta:{loaded.sha256[:16]}"
    for key, record in _artifact_section_index(loaded.document).items():
        section = current.get(key)
        values = {
            "source_tag": _nonblank(record.get("source_tag"), "section.source_tag"),
            "course_name": _text(record.get("course_name"), "section.course_name"),
            "available_capacity": record.get("available_capacity"),
            "registered_count": record.get("registered_count"),
            "course_code": key[0],
            "course_number": key[1],
            "course_key": derived_course_key(key[0], key[1]),
            "section": key[2],
            "updated_at": now,
        }
        if section is None:
            section = TermSection.objects.create(
                academic_year=loaded.term.year,
                term=loaded.term.term,
                source_file=provenance,
                created_at=now,
                **values,
            )
            current[key] = section
        else:
            for field, value in values.items():
                setattr(section, field, value)
            section.save(update_fields=[*values])
    return current


def _apply_programmes(
    programmes: Iterable[ProgramKey], sections: Mapping[SectionKey, TermSection]
) -> None:
    """One that the section's students had given it becomes its own, in the same row."""

    TermSectionProgram.objects.bulk_create(
        [
            TermSectionProgram(
                term_section=sections[key], program=program, assignment_source="import"
            )
            for key, program in programmes
        ],
        update_conflicts=True,
        unique_fields=["term_section", "program"],
        update_fields=["assignment_source"],
    )


def _apply_meeting_targets(
    document: Mapping[str, Any],
    sections: Mapping[SectionKey, TermSection],
    *,
    now: str,
) -> None:
    for section_key, target_section in _artifact_section_index(document).items():
        if target_section.get("meeting_mode") == "preserve":
            continue
        section = sections[section_key]
        desired_records = [
            _nested_meeting_record(section_key, row) for row in target_section["meetings"]
        ]
        desired = {_meeting_key(row, "target meeting"): row for row in desired_records}
        existing_rows = list(TermSectionMeeting.objects.filter(term_section=section))
        existing = {
            _meeting_key(_meeting_record(section_key, row), "current meeting"): row
            for row in existing_rows
        }
        had = {(row.day, row.start_time, row.end_time) for row in existing_rows}
        brought = {(row["day"], row["start_time"], row["end_time"]) for row in desired_records}
        if section.closed and brought - had:  # new times: the registrar opened it again
            section.closed = False
            section.save(update_fields=["closed"])
        remove_ids = [row.id for key, row in existing.items() if key not in desired]
        if remove_ids:
            TermSectionMeeting.objects.filter(id__in=remove_ids).delete()
        for key, record in desired.items():
            row = existing.get(key)
            if row is None:
                TermSectionMeeting.objects.create(
                    term_section=section,
                    **{field: record[field] for field in MEETING_FIELDS},
                    created_at=now,
                    updated_at=now,
                )
                continue
            if row.building != record["building"] or row.floor_wing != record["floor_wing"]:
                row.building = record["building"]
                row.floor_wing = record["floor_wing"]
                row.updated_at = now
                row.save(update_fields=["building", "floor_wing", "updated_at"])


def _apply_student_targets(
    loaded: LoadedDelta,
    sections: Mapping[SectionKey, TermSection],
    *,
    now: str,
) -> set[int]:
    touched = _touched_student_targets(loaded.document)
    touched_section_ids: set[int] = set()
    for student_id, target in touched.items():
        existing_rows = list(
            real_sections.links_of_term(*loaded.term)
            .filter(student_id=student_id, source=REGISTRAR_SOURCE)
            .select_related("term_section")
        )
        existing = {
            normalise_section_key(
                row.term_section.course_code,
                row.term_section.course_number,
                row.term_section.section,
            ): row
            for row in existing_rows
        }
        touched_section_ids.update(int(row.term_section_id) for row in existing_rows)
        remove_ids = [row.id for key, row in existing.items() if key not in target.target_sections]
        if remove_ids:
            StudentTermSection.objects.filter(id__in=remove_ids).delete()
        for key in target.target_sections:
            section = sections[key]
            touched_section_ids.add(int(section.id))
            if key in existing:
                continue
            StudentTermSection.objects.create(
                student_id=student_id,
                academic_year=loaded.term.year,
                term=loaded.term.term,
                source=REGISTRAR_SOURCE,
                term_section=section,
                created_at=now,
                updated_at=now,
            )
    return touched_section_ids


def _assert_postconditions(loaded: LoadedDelta) -> str:
    document = loaded.document
    touched = _touched_student_targets(document)
    section_index = _artifact_section_index(document)
    current_sections = _current_section_index(loaded.term)
    current_links = _current_links(loaded.term)
    stale = [
        student_id
        for student_id, target in touched.items()
        if current_links.get(student_id, set()) != set(target.target_sections)
    ]
    if stale:
        raise TimetableDeltaError(
            f"Postcondition failed for {len(stale)} touched-student record(s)."
        )
    if any(_programme_operations(section_index, current_sections)):
        raise TimetableDeltaError("Postcondition failed: pending programme operations remain.")
    meeting_ops = _expected_meeting_operations(section_index, current_sections)
    if any(meeting_ops):
        raise TimetableDeltaError(
            "Postcondition failed: pending section-meeting operations remain."
        )
    student_ops = _expected_student_operations(touched, current_links)
    if any(student_ops):
        raise TimetableDeltaError(
            "Postcondition failed: pending student-relationship operations remain."
        )
    for key, record in section_index.items():
        if not _section_target_metadata_matches(current_sections[key], record):
            raise TimetableDeltaError(f"Postcondition failed for section metadata {key!r}.")
    scoped_state = _capture_scoped_state(
        loaded.term,
        current_state=capture_current_timetable_state(loaded.term),
        touched=touched,
    )
    result_digest = state_sha256(scoped_state)
    expected_digest = _sha256(document["target"]["state_sha256"], "target.state_sha256")
    if result_digest != expected_digest:
        raise TimetableDeltaError(
            "Postcondition failed: effective target scoped-state digest does not match."
        )
    if document["target"].get("scoped_counts") != state_counts(scoped_state):
        raise TimetableDeltaError("Postcondition failed: effective scoped counts differ.")
    _final_programs, observed_added, observed_removed = _predict_programmes(
        section_index=section_index,
        current_sections=current_sections,
        touched=touched,
        current_links=current_links,
    )
    if observed_added or observed_removed:
        raise TimetableDeltaError("Postcondition failed: observed memberships are not reconciled.")
    return result_digest


def import_timetable_delta_artifact(
    artifact_path: str | Path,
    *,
    apply: bool = False,
    expected_artifact_sha256: str | None = None,
    expected_base_state_sha256: str | None = None,
    expected_operations: Mapping[str, int] | None = None,
) -> dict[str, Any]:
    """Preview or atomically apply the guarded timetable file of one term."""

    if not isinstance(apply, bool):
        raise TimetableDeltaError("apply must be a boolean.")
    loaded = load_timetable_delta(artifact_path)
    term = loaded.term
    running, following = real_sections.open_terms()
    if term not in (running, following):
        raise TimetableDeltaError(
            f"This file is of {term}. Only {running}, which is running here, and {following}, which "
            "comes next, take a file: a term that is over stays as it was."
        )
    scope = {"academic_year": term.year, "term": term.term, "source": REGISTRAR_SOURCE}
    with section_snapshot_operation_guard(blocking=False) as acquired:
        if not acquired:
            raise TimetableDeltaError(
                "Another section snapshot operation is running; retry after it finishes."
            )
        with transaction.atomic():
            _take_database_import_lock()
            _lock_current_timetable_state(term, _artifact_touched_student_ids(loaded.document))
            _assert_current_migration_state(loaded.document)
            current_state = capture_current_timetable_state(term)
            current_digest = state_sha256(current_state)
            artifact_base_digest = _sha256(
                loaded.document["base"]["state_sha256"],
                "base.state_sha256",
            )
            if current_digest != artifact_base_digest:
                try:
                    result_digest = _verify_already_applied_target(
                        loaded, current_state=current_state
                    )
                except TimetableDeltaError as exc:
                    # ``exc`` says what is not as the file wants it (``--traceback`` shows it). Of a
                    # file that is not applied yet that is its own work, not what changed here.
                    raise TimetableDeltaError(
                        f"Term {term} is neither as the baseline has it nor as this file wants it: "
                        "something of it changed here after the baseline was written. Export a new "
                        "baseline and make the file again."
                    ) from exc
                _validate_already_applied_expectations(
                    loaded=loaded,
                    expected_artifact_sha256=expected_artifact_sha256,
                    expected_base_state_sha256=expected_base_state_sha256,
                    expected_operations=expected_operations,
                    apply=apply,
                )
                zero_pending = {key: 0 for key in EXPECTED_OPERATION_KEYS}
                return {
                    "mode": "already_applied",
                    "already_applied": True,
                    "writes_performed": False,
                    "base_state_match": False,
                    "target_state_match": True,
                    "artifact_sha256": loaded.sha256,
                    "base_state_sha256": artifact_base_digest,
                    "current_state_sha256": current_digest,
                    "operations": dict(loaded.document["expected_operations"]),
                    "pending_operations": zero_pending,
                    "touched_students": len(_artifact_touched_student_ids(loaded.document)),
                    "scope": scope,
                    "observed_programs_predicted_added": 0,
                    "observed_programs_predicted_removed": 0,
                    "internal_postcondition_zero_pending_operations": True,
                    "result_state_sha256": result_digest,
                }
            plan = _build_delta_plan(
                loaded,
                current_state=current_state,
                current_digest=current_digest,
            )
            _validate_operator_expectations(
                loaded=loaded,
                plan=plan,
                expected_artifact_sha256=expected_artifact_sha256,
                expected_base_state_sha256=expected_base_state_sha256,
                expected_operations=expected_operations,
                apply=apply,
            )
            result_digest = ""
            if apply:
                section_count_before = real_sections.of_term(*term).count()
                now = datetime.now(UTC).isoformat()
                sections = _apply_section_upserts(loaded, now=now)
                _apply_programmes(plan.programmes, sections)
                _apply_meeting_targets(loaded.document, sections, now=now)
                touched_section_ids = _apply_student_targets(loaded, sections, now=now)
                if touched_section_ids:
                    reconcile_observed_section_programs(touched_section_ids)
                section_count_after = real_sections.of_term(*term).count()
                if (
                    section_count_after
                    != section_count_before + plan.operations["sections_created"]
                ):
                    raise TimetableDeltaError(
                        "Section-count postcondition failed; all changes were rolled back."
                    )
                result_digest = _assert_postconditions(loaded)
            return {
                "mode": "applied" if apply else "dry_run",
                "already_applied": False,
                "writes_performed": bool(apply),
                "base_state_match": True,
                "target_state_match": bool(apply),
                "artifact_sha256": loaded.sha256,
                "base_state_sha256": plan.base_state_sha256,
                "current_state_sha256": current_digest,
                "operations": plan.operations,
                "pending_operations": (
                    {key: 0 for key in EXPECTED_OPERATION_KEYS} if apply else dict(plan.operations)
                ),
                "touched_students": plan.operations["students_replaced"],
                "scope": scope,
                "observed_programs_predicted_added": plan.observed_programs_added,
                "observed_programs_predicted_removed": plan.observed_programs_removed,
                "internal_postcondition_zero_pending_operations": bool(apply),
                "result_state_sha256": result_digest,
            }
