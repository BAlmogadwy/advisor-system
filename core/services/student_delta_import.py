"""Dry-run or atomically apply a student delta (see ``core.services.student_delta``).

Under one transaction the importer takes the section-operation guard, a
non-blocking PostgreSQL advisory lock and bounded write-blocking table locks,
then recomputes every touched student's canonical record from production:

* all of them still match the baseline -> the plan is built (and applied with
  ``apply=True``, pinned to the artifact SHA, the base-state digest and every
  operation count);
* all of them already match the target -> ``mode=already_applied``, zero writes;
* anything else -> refused, nothing written: export a new baseline and delta.

It never deletes a student, never touches an account or a user scope, never
changes an existing course or advisor row, and leaves a stored advisor id alone
unless that student's advisor actually changes.

Whose name each advisor's is, production's own list of people says
(``core.services.people_names``), in any spelling. Every record is then read with
the full name that advisor has here, and so are the target fingerprints. A name
nobody has is a new person. Whoever is no advisor yet, also a teacher who is
already here, gets a NEW id above every numeric id that production stores anywhere
(advisor rows, students, user scopes), so it can never inherit an existing
account's students. Where something does not fit, nothing is written before the
operator has said whether it is the same person.
"""

from __future__ import annotations

import hashlib
from collections import defaultdict
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

from django.contrib.auth import get_user_model
from django.db import DatabaseError, connection, transaction

from core.models import (
    AcademicAdvisor,
    Course,
    Instructor,
    Person,
    PersonName,
    Student,
    StudentCourse,
    UserScope,
)
from core.services import people_names
from core.services.advisor_names import advisor_display_name
from core.services.advisors import upsert_academic_advisor
from core.services.people_names import ADVISOR, ANOTHER, QUESTION, name_key
from core.services.section_snapshot_guard import section_snapshot_operation_guard
from core.services.student_delta import (
    CANONICALIZATION_VERSION,
    COURSE_CATALOGUE_FIELDS,
    COURSE_ROW_FIELDS,
    DELTA_SCHEMA_VERSION,
    EXCLUDED_PAYLOADS,
    EXPORTER_VERSION,
    MAX_ARTIFACT_BYTES,
    RECORD_SCHEMA_VERSION,
    RECORD_STUDENT_KEYS,
    STUDENT_FIELDS,
    STUDENT_NULLABLE_FLOAT_FIELDS,
    STUDENT_NULLABLE_INT_FIELDS,
    STUDENT_NULLABLE_TEXT_FIELDS,
    STUDENT_TEXT_FIELDS,
    TRANSCRIPT_STATUSES,
    UNRESOLVED_ADVISOR_PREFIX,
    StudentDeltaError,
    base_state_sha256,
    checked_read_at,
    database_migration_metadata,
    exact_keys,
    in_scope,
    is_numeric_advisor_id,
    is_sha256,
    iter_database_records,
    load_canonical_json,
    record_fingerprint,
    strict_int,
    validate_migrations,
)
from core.services.timetable_delta import read_at

EXPECTED_OPERATION_KEYS = (
    "students_created",
    "students_updated",
    "student_courses_created",
    "student_courses_updated",
    "student_courses_deleted",
    "courses_created",
    "advisors_created",
    "people_created",
    "students_advisor_changed",
    "students_advisor_without_account",
)
SUMMARY_KEYS = (
    "students_new",
    "students_changed",
    "students_unchanged",
    "students_read_later_in_production",
    "students_out_of_scope",
    "students_production_only",
)
_TRANSCRIPT_UPDATE_FIELDS = ("programme_term", "status", "grade", "mark", "actual_term")
_POSTGRES_ADVISORY_LOCK_KEY = 0x41535631444C5441  # "ASV1DLTA"
_POSTGRES_LOCK_TIMEOUT = "5s"
_CHUNK = 500


@dataclass(frozen=True)
class LoadedStudentDelta:
    path: Path
    sha256: str
    document: dict[str, Any]


# --------------------------------------------------------------------------- validation


def _nullable(value: object, kind: type, label: str) -> None:
    if value is None:
        return
    if isinstance(value, bool) or not isinstance(value, kind):
        raise StudentDeltaError(f"{label} has the wrong type.")


