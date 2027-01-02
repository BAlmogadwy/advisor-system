"""The scraped registrations of ONE term, carried from the scraping computer to the live site.

The portal does not let the server in, so the students' timetables are read on a local computer.
Three commands bring them online, in this order:

1. ``export_timetable_baseline`` runs on the live site and writes what is on file there for the
   term (``core.services.timetable_baseline``).
2. ``export_timetable_delta`` runs on the scraping computer. It compares that file with a FROZEN
   copy of the local database and writes what has to change online.
3. ``import_timetable_delta`` (``core.services.timetable_delta_import``) checks the file against
   the live site and applies it. Without ``--apply`` it only says what it would do.

WHAT TRAVELS. The sections that the scraped registrations of the term use, with their times and
rooms, and the complete registrations of every student whose set differs. A section takes the
programmes that the local copy has for it only where the live site has none of its own: what an
import or a person gave it online stays.

WHAT DOES NOT. Anything of another term, a section that nobody is registered in, who teaches, and
the mark that a section is closed. Those come from the college's page, which is read into each
site by itself. A student whose record differs on the two sides is left out too, and so is one
who is on one side only: the student records travel first (``core.services.student_delta``).
Nor does anything older than what is online, where students are read from the portal too: a
student who was read later there, and a section whose students were.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import sqlite3
from collections import defaultdict
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from core.services.real_sections import Term, as_term

DELTA_SCHEMA_VERSION = "academic_timetable_delta.v3"
STATE_SCHEMA_VERSION = "academic_timetable_state.v2"
CANONICALIZATION_VERSION = "json-sort-keys-ascii-v1"
EXPORTER_VERSION = "3"
MIGRATION_APP = "core"
REGISTRAR_SOURCE = "scraper_timetable"
MEETING_DAYS = frozenset({"SUN", "MON", "TUE", "WED", "THU"})
MEETING_FIELDS = (
    "day",
    "start_time",
    "end_time",
    "building",
    "floor_wing",
    "room",
    "instructor",
)
_CLOCK = re.compile(r"([01]\d|2[0-3]):[0-5]\d")

#: Whose programmes the sections of a file have: its counts under ``programmes``, and what the
#: export says of each.
PROGRAMMES = {
    "new_sections_take": "new section(s) take the programmes of the local copy.",
    "sections_without_take": (
        "section(s) that have no programme of their own online take those of the local copy."
    ),
    "sections_keep_theirs": (
        "section(s) keep the programmes they have online; the local copy has others."
    ),
}
#: What a file leaves as it is online: its counts under ``left_out``, and what the export says of
#: each.
LEFT_OUT = {
    "students_not_online": (
        "student(s) are not on production's list. Send the student records first."
    ),
    "students_not_in_the_copy": "student(s) are not in the local copy.",
    "students_read_later_online": (
        "student(s) were read from the portal later online than here: what is online is newer."
    ),
    "students_without_programme": "student(s) have no programme, here or online.",
    "students_programme_differs": (
        "student(s) have another programme online. Send the student records first."
    ),
    "students_side_differs": (
        "student(s) are on the other side online. Send the student records first."
    ),
    "students_status_differs": (
        "student(s) have another status online. Send the student records first."
    ),
    "registrations_not_added": "registration(s) of these students are not added.",
    "registrations_not_removed": "registration(s) of these students are not removed.",
    "registrations_of_other_sources": (
        "registration(s) differ and were not scraped (an expected plan, an entry by hand)."
    ),
    "sections_read_later_online": (
        "section(s) stay as they are: a student of theirs was read later online than any here."
    ),
    "sections_without_times": "section(s) have a time online and none in the local copy: it stays.",
    "sections_not_online": (
        "section(s) of the local copy are not online, and nobody in the file is registered in "
        "them: the college's page brings them."
    ),
    "sections_only_online": "section(s) online are not in the local copy.",
}

SectionKey = tuple[str, str, str]


class TimetableDeltaError(ValueError):
    """Raised when a term's timetables cannot be compared, written or published safely."""