def _validate_record(record: object, student_id: int) -> dict[str, Any]:
    record = exact_keys(record, ("schema_version", "student", "courses"), "A delta record")
    if record["schema_version"] != RECORD_SCHEMA_VERSION:
        raise StudentDeltaError("A delta record has an unsupported schema version.")
    student = exact_keys(record["student"], RECORD_STUDENT_KEYS, "A delta record's student")
    for field in STUDENT_TEXT_FIELDS:
        if not isinstance(student[field], str):
            raise StudentDeltaError(f"student.{field} must be text.")
    for field in STUDENT_NULLABLE_TEXT_FIELDS:
        _nullable(student[field], str, f"student.{field}")
    for field in STUDENT_NULLABLE_INT_FIELDS:
        _nullable(student[field], int, f"student.{field}")
    for field in STUDENT_NULLABLE_FLOAT_FIELDS:
        _nullable(student[field], float, f"student.{field}")
    advisor = student["advisor"]
    if (
        not isinstance(advisor, str)
        or advisor != advisor.strip()
        or advisor.startswith(UNRESOLVED_ADVISOR_PREFIX)
    ):
        raise StudentDeltaError("student.advisor must be a stripped name or empty.")
    if not in_scope(student_id, student["program"], student["section"]):
        raise StudentDeltaError("The delta names a student outside the publishable scope.")
    courses = record["courses"]
    if not isinstance(courses, list):
        raise StudentDeltaError("A delta record's courses must be a list.")
    previous = ""
    for row in courses:
        row = exact_keys(row, COURSE_ROW_FIELDS, "A transcript row")
        code = row["course_code"]
        if not isinstance(code, str) or not code or code != code.strip() or code <= previous:
            raise StudentDeltaError(
                "Transcript course codes must be non-blank, unpadded, unique, sorted."
            )
        previous = code
        _nullable(row["programme_term"], int, "programme_term")
        _nullable(row["mark"], float, "mark")
        if row["status"] not in TRANSCRIPT_STATUSES:
            raise StudentDeltaError("A transcript row has an unsupported status.")
        if not isinstance(row["grade"], str) or not isinstance(row["actual_term"], str):
            raise StudentDeltaError("Transcript grade and actual_term must be text.")
    return record


def _validate_document(document: dict[str, Any]) -> None:
    exact_keys(
        document,
        (
            "schema_version",
            "canonicalization",
            "record_schema_version",
            "exporter_version",
            "baseline",
            "target",
            "base_state_sha256",
            "students",
            "courses",
            "advisors",
            "summary",
            "excluded_payloads",
        ),
        "The student delta",
    )
    if (
        document["schema_version"] != DELTA_SCHEMA_VERSION
        or document["canonicalization"] != CANONICALIZATION_VERSION
        or document["record_schema_version"] != RECORD_SCHEMA_VERSION
        or document["exporter_version"] != EXPORTER_VERSION
    ):
        raise StudentDeltaError("The student delta was written by an unsupported version.")
    baseline = exact_keys(
        document["baseline"],
        ("sha256", "exported_at_utc", "database_vendor", "migrations", "student_count"),
        "delta.baseline",
    )
    if not is_sha256(baseline["sha256"]):
        raise StudentDeltaError("delta.baseline.sha256 must be a SHA-256 hex digest.")
    if not isinstance(baseline["exported_at_utc"], str) or not isinstance(
        baseline["database_vendor"], str
    ):
        raise StudentDeltaError("delta.baseline provenance fields must be text.")
    validate_migrations(baseline["migrations"], "delta.baseline.migrations")
    if strict_int(baseline["student_count"], "delta.baseline.student_count") < 0:
        raise StudentDeltaError("delta.baseline.student_count cannot be negative.")
    target = exact_keys(document["target"], ("snapshot", "migrations"), "delta.target")
    snapshot = exact_keys(
        target["snapshot"], ("sha256", "size_bytes", "modified_at_utc"), "delta.target.snapshot"
    )
    if not is_sha256(snapshot["sha256"]) or not isinstance(snapshot["modified_at_utc"], str):
        raise StudentDeltaError("delta.target.snapshot is not a snapshot fingerprint.")
    strict_int(snapshot["size_bytes"], "delta.target.snapshot.size_bytes")
    if (
        validate_migrations(target["migrations"], "delta.target.migrations")
        != baseline["migrations"]
    ):
        raise StudentDeltaError("The delta's snapshot and baseline migrations differ.")
    if not is_sha256(document["base_state_sha256"]):
        raise StudentDeltaError("delta.base_state_sha256 must be a SHA-256 hex digest.")

    students = document["students"]
    if not isinstance(students, list) or not students:
        raise StudentDeltaError("delta.students must be a non-empty list.")
    previous_id = -1
    codes: set[str] = set()
    names: set[str] = set()
    created = 0
    for item in students:
        item = exact_keys(
            item,
            ("student_id", "base_fingerprint", "target_fingerprint", "read_at", "record"),
            "A delta student",
        )
        student_id = strict_int(item["student_id"], "student_id")
        if student_id <= previous_id:
            raise StudentDeltaError("Delta students must be unique and in ascending order.")
        previous_id = student_id
        base, target_fp = item["base_fingerprint"], item["target_fingerprint"]
        if base is not None and not is_sha256(base):
            raise StudentDeltaError("base_fingerprint must be null or a SHA-256 hex digest.")
        if not is_sha256(target_fp) or base == target_fp:
            raise StudentDeltaError("target_fingerprint must be a digest that differs from base.")
        checked_read_at(item["read_at"], "read_at")
        record = _validate_record(item["record"], student_id)
        if record_fingerprint(record) != target_fp:
            raise StudentDeltaError("A delta record does not match its target fingerprint.")
        created += base is None
        codes.update(row["course_code"] for row in record["courses"])
        if record["student"]["advisor"]:
            names.add(record["student"]["advisor"])
    expected_base = base_state_sha256(
        (item["student_id"], item["base_fingerprint"]) for item in students
    )
    if document["base_state_sha256"] != expected_base:
        raise StudentDeltaError("delta.base_state_sha256 does not match its students.")

    _validate_catalogue(document["courses"], codes)
    _validate_advisors(document["advisors"], names)
    summary = exact_keys(document["summary"], SUMMARY_KEYS, "delta.summary")
    for key in SUMMARY_KEYS:
        if strict_int(summary[key], f"delta.summary.{key}") < 0:
            raise StudentDeltaError(f"delta.summary.{key} cannot be negative.")
    if summary["students_new"] != created or summary["students_changed"] != len(students) - created:
        raise StudentDeltaError("delta.summary does not match its students.")
    if document["excluded_payloads"] != list(EXCLUDED_PAYLOADS):
        raise StudentDeltaError("delta.excluded_payloads is not the supported exclusion list.")