@dataclass(frozen=True)
class CapturedTimetableState:
    """One term of a frozen copy of the local database."""

    fingerprint: dict[str, Any]
    migrations: dict[str, Any]
    state: dict[str, Any]
    student_roster: dict[int, dict[str, str]]


@dataclass(frozen=True)
class TimetableBaseline:
    """One term of the live site, as the live site wrote it."""

    sha256: str
    exported_at_utc: str
    database_vendor: str
    migrations: dict[str, Any]
    state: dict[str, Any]
    student_roster: dict[int, dict[str, str]]


# --------------------------------------------------------------------------- canonical form


def canonical_json_bytes(value: Any) -> bytes:
    """Return the one JSON representation used by both exporter and importer."""

    try:
        return json.dumps(
            value,
            ensure_ascii=True,
            sort_keys=True,
            separators=(",", ":"),
            allow_nan=False,
        ).encode("utf-8")
    except (TypeError, ValueError) as exc:
        raise TimetableDeltaError("Timetable state is not canonical JSON data.") from exc


def migration_metadata(names: Iterable[str]) -> dict[str, Any]:
    applied = sorted(str(name) for name in names)
    return {
        "app": MIGRATION_APP,
        "applied_count": len(applied),
        "applied_sha256": hashlib.sha256(canonical_json_bytes(applied)).hexdigest(),
        "highest_name": applied[-1] if applied else "",
    }


def normalise_section_key(
    course_code: object,
    course_number: object,
    section: object,
) -> SectionKey:
    """Normalize the durable, cross-database identity of a section within its term."""

    code = str(course_code or "").strip().upper()
    number = str(course_number or "").strip()
    section_name = str(section or "").strip().upper()
    if not code or not number or not section_name:
        raise TimetableDeltaError(
            "Section keys require nonblank course_code, course_number, and section."
        )
    return code, number, section_name


def derived_course_key(course_code: object, course_number: object) -> str:
    code = str(course_code or "").strip().upper()
    number = str(course_number or "").strip()
    return f"{code}{number}".replace(" ", "").upper()


def section_key_dict(key: SectionKey) -> dict[str, str]:
    return {
        "course_code": key[0],
        "course_number": key[1],
        "section": key[2],
    }


def registrar_link(student_id: int, key: SectionKey) -> dict[str, Any]:
    """One scraped registration, as a term's state lists it."""

    return {"student_id": student_id, **section_key_dict(key), "source": REGISTRAR_SOURCE}


def read_at(value: object) -> str:
    """When a student was read from the portal, in one form that sorts by time. "" if nobody noted
    it. SQLite has the time as text, without its zone: UTC."""

    if not value:
        return ""
    try:
        when = value if isinstance(value, datetime) else datetime.fromisoformat(str(value))
    except ValueError as exc:
        raise TimetableDeltaError(f"{value!r} is no time of a reading.") from exc
    when = when if when.tzinfo else when.replace(tzinfo=UTC)
    return when.astimezone(UTC).isoformat(timespec="microseconds")


def roster_entry(row: Mapping[str, Any]) -> dict[str, str]:
    """What is compared of a student before their registrations travel. Programme, side and status
    must be the same on both sides, and the reading online not the later one."""

    return {
        "program": str(row["program"] or "").strip().upper(),
        "section": str(row["section"] or "").strip().upper(),
        "status": str(row["status"] or "").strip().lower(),
        "portal_read_at": read_at(row["portal_read_at"]),
    }


def check_meeting_slot(meeting: Mapping[str, Any], label: str) -> None:
    """A day from Sunday to Thursday, and a start before its end."""

    if meeting["day"] not in MEETING_DAYS:
        raise TimetableDeltaError(f"{label}.day must be a canonical SUN-THU code.")
    for field in ("start_time", "end_time"):
        if not _CLOCK.fullmatch(meeting[field]):
            raise TimetableDeltaError(f"{label}.{field} must be a time in HH:MM format.")
    if meeting["start_time"] >= meeting["end_time"]:
        raise TimetableDeltaError(f"{label} start_time must be earlier than end_time.")


def _sorted_records(records: Iterable[Mapping[str, Any]]) -> list[dict[str, Any]]:
    copied = [dict(record) for record in records]
    return sorted(copied, key=canonical_json_bytes)


def canonical_state_document(
    term: Term,
    *,
    sections: Iterable[Mapping[str, Any]],
    programs: Iterable[Mapping[str, Any]],
    meetings: Iterable[Mapping[str, Any]],
    student_term_sections: Iterable[Mapping[str, Any]],
) -> dict[str, Any]:
    """Build the timestamp- and PK-free state of one term, hashed before import."""

    return {
        "schema_version": STATE_SCHEMA_VERSION,
        "academic_year": term.year,
        "term": term.term,
        "sections": _sorted_records(sections),
        "programs": _sorted_records(programs),
        "meetings": _sorted_records(meetings),
        "student_term_sections": _sorted_records(student_term_sections),
    }


def state_term(state: Mapping[str, Any]) -> Term:
    return as_term(state.get("academic_year"), state.get("term"))


def state_sha256(state: Mapping[str, Any]) -> str:
    """Hash state independently of input row order or database backend."""

    if state.get("schema_version") != STATE_SCHEMA_VERSION:
        raise TimetableDeltaError("Unsupported timetable state schema version.")
    canonical = canonical_state_document(
        state_term(state),
        sections=_record_list(state, "sections"),
        programs=_record_list(state, "programs"),
        meetings=_record_list(state, "meetings"),
        student_term_sections=_record_list(state, "student_term_sections"),
    )
    return hashlib.sha256(canonical_json_bytes(canonical)).hexdigest()


def state_counts(state: Mapping[str, Any]) -> dict[str, int]:
    return {
        name: len(_record_list(state, name))
        for name in ("sections", "programs", "meetings", "student_term_sections")
    }


def _record_list(state: Mapping[str, Any], name: str) -> list[Mapping[str, Any]]:
    value = state.get(name)
    if not isinstance(value, list) or any(not isinstance(item, Mapping) for item in value):
        raise TimetableDeltaError(f"Timetable state {name!r} must be a list of objects.")
    return value


def observed_basis(
    state: Mapping[str, Any], roster: Mapping[int, Mapping[str, str]]
) -> tuple[str, dict[str, int]]:
    """A digest of the programmes that the observed ones of the term's sections come from: those
    of the students who are registered in the term."""

    student_ids = sorted(
        {int(link["student_id"]) for link in _record_list(state, "student_term_sections")}
    )
    records = [
        {"student_id": one, "program": roster[one]["program"] if one in roster else ""}
        for one in student_ids
    ]
    return hashlib.sha256(canonical_json_bytes(records)).hexdigest(), {
        "students": len(records),
        "missing_programs": sum(not record["program"] for record in records),
    }


# --------------------------------------------------------------------------- one term of a database


def _section_identity(row: Mapping[str, Any]) -> SectionKey:
    key = normalise_section_key(row["course_code"], row["course_number"], row["section"])
    stored_course_key = str(row["course_key"] or "").replace(" ", "").upper()
    expected_course_key = derived_course_key(key[0], key[1])
    if stored_course_key != expected_course_key:
        raise TimetableDeltaError(
            "A section's stored course_key does not match course_code/course_number: "
            f"{stored_course_key!r} != {expected_course_key!r}."
        )
    return key