def _validate_catalogue(courses: object, referenced: set[str]) -> None:
    if not isinstance(courses, list):
        raise StudentDeltaError("delta.courses must be a list.")
    previous = ""
    for row in courses:
        row = exact_keys(row, COURSE_CATALOGUE_FIELDS, "A delta course")
        code = row["course_code"]
        if not isinstance(code, str) or not code or code != code.strip() or code <= previous:
            raise StudentDeltaError(
                "Delta course codes must be non-blank, unpadded, unique, sorted."
            )
        previous = code
        if not isinstance(row["department"], str) or not isinstance(row["description"], str):
            raise StudentDeltaError("A delta course's department and description must be text.")
        _nullable(row["credit_hours"], int, "credit_hours")
        if not isinstance(row["is_external"], bool):
            raise StudentDeltaError("A delta course's is_external must be a boolean.")
    if {row["course_code"] for row in courses} != referenced:
        raise StudentDeltaError("delta.courses must list exactly the courses its records name.")


def _validate_advisors(advisors: object, referenced: set[str]) -> None:
    if not isinstance(advisors, list):
        raise StudentDeltaError("delta.advisors must be a list.")
    previous = ""
    for row in advisors:
        row = exact_keys(row, ("full_name", "department", "sides", "spellings"), "A delta advisor")
        name = row["full_name"]
        if not isinstance(name, str) or not name_key(name) or name != name.strip():
            raise StudentDeltaError("A delta advisor's name must be text without padding.")
        if name <= previous:
            raise StudentDeltaError("Delta advisor names must be non-blank, unique, sorted.")
        previous = name
        if not isinstance(row["department"], str):
            raise StudentDeltaError("A delta advisor's department must be text.")
        for texts in (row["sides"], row["spellings"]):
            if not isinstance(texts, list) or not all(isinstance(one, str) for one in texts):
                raise StudentDeltaError("A delta advisor's sides and spellings must be text.")
    if {row["full_name"] for row in advisors} != referenced:
        raise StudentDeltaError("delta.advisors must list exactly the advisors its records name.")


def load_student_delta(path: str | Path) -> LoadedStudentDelta:
    artifact = Path(path).expanduser().resolve()
    payload, document = load_canonical_json(
        artifact, max_bytes=MAX_ARTIFACT_BYTES, label="student delta"
    )
    _validate_document(document)
    return LoadedStudentDelta(
        path=artifact, sha256=hashlib.sha256(payload).hexdigest(), document=document
    )


# --------------------------------------------------------------------------- locks