def timetable_state(
    term: Term,
    *,
    sections: Iterable[Mapping[str, Any]],
    programs: Iterable[Mapping[str, Any]],
    meetings: Iterable[Mapping[str, Any]],
    links: Iterable[Mapping[str, Any]],
) -> dict[str, Any]:
    """The state of one term from its rows in either database, the live one or a frozen copy.

    The ids stay behind: a section is known by its label, so two that differ only in how they
    are written cannot be told apart and are refused.
    """

    key_by_id: dict[int, SectionKey] = {}
    labels: set[tuple[str, str]] = set()
    section_records: list[dict[str, Any]] = []
    for row in sections:
        key = key_by_id[int(row["id"])] = _section_identity(row)
        # By course_key, as the database has it: AI + 101 and A + I101 are one course there.
        label = derived_course_key(key[0], key[1]), key[2]
        if label in labels:
            raise TimetableDeltaError(f"A section of the term is on file twice: {' '.join(label)}.")
        labels.add(label)
        section_records.append(
            {
                **section_key_dict(key),
                "source_tag": row["source_tag"],
                "course_name": row["course_name"],
                "available_capacity": row["available_capacity"],
                "registered_count": row["registered_count"],
            }
        )

    program_records = [
        {
            **section_key_dict(key_by_id[int(row["term_section_id"])]),
            "program_code": row["program"],
            "assignment_source": row["assignment_source"],
        }
        for row in programs
    ]
    meeting_records: list[dict[str, Any]] = []
    for row in meetings:
        key = key_by_id[int(row["term_section_id"])]
        meeting = {**section_key_dict(key), **{field: row[field] for field in MEETING_FIELDS}}
        check_meeting_slot(meeting, f"{' '.join(key)} meeting")
        meeting_records.append(meeting)

    link_records = [
        {
            "student_id": int(row["student_id"]),
            **section_key_dict(key_by_id[int(row["term_section_id"])]),
            "source": row["source"],
        }
        for row in links
    ]
    return canonical_state_document(
        term,
        sections=section_records,
        programs=program_records,
        meetings=meeting_records,
        student_term_sections=link_records,
    )


# --------------------------------------------------------------------------- the frozen copy


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _utc_iso(timestamp: float) -> str:
    return datetime.fromtimestamp(timestamp, UTC).isoformat().replace("+00:00", "Z")


def snapshot_fingerprint(path: Path) -> dict[str, Any]:
    stat = path.stat()
    return {
        "sha256": _sha256_file(path),
        "size_bytes": stat.st_size,
        "modified_at_utc": _utc_iso(stat.st_mtime),
    }


def validate_frozen_snapshot(path: Path) -> Path:
    resolved = path.expanduser().resolve()
    if not resolved.is_file():
        raise TimetableDeltaError(f"Frozen SQLite snapshot does not exist: {resolved}")
    data_bearing_sidecars = [
        Path(f"{resolved}{suffix}")
        for suffix in ("-wal", "-journal")
        if Path(f"{resolved}{suffix}").exists() and Path(f"{resolved}{suffix}").stat().st_size > 0
    ]
    if data_bearing_sidecars:
        raise TimetableDeltaError(
            "Frozen SQLite snapshots must not have a data-bearing WAL or journal sidecar."
        )
    return resolved


def _read_rows(
    connection: sqlite3.Connection, sql: str, values: Mapping[str, str] | None = None
) -> list[dict[str, Any]]:
    try:
        return [dict(row) for row in connection.execute(sql, values or {}).fetchall()]
    except sqlite3.DatabaseError as exc:
        raise TimetableDeltaError("Snapshot does not have the expected timetable schema.") from exc


def _capture_state(connection: sqlite3.Connection, term: Term) -> dict[str, Any]:
    named = term._asdict()
    return timetable_state(
        term,
        sections=_read_rows(
            connection,
            """
            SELECT id, source_tag, course_name, available_capacity, registered_count,
                   course_code, course_number, course_key, section
            FROM term_sections
            WHERE scenario_id IS NULL AND academic_year = :year AND term = :term
            """,
            named,
        ),
        programs=_read_rows(
            connection,
            """
            SELECT p.term_section_id, p.program, p.assignment_source
            FROM term_section_programs AS p
            INNER JOIN term_sections AS s ON s.id = p.term_section_id
            WHERE s.scenario_id IS NULL AND s.academic_year = :year AND s.term = :term
            """,
            named,
        ),
        meetings=_read_rows(
            connection,
            """
            SELECT m.term_section_id, m.day, m.start_time, m.end_time,
                   m.building, m.floor_wing, m.room, m.instructor
            FROM term_section_meetings AS m
            INNER JOIN term_sections AS s ON s.id = m.term_section_id
            WHERE s.scenario_id IS NULL AND s.academic_year = :year AND s.term = :term
            """,
            named,
        ),
        # As ``real_sections.links_of_term``: a link that names the term and leads to a section
        # of another one is nobody's.
        links=_read_rows(
            connection,
            """
            SELECT st.term_section_id, st.student_id, st.source
            FROM student_term_sections AS st
            INNER JOIN term_sections AS s ON s.id = st.term_section_id
            WHERE s.scenario_id IS NULL AND s.academic_year = :year AND s.term = :term
              AND st.academic_year = :year AND st.term = :term
            """,
            named,
        ),
    )


def capture_sqlite_timetable_state(path: Path, term: Term) -> CapturedTimetableState:
    """Capture one term of a frozen SQLite file, and nothing that must not be published."""

    resolved = validate_frozen_snapshot(path)
    before = snapshot_fingerprint(resolved)
    uri = f"{resolved.as_uri()}?mode=ro&immutable=1"
    try:
        with sqlite3.connect(uri, uri=True) as connection:
            connection.row_factory = sqlite3.Row
            connection.execute("PRAGMA query_only = ON")
            quick_check = connection.execute("PRAGMA quick_check").fetchone()
            if quick_check is None or quick_check[0] != "ok":
                raise TimetableDeltaError("Frozen SQLite snapshot failed PRAGMA quick_check.")
            state = _capture_state(connection, term)
            migrations = migration_metadata(
                row["name"]
                for row in _read_rows(
                    connection,
                    "SELECT name FROM django_migrations WHERE app = :app",
                    {"app": MIGRATION_APP},
                )
            )
            student_roster = {
                int(row["student_id"]): roster_entry(row)
                for row in _read_rows(
                    connection,
                    "SELECT student_id, program, section, status, portal_read_at FROM students",
                )
            }
    except sqlite3.DatabaseError as exc:
        raise TimetableDeltaError("Could not read frozen SQLite timetable snapshot.") from exc

    after = snapshot_fingerprint(resolved)
    validate_frozen_snapshot(resolved)
    if before != after:
        raise TimetableDeltaError("Frozen SQLite snapshot changed while it was being read.")
    return CapturedTimetableState(
        fingerprint=after,
        migrations=migrations,
        state=state,
        student_roster=student_roster,
    )


# --------------------------------------------------------------------------- the delta


def _key_of(record: Mapping[str, Any]) -> SectionKey:
    return record["course_code"], record["course_number"], record["section"]


def _slot_of(meeting: Mapping[str, Any]) -> tuple[str, ...]:
    return (
        meeting["day"],
        meeting["start_time"],
        meeting["end_time"],
        meeting["room"],
        meeting["instructor"],
    )