def _take_database_import_lock() -> None:
    if connection.vendor != "postgresql":
        return
    models = (Student, StudentCourse, Course, AcademicAdvisor, UserScope, Person, PersonName)
    # A save of somebody's roles writes user_scopes and then people: here in that order too.
    first = UserScope._meta.db_table
    rest = {model._meta.db_table for model in models} | {"django_migrations"}
    tables = [first, *sorted(rest - {first})]
    quoted = ", ".join(connection.ops.quote_name(name) for name in tables)
    try:
        with connection.cursor() as cursor:
            cursor.execute("SELECT pg_try_advisory_xact_lock(%s)", [_POSTGRES_ADVISORY_LOCK_KEY])
            if not bool(cursor.fetchone()[0]):
                raise StudentDeltaError("Another student-delta import holds the transaction lock.")
            cursor.execute("SELECT set_config('lock_timeout', %s, true)", [_POSTGRES_LOCK_TIMEOUT])
            people_names.hold_the_list()  # everybody else takes it before a row
            # Identifiers come only from installed model metadata and are quoted
            # above; no artifact or operator text enters this SQL.
            cursor.execute(f"LOCK TABLE {quoted} IN SHARE ROW EXCLUSIVE MODE")  # nosec B608
    except DatabaseError as exc:
        raise StudentDeltaError(
            "Could not acquire the bounded PostgreSQL student-table locks."
        ) from exc


def _chunks(values: list[int]) -> Iterable[list[int]]:
    for start in range(0, len(values), _CHUNK):
        yield values[start : start + _CHUNK]


def _lock_touched_students(student_ids: list[int]) -> None:
    for chunk in _chunks(student_ids):
        list(
            Student.objects.select_for_update()
            .filter(student_id__in=chunk)
            .order_by("student_id")
            .values_list("student_id", flat=True)
        )


# --------------------------------------------------------------------------- whose names


@dataclass
class _NewAdvisor:
    """Somebody who has students from now on and has no number here yet."""

    programmes: set[str]
    #: Who they are already, a teacher, say.
    who: people_names.Candidate | None
    similar: tuple[str, ...]


class _Advisors:
    """Whose the advisor names of the delta are in this database."""

    def __init__(self, rows: list[dict[str, Any]], answers: Mapping[str, str]) -> None:
        #: What ``people_names`` is told about them.
        self.incoming = [
            people_names.Incoming(
                row["full_name"],
                frozenset(row["sides"]),
                people_names.programmes_in(row["department"]),
                tuple(row["spellings"]),
            )
            for row in rows
        ]
        self.answers = dict(answers)
        self.questions: list[people_names.Found] = []
        #: The delta's name -> the full name here, also of an advisor still to be made.
        self.names: dict[str, str] = {}
        #: By their full name here: the numbers there are, and who gets one.
        self.ids: dict[str, str] = {}
        self.new: dict[str, _NewAdvisor] = {}
        #: Names of the delta that mean somebody with another full name here.
        self.by_another_name: list[str] = []

    def lines(self) -> list[str]:
        """What the operator reads before they agree. No student is named."""
        result = []
        for name in self.by_another_name:
            full_name = self.names[name]
            number = f" (advisor {self.ids[full_name]})" if full_name in self.ids else ""
            result.append(f"BY ANOTHER NAME: {name} = {full_name}{number}")
        for name, one in self.new.items():
            if one.who is not None:
                result.append(f"BECOMES AN ADVISOR: {name} = {people_names.who_has_it([one.who])}")
            else:
                near = f" (nearly the same name: {', '.join(one.similar)})" if one.similar else ""
                result.append(f"NEW PERSON: {name}{near}")
        return result + [people_names.asked_line(one) for one in self.questions]