class _Side:
    """What one database has for the term, by section and by student."""

    def __init__(self, state: Mapping[str, Any]) -> None:
        self.term = state_term(state)
        self.sections = {_key_of(one): dict(one) for one in _record_list(state, "sections")}
        #: The programmes by where they come from: "import", "manual" or "observed".
        self.programs: dict[SectionKey, dict[str, set[str]]] = defaultdict(lambda: defaultdict(set))
        for one in _record_list(state, "programs"):
            self.programs[_key_of(one)][one["assignment_source"]].add(one["program_code"])
        self.meetings: dict[SectionKey, dict[tuple[str, ...], dict[str, Any]]] = defaultdict(dict)
        for one in _record_list(state, "meetings"):
            self.meetings[_key_of(one)][_slot_of(one)] = dict(one)
        #: The scraped registrations, and those of any other source.
        self.links: dict[int, set[SectionKey]] = defaultdict(set)
        self.other_links: set[tuple[int, SectionKey, str]] = set()
        for one in _record_list(state, "student_term_sections"):
            if one["source"] == REGISTRAR_SOURCE:
                self.links[one["student_id"]].add(_key_of(one))
            else:
                self.other_links.add((one["student_id"], _key_of(one), one["source"]))

    def own_programs(self, key: SectionKey) -> set[str]:
        """What an import or a person gave the section, and not only its students."""
        by_source = self.programs[key]
        return {one for source in by_source if source != "observed" for one in by_source[source]}

    def upsert(self, key: SectionKey, *, with_meetings: bool) -> dict[str, Any]:
        """The section as the file writes it."""
        return {
            **self.sections[key],
            "programs": _sorted_records(
                {"program_code": one, "assignment_source": "import"}
                for one in self.programs[key]["import"]
            ),
            "programs_complete": True,
            "meetings": _sorted_records(
                {name: value for name, value in one.items() if name not in section_key_dict(key)}
                for one in self.meetings[key].values()
                if with_meetings
            ),
            "meetings_complete": with_meetings,
            "meeting_mode": "replace" if with_meetings else "preserve",
        }

    def scoped(self, keys: Iterable[SectionKey]) -> dict[str, Any]:
        """The state of these sections alone, with the scraped registrations of everybody."""
        here = [key for key in keys if key in self.sections]
        return canonical_state_document(
            self.term,
            sections=(self.sections[key] for key in here),
            programs=(
                {**section_key_dict(key), "program_code": one, "assignment_source": "import"}
                for key in here
                for one in self.programs[key]["import"]
            ),
            meetings=(one for key in here for one in self.meetings[key].values()),
            student_term_sections=(
                registrar_link(student_id, key)
                for student_id, sections in self.links.items()
                for key in sections
            ),
        )


def _left_out_because(online: Mapping[str, str] | None, local: Mapping[str, str] | None) -> str:
    """Why the registrations of a student cannot travel; "" if they can."""
    if online is None:
        return "students_not_online"
    if local is None:
        return "students_not_in_the_copy"
    if online["portal_read_at"] > local["portal_read_at"]:
        return "students_read_later_online"
    if not online["program"] or not local["program"]:
        return "students_without_programme"
    for field, reason in (
        ("program", "students_programme_differs"),
        ("section", "students_side_differs"),
        ("status", "students_status_differs"),
    ):
        if online[field] != local[field]:
            return reason
    return ""


def _newest_reading(
    links: Mapping[int, set[SectionKey]], roster: Mapping[int, Mapping[str, str]]
) -> dict[SectionKey, str]:
    """When a student of the section was last read from the portal: its times are as new as that."""
    newest: dict[SectionKey, str] = defaultdict(str)
    for student_id, sections in links.items():
        read = roster[student_id]["portal_read_at"] if student_id in roster else ""
        for key in sections:
            newest[key] = max(newest[key], read)
    return newest


def delta_scope(term: Term) -> dict[str, Any]:
    """What a file says it is about, first of all its term. The importer takes the term from here
    and nowhere else, and takes no file that says anything different about itself."""

    return {
        "academic_year": term.year,
        "term": term.term,
        "source": REGISTRAR_SOURCE,
        "term_sections": "real_sections_used_by_the_registrations_of_the_term",
        "student_term_sections": "replace_complete_set_for_touched_students",
        "untouched_students": "preserve",
        "program_assignments": "import_rows_where_production_has_none_of_its_own",
        "observed_program_assignments": "rebuild_from_final_links",
        "excluded_payloads": [
            "accounts",
            "other_terms",
            "students_except_touched_id_and_expected_roster_fields",
            "courses",
            "registration_plan_and_other_student_link_sources",
            "scenario_sections",
            "sections_nobody_is_registered_in",
            "section_instructors",
            "closed_marks",
            "runtime_state",
        ],
    }