def _advisors_here(rows: list[dict[str, Any]], answers: Mapping[str, str]) -> _Advisors:
    here = _Advisors(rows, answers)
    found = people_names.check(here.incoming, ADVISOR, unseen=True)
    numbered: dict[int, tuple[str, str]] = {}
    called: dict[str, list[int]] = defaultdict(list)
    for advisor_id, full_name, holder in AcademicAdvisor.objects.values_list(
        "advisor_id", "full_name", "person_id"
    ):
        if holder is not None and is_numeric_advisor_id(advisor_id.strip()):
            numbered[holder] = advisor_id, advisor_display_name(full_name)
            called[name_key(full_name)].append(holder)
    first: dict[int | str, str] = {}
    for one in here.incoming:
        name, asked = one.name, found[name_key(one.name)]
        person_id = asked.person_id
        if asked.status == QUESTION:
            # An advisor with this full name is meant before one who was called so once.
            answer = str(called[asked.key][0]) if asked.key in called else ""
            answer = answer or here.answers.get(asked.key, "")
            if not answer:
                here.questions.append(asked)
                continue
            here.answers[asked.key] = answer
            person_id = None if answer == ANOTHER else int(answer)
        if person_id in numbered:
            advisor_id, full_name = numbered[person_id]
            if len(called[name_key(full_name)]) > 1:
                raise StudentDeltaError(
                    f"{len(called[name_key(full_name)])} production advisor rows share one full "
                    f"name the delta means ({full_name}); change one of the names before importing."
                )
            here.names[name], here.ids[full_name] = full_name, advisor_id
            if name_key(full_name) != asked.key:
                here.by_another_name.append(name)
            continue
        who = next((have for have in asked.candidates if have.person_id == person_id), None)
        if who is not None and who.advises:
            raise StudentDeltaError(
                f"{name} is an advisor here whose number is not made of digits, so no student "
                "can get it. Give this advisor another number before importing."
            )
        # Two names of one person are one advisor, by the first of them.
        full_name = first.setdefault(
            asked.key if person_id is None else person_id, people_names.clean_name(name)
        )
        here.names[name] = full_name
        if name_key(full_name) != asked.key:
            here.by_another_name.append(name)
        new = here.new.setdefault(full_name, _NewAdvisor(set(), who, asked.similar))
        new.programmes |= one.programmes
    return here


def _with_names_here(
    students: list[dict[str, Any]], names: Mapping[str, str]
) -> list[dict[str, Any]]:
    """The delta's students as production will hold them after the import."""
    result = []
    for item in students:
        record, advisor = item["record"], item["record"]["student"]["advisor"]
        if names.get(advisor, advisor) != advisor:
            student = {**record["student"], "advisor": names[advisor]}
            record = {**record, "student": student}
            fingerprint = record_fingerprint(record)
            item = {**item, "record": record, "target_fingerprint": fingerprint}
        result.append(item)
    return result


# --------------------------------------------------------------------------- plan


@dataclass(frozen=True)
class _Plan:
    operations: dict[str, int]
    advisor_ids: dict[str, str]
    new_advisors: dict[str, str]
    new_courses: list[dict[str, Any]]
    writes_advisor: frozenset[int]


def _max_numeric_advisor_id() -> int:
    values: set[str] = set()
    values.update(AcademicAdvisor.objects.values_list("advisor_id", flat=True))
    values.update(Student.objects.values_list("advisor_id", flat=True).distinct())
    values.update(UserScope.objects.values_list("advisor_id", flat=True).distinct())
    # An id longer than 18 digits is no counter seed_advisors wrote: skip it rather
    # than let int() fail on an absurd value.
    numbers = [
        int(v.strip())
        for v in values
        if v and len(v.strip()) <= 18 and is_numeric_advisor_id(v.strip())
    ]
    return max(numbers, default=0)


def _stored_advisor_ids(student_ids: list[int]) -> dict[int, str]:
    stored: dict[int, str] = {}
    for chunk in _chunks(student_ids):
        stored.update(
            Student.objects.filter(student_id__in=chunk).values_list("student_id", "advisor_id")
        )
    return stored


def _read_later_here(students: list[dict[str, Any]]) -> int:
    """How many of the delta's students were read from the portal later here than there."""
    read = {item["student_id"]: item["read_at"] for item in students}
    later = 0
    for chunk in _chunks(list(read)):
        later += sum(
            read_at(when) > read[student_id]
            for student_id, when in Student.objects.filter(student_id__in=chunk).values_list(
                "student_id", "portal_read_at"
            )
        )
    return later


def _build_plan(
    document: Mapping[str, Any],
    current: Mapping[int, dict[str, Any]],
    advisors: _Advisors,
) -> _Plan:
    students = document["students"]
    ids = [item["student_id"] for item in students]
    writes_advisor = frozenset(
        item["student_id"]
        for item in students
        if item["student_id"] not in current
        or current[item["student_id"]]["student"]["advisor"] != item["record"]["student"]["advisor"]
    )
    next_id = _max_numeric_advisor_id() + 1
    new_advisors = {name: str(next_id + index) for index, name in enumerate(sorted(advisors.new))}
    advisor_ids = {**advisors.ids, **new_advisors}
    emails = [f"advisor{new_id}@placeholder.local" for new_id in new_advisors.values()]
    if emails and AcademicAdvisor.objects.filter(email__in=emails).exists():
        raise StudentDeltaError("A new advisor's placeholder email is already in use.")

    catalogue = document["courses"]
    known_codes = set(
        Course.objects.filter(
            course_code__in=[row["course_code"] for row in catalogue]
        ).values_list("course_code", flat=True)
    )
    new_courses = [dict(row) for row in catalogue if row["course_code"] not in known_codes]

    stored = _stored_advisor_ids(ids)
    held = {
        str(value).strip()
        for value in UserScope.objects.filter(user__is_active=True)
        .exclude(advisor_id="")
        .values_list("advisor_id", flat=True)
    }
    counts = dict.fromkeys(EXPECTED_OPERATION_KEYS, 0)
    for item in students:
        student_id = item["student_id"]
        target = item["record"]
        now = current.get(student_id)
        if now is None:
            counts["students_created"] += 1
        elif now["student"] != target["student"]:
            counts["students_updated"] += 1
        have = {} if now is None else {row["course_code"]: row for row in now["courses"]}
        want = {row["course_code"]: row for row in target["courses"]}
        counts["student_courses_created"] += len(want.keys() - have.keys())
        counts["student_courses_deleted"] += len(have.keys() - want.keys())
        counts["student_courses_updated"] += sum(
            1 for code in want.keys() & have.keys() if want[code] != have[code]
        )
        advisor = target["student"]["advisor"]
        if student_id in writes_advisor:
            if advisor != ("" if now is None else now["student"]["advisor"]):
                counts["students_advisor_changed"] += 1
            final = advisor_ids[advisor] if advisor else ""
        else:
            final = str(stored.get(student_id) or "").strip()
        if final and final not in held:
            counts["students_advisor_without_account"] += 1
    counts["courses_created"] = len(new_courses)
    counts["advisors_created"] = len(new_advisors)
    counts["people_created"] = sum(one.who is None for one in advisors.new.values())
    return _Plan(
        operations=counts,
        advisor_ids=advisor_ids,
        new_advisors=new_advisors,
        new_courses=new_courses,
        writes_advisor=writes_advisor,
    )


def _validate_expectations(
    *,
    loaded: LoadedStudentDelta,
    base_state: str,
    operations: Mapping[str, int] | None,
    expected_artifact_sha256: str | None,
    expected_base_state_sha256: str | None,
    expected_operations: Mapping[str, int] | None,
    apply: bool,
) -> None:
    if expected_artifact_sha256 is not None and (
        not is_sha256(expected_artifact_sha256) or expected_artifact_sha256 != loaded.sha256
    ):
        raise StudentDeltaError("The artifact SHA-256 expectation does not match the file.")
    if not apply:
        return
    if expected_artifact_sha256 is None:
        raise StudentDeltaError("--apply requires --expect-sha256.")
    if expected_base_state_sha256 is None:
        raise StudentDeltaError("--apply requires --expect-base-state-sha256.")
    if expected_base_state_sha256 != base_state:
        raise StudentDeltaError("The base-state SHA-256 expectation does not match.")
    if expected_operations is None or set(expected_operations) != set(EXPECTED_OPERATION_KEYS):
        raise StudentDeltaError("--apply requires one --expect-count for every operation key.")
    for key, value in expected_operations.items():
        if isinstance(value, bool) or not isinstance(value, int) or value < 0:
            raise StudentDeltaError(f"Expected count {key!r} must be a non-negative integer.")
    if operations is not None and dict(expected_operations) != dict(operations):
        raise StudentDeltaError("The expected counts do not match the locked plan.")


# --------------------------------------------------------------------------- apply