def build_timetable_delta(
    base: TimetableBaseline, target: CapturedTimetableState
) -> dict[str, Any]:
    """What the frozen copy has for the term of the baseline and the live site has not."""

    term = state_term(target.state)
    if state_term(base.state) != term:
        raise TimetableDeltaError(
            f"The baseline is of {state_term(base.state)}, and this file is to be of {term}."
        )
    if base.migrations != target.migrations:
        raise TimetableDeltaError(
            "The frozen copy and the baseline are on different core migrations; bring both "
            "databases to the same code, then export a new baseline and freeze a new copy."
        )
    # ``final`` is what the live site has once the file is applied.
    online, local, final = _Side(base.state), _Side(target.state), _Side(base.state)
    left_out = dict.fromkeys(LEFT_OUT, 0)

    touched: list[dict[str, Any]] = []
    sent: set[SectionKey] = set()
    added = removed = left_with_none = 0
    for student_id in sorted(online.links.keys() | local.links.keys()):
        before, after = online.links[student_id], local.links[student_id]
        if before != after:
            reason = _left_out_because(
                base.student_roster.get(student_id), target.student_roster.get(student_id)
            )
            if reason:
                left_out[reason] += 1
                left_out["registrations_not_added"] += len(after - before)
                left_out["registrations_not_removed"] += len(before - after)
                continue
            roster = target.student_roster[student_id]
            touched.append(
                {
                    "student_id": student_id,
                    "expected_program": roster["program"],
                    "expected_section": roster["section"],
                    "expected_status": roster["status"],
                    "base_sections": [section_key_dict(key) for key in sorted(before)],
                    "target_sections": [section_key_dict(key) for key in sorted(after)],
                }
            )
            final.links[student_id] = after
            added += len(after - before)
            removed += len(before - after)
            left_with_none += not after
        sent |= after

    read_online = _newest_reading(online.links, base.student_roster)
    read_here = _newest_reading(local.links, target.student_roster)
    newer = {key for key in sent if read_online[key] > read_here[key]}
    left_out["sections_read_later_online"] = len(newer)

    upserts: list[dict[str, Any]] = []
    meetings: dict[str, list[dict[str, Any]]] = {"additions": [], "updates": [], "removals": []}
    programmes = dict.fromkeys(PROGRAMMES, 0)
    created = programs_added = programs_updated = 0
    for key in sorted(sent - newer):
        is_new = key not in online.sections
        final.sections[key] = section = dict(local.sections[key])
        if not is_new:
            there = online.sections[key]
            # Which import made the row is each site's own, and no difference between the two.
            section["source_tag"] = there["source_tag"]
            for number in ("available_capacity", "registered_count"):
                # The college's page has the seats, a student's timetable has not: a copy that
                # does not know them empties none.
                if section[number] is None:
                    section[number] = there[number]

        offered, own = local.programs[key]["import"], online.own_programs(key)
        if own:
            programmes["sections_keep_theirs"] += bool(offered) and offered != own
        elif offered:
            final.programs[key]["import"] = offered
            programmes["new_sections_take" if is_new else "sections_without_take"] += 1
            programs_updated += len(offered & online.programs[key]["observed"])
            programs_added += len(offered - online.programs[key]["observed"])

        was, now = online.meetings[key], local.meetings[key]
        if now:
            final.meetings[key] = now
            meetings["additions"] += [now[slot] for slot in now.keys() - was.keys()]
            meetings["removals"] += [was[slot] for slot in was.keys() - now.keys()]
            meetings["updates"] += [
                {"before": was[slot], "after": now[slot]}
                for slot in was.keys() & now.keys()
                if was[slot] != now[slot]
            ]
        elif was:
            left_out["sections_without_times"] += 1

        upsert = final.upsert(key, with_meetings=bool(now))
        if is_new or online.upsert(key, with_meetings=bool(now)) != upsert:
            upserts.append(upsert)
            created += is_new

    left_out["registrations_of_other_sources"] = len(online.other_links ^ local.other_links)
    left_out["sections_not_online"] = len(local.sections.keys() - final.sections.keys())
    left_out["sections_only_online"] = len(online.sections.keys() - local.sections.keys())

    used: set[SectionKey] = set().union(*online.links.values(), *final.links.values())
    base_scoped, target_scoped = online.scoped(used), final.scoped(used)
    basis_digest, basis_counts = observed_basis(base.state, base.student_roster)
    return {
        "schema_version": DELTA_SCHEMA_VERSION,
        "metadata": {
            "exporter_version": EXPORTER_VERSION,
            "canonicalization_version": CANONICALIZATION_VERSION,
            "generated_at_utc": target.fingerprint["modified_at_utc"],
            "generated_at_basis": "target_snapshot_mtime",
            "data_classification": "restricted_student_timetable",
            "contains_student_identifiers": bool(touched),
            "integrity_note": "sha256_requires_an_operator_supplied_expected_digest",
            "left_out": left_out,
            "programmes": programmes,
        },
        "scope": delta_scope(term),
        "base": {
            "baseline": {
                "sha256": base.sha256,
                "exported_at_utc": base.exported_at_utc,
                "database_vendor": base.database_vendor,
            },
            "migrations": base.migrations,
            "counts": state_counts(base.state),
            "state_sha256": state_sha256(base.state),
            "state_program_scope": "all_rows_of_the_term",
            "scoped_state_sha256": state_sha256(base_scoped),
            "scoped_counts": state_counts(base_scoped),
            "observed_basis_sha256": basis_digest,
            "observed_basis_counts": basis_counts,
        },
        "target": {
            "database": target.fingerprint,
            "migrations": target.migrations,
            "source_counts": state_counts(target.state),
            "source_state_sha256": state_sha256(target.state),
            "state_sha256": state_sha256(target_scoped),
            "state_program_scope": "import_only_with_observed_rebuilt_separately",
            "scoped_counts": state_counts(target_scoped),
        },
        "expected_operations": {
            "sections_created": created,
            "sections_updated": len(upserts) - created,
            "section_upserts": len(upserts),
            "programs_added": programs_added,
            "programs_updated": programs_updated,
            "meetings_added": len(meetings["additions"]),
            "meetings_updated": len(meetings["updates"]),
            "meetings_removed": len(meetings["removals"]),
            "students_replaced": len(touched),
            "students_left_with_none": left_with_none,
            "student_term_sections_added": added,
            "student_term_sections_removed": removed,
        },
        "sections": {"upserts": _sorted_records(upserts), "removals": []},
        "meetings": {action: _sorted_records(records) for action, records in meetings.items()},
        "student_term_sections": {"touched_students": touched},
    }


def summary_lines(term: Term, count: Mapping[str, int]) -> list[str]:
    """What a file does, as the export and the import say it before anything else.

    A meeting is a time in a room, as on file: one that gets another room is another meeting.
    """
    return [
        f"Term {term}: the registrations of {count['students_replaced']} student(s) change.",
        f"  Registrations: {count['student_term_sections_added']} added, "
        f"{count['student_term_sections_removed']} removed.",
        f"  Students left with none: {count['students_left_with_none']}.",
        f"  Sections: {count['sections_created']} created, {count['sections_updated']} changed.",
        f"  Meetings (a time in a room): {count['meetings_added']} added, "
        f"{count['meetings_updated']} changed, {count['meetings_removed']} removed.",
    ]


def same_file(left: Path, right: Path) -> bool:
    try:
        return os.path.samefile(left, right)
    except OSError as exc:
        raise TimetableDeltaError("Could not safely compare SQLite snapshot paths.") from exc