def _apply(document: Mapping[str, Any], plan: _Plan, advisors: _Advisors) -> None:
    students = document["students"]
    ids = [item["student_id"] for item in students]
    # Whoever is here already is known by the delta's name, too, from now on.
    settled = people_names.settle(
        advisors.incoming,
        ADVISOR,
        source=people_names.PORTAL,
        answers=advisors.answers,
        unseen=True,
    )
    for name, new_id in sorted(plan.new_advisors.items(), key=lambda pair: int(pair[1])):
        upsert_academic_advisor(
            advisor_id=new_id,
            full_name=name,
            email=f"advisor{new_id}@placeholder.local",
            department=";".join(sorted(advisors.new[name].programmes)),
            person=settled.people[name_key(name)],
        )
    if plan.new_courses:
        Course.objects.bulk_create([Course(**row) for row in plan.new_courses], batch_size=500)
    codes = [row["course_code"] for row in document["courses"]]
    course_ids = dict(Course.objects.filter(course_code__in=codes).values_list("course_code", "pk"))

    stored = Student.objects.in_bulk(ids)
    created: list[Student] = []
    updated: list[Student] = []
    for item in students:
        student_id = item["student_id"]
        read = datetime.fromisoformat(item["read_at"]) if item["read_at"] else None
        part = item["record"]["student"]
        values = {field: part[field] for field in STUDENT_FIELDS}
        moves = student_id in plan.writes_advisor
        advisor = plan.advisor_ids[part["advisor"]] if moves and part["advisor"] else ""
        existing = stored.get(student_id)
        if existing is None:
            created.append(
                Student(student_id=student_id, advisor_id=advisor, portal_read_at=read, **values)
            )
            continue
        existing.portal_read_at = read
        changed = False
        for field, value in values.items():
            if getattr(existing, field) != value:
                setattr(existing, field, value)
                changed = True
        if moves and existing.advisor_id != advisor:
            existing.advisor_id = advisor
            changed = True
        if changed:
            updated.append(existing)
    Student.objects.bulk_create(created, batch_size=500)
    Student.objects.bulk_update(updated, fields=[*STUDENT_FIELDS, "advisor_id"], batch_size=200)
    if len(updated) != plan.operations["students_updated"]:
        raise StudentDeltaError("The student-update count drifted from the plan; rolled back.")
    # When they were read is no part of the record, and counts as no change of it.
    Student.objects.bulk_update(stored.values(), fields=["portal_read_at"], batch_size=500)

    have: dict[int, dict[str, StudentCourse]] = defaultdict(dict)
    for chunk in _chunks(ids):
        for row in StudentCourse.objects.filter(student_id__in=chunk).select_related("course"):
            have[row.student_id][row.course.course_code] = row
    to_create: list[StudentCourse] = []
    to_update: list[StudentCourse] = []
    to_delete: list[int] = []
    for item in students:
        student_id = item["student_id"]
        current_rows = have.get(student_id, {})
        wanted = {row["course_code"] for row in item["record"]["courses"]}
        for row in item["record"]["courses"]:
            existing_row = current_rows.get(row["course_code"])
            fields = {field: row[field] for field in _TRANSCRIPT_UPDATE_FIELDS}
            if existing_row is None:
                to_create.append(
                    StudentCourse(
                        student_id=student_id, course_id=course_ids[row["course_code"]], **fields
                    )
                )
            elif any(getattr(existing_row, key) != value for key, value in fields.items()):
                for key, value in fields.items():
                    setattr(existing_row, key, value)
                to_update.append(existing_row)
        to_delete.extend(row.pk for code, row in current_rows.items() if code not in wanted)
    StudentCourse.objects.bulk_create(to_create, batch_size=1000)
    StudentCourse.objects.bulk_update(
        to_update, fields=list(_TRANSCRIPT_UPDATE_FIELDS), batch_size=500
    )
    for chunk in _chunks(to_delete):
        StudentCourse.objects.filter(pk__in=chunk).delete()


def _assert_postconditions(
    document: Mapping[str, Any],
    plan: _Plan,
    before: Mapping[str, int],
) -> None:
    ids = [item["student_id"] for item in document["students"]]
    after = dict(iter_database_records(ids))
    stale = sum(
        1
        for item in document["students"]
        if item["student_id"] not in after
        or record_fingerprint(after[item["student_id"]]) != item["target_fingerprint"]
    )
    if stale:
        raise StudentDeltaError(
            f"Postcondition failed for {stale} touched student(s); all changes were rolled back."
        )
    counts = _row_counts()
    if (
        counts["students"] != before["students"] + plan.operations["students_created"]
        or counts["courses"] != before["courses"] + plan.operations["courses_created"]
        or counts["advisors"] != before["advisors"] + plan.operations["advisors_created"]
        or counts["people"] != before["people"] + plan.operations["people_created"]
        or counts["user_scopes"] != before["user_scopes"]
        or counts["users"] != before["users"]
        or counts["student_courses"]
        != before["student_courses"]
        + plan.operations["student_courses_created"]
        - plan.operations["student_courses_deleted"]
    ):
        raise StudentDeltaError("A row-count postcondition failed; all changes were rolled back.")


def _row_counts() -> dict[str, int]:
    return {
        "students": Student.objects.count(),
        "courses": Course.objects.count(),
        "advisors": AcademicAdvisor.objects.count(),
        "people": Person.objects.count(),
        "student_courses": StudentCourse.objects.count(),
        "user_scopes": UserScope.objects.count(),
        "users": get_user_model().objects.count(),
    }


# --------------------------------------------------------------------------- entry point


def import_student_delta_artifact(
    artifact_path: str | Path,
    *,
    apply: bool = False,
    expected_artifact_sha256: str | None = None,
    expected_base_state_sha256: str | None = None,
    expected_operations: Mapping[str, int] | None = None,
    same: Iterable[str] = (),
    another: Iterable[str] = (),
) -> dict[str, Any]:
    """Preview or atomically apply a student delta; returns counts, and under "names" the
    lines about advisors who are new here, asked about or meant by another name.

    ``same``, ``another``: the answers to those questions (``people_names.typed_answers``).
    """

    if not isinstance(apply, bool):
        raise StudentDeltaError("apply must be a boolean.")
    loaded = load_student_delta(artifact_path)
    document = loaded.document
    students = document["students"]
    ids = [item["student_id"] for item in students]
    artifact_base = document["base_state_sha256"]
    with section_snapshot_operation_guard(blocking=False) as acquired:
        if not acquired:
            raise StudentDeltaError(
                "Another section or scraper operation is running; retry after it finishes."
            )
        with transaction.atomic():
            _take_database_import_lock()
            _lock_touched_students(ids)
            if database_migration_metadata(lock=True) != document["baseline"]["migrations"]:
                raise StudentDeltaError(
                    "Production's core migrations differ from the baseline; export a new "
                    "baseline and delta."
                )
            older = people_names.older_rows
            if any((older(AcademicAdvisor), older(Instructor))):
                raise StudentDeltaError(
                    "Some advisors or teachers are not on the list of people yet: run "
                    "people_convert first."
                )
            current = dict(iter_database_records(ids))
            fingerprints = {sid: record_fingerprint(record) for sid, record in current.items()}
            current_base = base_state_sha256((sid, fingerprints.get(sid)) for sid in ids)
            summary = {
                "artifact_sha256": loaded.sha256,
                "base_state_sha256": artifact_base,
                "current_state_sha256": current_base,
                "touched_students": len(ids),
                "export_summary": dict(document["summary"]),
                "excluded_payloads": list(document["excluded_payloads"]),
            }
            # Only an advisor somebody still gets is looked up: one with students already is.
            given = {
                item["record"]["student"]["advisor"]
                for item in students
                if item["student_id"] not in current
                or current[item["student_id"]]["student"]["advisor"]
                != item["record"]["student"]["advisor"]
            }
            rows = [row for row in document["advisors"] if row["full_name"] in given]
            advisors = _advisors_here(rows, {})
            answers, wrong = people_names.typed_answers(advisors.questions, same, another)
            advisors = _advisors_here(rows, answers)
            students = _with_names_here(document["students"], advisors.names)
            if all(
                fingerprints.get(item["student_id"]) == item["target_fingerprint"]
                for item in students
            ):
                _validate_expectations(
                    loaded=loaded,
                    base_state=artifact_base,
                    operations=None,
                    expected_artifact_sha256=expected_artifact_sha256,
                    expected_base_state_sha256=expected_base_state_sha256,
                    expected_operations=expected_operations,
                    apply=apply,
                )
                return {
                    **summary,
                    "mode": "already_applied",
                    "writes_performed": False,
                    "operations": dict.fromkeys(EXPECTED_OPERATION_KEYS, 0),
                    "names": [],
                }
            if current_base != artifact_base:
                stale = sum(
                    1
                    for item in students
                    if fingerprints.get(item["student_id"]) != item["base_fingerprint"]
                )
                again = (
                    " If this delta was applied before, give the same answers again to see so."
                    if advisors.questions
                    else ""
                )
                raise StudentDeltaError(
                    f"Production changed since the baseline export: {stale} touched "
                    "student(s) no longer match it. Export a new baseline and delta; "
                    f"nothing was written.{again}"
                )
            later = _read_later_here(students)
            if later:
                raise StudentDeltaError(
                    f"{later} touched student(s) were read from the portal later here than in "
                    "the local copy. Export a new baseline and delta; nothing was written."
                )
            if wrong:  # after an import not all of its questions are still open
                raise StudentDeltaError(wrong)
            if advisors.questions:
                if apply:
                    raise StudentDeltaError(
                        f"{len(advisors.questions)} advisor name(s) wait for an answer; "
                        "nothing was written."
                    )
                return {
                    **summary,
                    "mode": "questions",
                    "writes_performed": False,
                    "operations": {},
                    "names": advisors.lines(),
                }
            document = {**document, "students": students}
            plan = _build_plan(document, current, advisors)
            _validate_expectations(
                loaded=loaded,
                base_state=current_base,
                operations=plan.operations,
                expected_artifact_sha256=expected_artifact_sha256,
                expected_base_state_sha256=expected_base_state_sha256,
                expected_operations=expected_operations,
                apply=apply,
            )
            if apply:
                before = _row_counts()
                _apply(document, plan, advisors)
                _assert_postconditions(document, plan, before)
            return {
                **summary,
                "mode": "applied" if apply else "dry_run",
                "writes_performed": apply,
                "operations": plan.operations,
                "names": advisors.lines(),
            }
