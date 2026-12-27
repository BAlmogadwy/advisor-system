"""Recorded teaching sections for the exact population of an exam.

Course enrolment remains authoritative. Section evidence describes that same
population; incomplete mappings must never remove students or invent sections.
"""

from __future__ import annotations

import hashlib
from collections import Counter, defaultdict
from collections.abc import Mapping
from types import SimpleNamespace
from typing import Any

from django.db.models import QuerySet

from core.models import Student, StudentTermSection, TermSectionMeeting
from core.services.real_sections import Term, as_term, links_of_term, running
from core.services.student_helpers import normalize_code
from core.services.student_sections import (
    OTHER_BRANCH_SECTION_COHORT,
    _section_course_key,
    section_gender,
)

EXAM_ENROLLMENT_SOURCE = "scraper_timetable"


def exam_timetable_links(*, of: Term) -> QuerySet[StudentTermSection]:
    """Actual scraped registrations of one term, without fallback.

    Whoever asks says which: the running term for a new timetable, its own for a
    saved one (``saved_exam_term``). Students register for the next term while the
    exams of the running one are held, so the data cannot say it.

    Keep the source selection shared by exam enrollment and section lookup.
    The section catalogue's source_tag is deliberately irrelevant: a scraper
    link can refer to a catalogue section originally created by a plan import.

    Section by section: the courses of a saved timetable are written in the order
    they are met here, and that must not turn on what other terms hold.
    """
    return (
        links_of_term(*of).filter(source=EXAM_ENROLLMENT_SOURCE).order_by("term_section_id", "pk")
    )


class ExamTermUnknown(ValueError):
    """The section rows of a saved timetable name no term, or more than one."""

    code = "exam_term_unknown"

    def __init__(self) -> None:
        super().__init__(
            "This saved timetable does not say which term it is of, so its student lists "
            "cannot be read. Build a new timetable."
        )


def saved_exam_term(saved: Mapping[str, Any]) -> Term:
    """The term a saved timetable is of: the one its section rows were read from.

    Never ``schedule[].term``: runs saved before 2026-09-26 hold a study-plan term there.
    """
    try:
        [(year, term)] = {
            (str(row.get("academic_year") or ""), str(row.get("term") or ""))
            for rows in (saved.get("section_enrollment") or {}).values()
            for row in rows
        } - {("", "")}
        return as_term(year, term)
    except (AttributeError, TypeError, ValueError):
        # Rows that cannot be read name no term either: one damaged timetable must
        # not close the list of all of them.
        raise ExamTermUnknown() from None


def exam_term_text(saved: Mapping[str, Any]) -> str:
    """The term of a saved timetable, for people: blank when it does not say.

    Such a one can still be opened, listed and printed; nothing is guessed.
    """
    try:
        return str(saved_exam_term(saved))
    except ExamTermUnknown:
        return ""


def terms_to_show(saved: Mapping[str, Any]) -> dict[str, str]:
    """What the page is told with a timetable: its term, and the running one.

    Sent beside a run, never saved in it.
    """
    return {"exam_term": exam_term_text(saved), "running_term": str(running())}


def _membership_fingerprint(student_ids: set[int]) -> str:
    return hashlib.sha256(
        ",".join(str(sid) for sid in sorted(student_ids)).encode("ascii")
    ).hexdigest()


def resolve_exam_section_enrollment(
    enrolled_sets: dict[str, set[int]],
    *,
    of: Term,
    course_meta: dict[str, dict] | None = None,
    section_by_student: dict[int, str] | None = None,
    program_by_student: dict[int, str] | None = None,
    operations_sections: dict[str, list[dict]] | None = None,
    members_out: dict[str, dict[tuple[str, str], frozenset[int]]] | None = None,
) -> dict[str, list[dict]]:
    """Match registrar links by student and source code inside each identity.

    Arabic catalogue names need not equal a plan's English name. The caller's
    canonical course population already disambiguates shared course codes.
    Forecast, working/scenario and other-campus links cannot supply evidence of
    a registered section. Multiple real links are reported, never guessed away.
    ``of`` is the term the population was read from; every group names it.

    ``members_out``, when given, receives the member set behind every returned
    group, keyed ``{course: {(section_key, gender): frozenset(ids)}}``. They are
    the very sets each ``membership_fingerprint`` is computed from, so a reader
    that needs the students can never disagree with the fingerprint. Nothing is
    added to the returned groups: saved runs keep holding no student IDs.
    """
    all_students = {int(sid) for sids in enrolled_sets.values() for sid in sids}
    if not all_students:
        if operations_sections is not None:
            operations_sections.update({code: [] for code in enrolled_sets})
        if members_out is not None:
            members_out.update({code: {} for code in enrolled_sets})
        return {code: [] for code in enrolled_sets}
    course_meta = course_meta or {}
    if section_by_student is None:
        section_by_student = dict(
            Student.objects.filter(student_id__in=all_students).values_list("student_id", "section")
        )
    if operations_sections is not None and program_by_student is None:
        program_by_student = dict(
            Student.objects.filter(student_id__in=all_students).values_list("student_id", "program")
        )
    source_codes = {
        display: normalize_code(
            course_meta.get(display, {}).get("source_course_code")
            or (display.rsplit(" (", 1)[0] if display.endswith(")") else display)
        )
        for display in enrolled_sets
    }
    candidates: dict[tuple[int, str], dict[int, dict]] = defaultdict(dict)
    # Read the term's links and keep this population's, rather than send
    # ``student_id IN (...)`` with thousands of IDs: SQLite answers that
    # ~20x slower than it reads every link of the term.
    links = exam_timetable_links(of=of).values(
        "student_id",
        "term_section_id",
        "term_section__course_key",
        "term_section__section",
        "term_section__course_code",
        "term_section__course_number",
    )
    wanted = set(source_codes.values())
    for row in links:
        sid = int(row["student_id"])
        if sid not in all_students:
            continue
        code = _section_course_key(
            SimpleNamespace(
                course_key=row["term_section__course_key"],
                course_code=row["term_section__course_code"],
                course_number=row["term_section__course_number"],
            )
        )
        label = str(row["term_section__section"] or "")
        allowed_gender = section_gender(label)
        if code not in wanted or not label.strip() or allowed_gender == OTHER_BRANCH_SECTION_COHORT:
            continue
        cohort = str(section_by_student.get(sid, "") or "").strip().upper()
        if cohort not in {"M", "F"} or (allowed_gender and allowed_gender != cohort):
            continue
        candidates[(sid, code)][row["term_section_id"]] = {
            "term_section_id": row["term_section_id"],
            "section": label,
        }

    section_ids = {section_id for rows in candidates.values() for section_id in rows}
    room_counts: dict[int, Counter] = defaultdict(Counter)
    instructors: dict[int, set[str]] = defaultdict(set)
    for section_id, room, instructor in TermSectionMeeting.objects.filter(
        term_section_id__in=section_ids
    ).values_list("term_section_id", "room", "instructor"):
        if str(room or "").strip():
            room_counts[section_id][str(room).strip()] += 1
        if str(instructor or "").strip():
            instructors[section_id].add(str(instructor).strip())
    preferred = {
        section_id: min(counts, key=lambda room: (-counts[room], room))
        for section_id, counts in room_counts.items()
    }

    result: dict[str, list[dict]] = {}
    for display, student_ids in enrolled_sets.items():
        groups: dict[tuple[str, str], dict] = {}
        members: dict[tuple[str, str], set[int]] = defaultdict(set)
        for raw_sid in sorted(student_ids):
            sid = int(raw_sid)
            cohort = str(section_by_student.get(sid, "") or "").strip().upper()
            matches = candidates.get((sid, source_codes[display]), {})
            status = "mapped" if len(matches) == 1 else "ambiguous" if matches else "missing"
            match = next(iter(matches.values())) if status == "mapped" else {}
            gender = cohort if cohort in {"M", "F"} else "U"
            section_id = match.get("term_section_id")
            key = f"term-section:{section_id}" if section_id else f"unmapped:{gender}:{status}"
            group_key = (key, gender)
            groups.setdefault(
                group_key,
                {
                    "section": match.get("section", ""),
                    "section_key": key,
                    "term_section_id": section_id,
                    "mapping_status": status,
                    "mapping_source": EXAM_ENROLLMENT_SOURCE if status == "mapped" else "",
                    "academic_year": of.year,
                    "term": of.term,
                    "gender": gender,
                    "preferred_room": preferred.get(section_id, ""),
                },
            )
            members[group_key].add(sid)
        result[display] = [
            {
                **groups[key],
                "student_count": len(members[key]),
                "membership_fingerprint": _membership_fingerprint(members[key]),
            }
            for key in sorted(
                groups,
                key=lambda key: (
                    groups[key]["gender"],
                    groups[key]["mapping_status"] != "mapped",
                    groups[key]["section"],
                    key[0],
                ),
            )
        ]
        if members_out is not None:
            members_out[display] = {key: frozenset(members[key]) for key in groups}
        if operations_sections is not None:
            captured = []
            for group in result[display]:
                group_members = members[(group["section_key"], group["gender"])]
                program_counts = Counter(
                    str((program_by_student or {}).get(sid) or "").strip().upper()
                    for sid in group_members
                )
                names = sorted(instructors.get(group["term_section_id"], set()))
                captured.append(
                    {
                        key: group[key]
                        for key in (
                            "section",
                            "section_key",
                            "term_section_id",
                            "mapping_status",
                            "mapping_source",
                            "academic_year",
                            "term",
                            "gender",
                            "student_count",
                        )
                    }
                    | {
                        "program_counts": dict(sorted(program_counts.items())),
                        "instructors": names,
                        # Student timetable scraping verifies section membership,
                        # but instructor names themselves are imported meeting data.
                        "instructor_source": "recorded_section_meetings" if names else "",
                        "instructor_status": "recorded"
                        if names
                        else ("missing" if group["mapping_status"] == "mapped" else "unavailable"),
                    }
                )
            operations_sections[display] = captured
    return result


def summarize_exam_section_mapping(enrollment: dict, course_meta: dict | None = None) -> dict:
    """Counts are exam enrolments, so one student may occur in several courses."""
    metadata = course_meta or {}
    result = {
        "mapped_sections": 0,
        "mapped_enrollments": 0,
        "missing_enrollments": 0,
        "ambiguous_enrollments": 0,
        "details": [],
    }
    mapped_keys: set[tuple[str, str]] = set()
    for code, groups in enrollment.items():
        for group in groups:
            status = group["mapping_status"]
            result[f"{status}_enrollments"] += int(group["student_count"])
            if status == "mapped":
                mapped_keys.add((code, group["section_key"]))
            else:
                result["details"].append(
                    {
                        "course_code": code,
                        **{
                            key: metadata.get(code, {}).get(key, "")
                            for key in ("course_identity", "course_name", "source_course_code")
                        },
                        "gender": group["gender"],
                        "mapping_status": status,
                        "student_count": group["student_count"],
                        "reason": "multiple_recorded_sections"
                        if status == "ambiguous"
                        else "no_recorded_section",
                    }
                )
    result["mapped_sections"] = len(mapped_keys)
    return result


def exam_section_part(group: dict) -> dict:
    """Capture room demand without changing its teaching-section identity."""
    if "section_key" not in group:
        return {
            "section": group["section"],
            "student_count": group["student_count"],
            "_split_from": group.get("_split_from", ""),
        }
    return {
        key: group.get(key)
        for key in (
            "section",
            "section_key",
            "term_section_id",
            "mapping_status",
            "gender",
            "student_count",
        )
    }


def annotate_exam_room_groups(entries: list[dict]) -> None:
    """Number room parts separately; never parse or append to official names."""
    for entry in entries:
        assignments: dict[str, list[int]] = defaultdict(list)
        for index, room in enumerate(entry.get("rooms", [])):
            for part in room.get("section_parts", []):
                key = part.get("section_key")
                if key and index not in assignments[key]:
                    assignments[key].append(index)
        for index, room in enumerate(entry.get("rooms", [])):
            parts = room.get("section_parts", [])
            numbered = [part for part in parts if part.get("section_key")]
            if not numbered:
                continue
            # A section split by capacity can be repacked into one room; combine
            # its fragments before reporting this room's actual section counts.
            merged: dict[str, dict] = {}
            for part in numbered:
                key = part["section_key"]
                if key in merged:
                    merged[key]["student_count"] += part["student_count"]
                else:
                    merged[key] = dict(part)
            parts = list(merged.values())
            for part in parts:
                indices = assignments[part["section_key"]]
                part["room_group_index"] = indices.index(index) + 1
                part["room_group_count"] = len(indices)
            room["section_parts"] = parts
            room["section"] = " + ".join(dict.fromkeys(p["section"] for p in parts if p["section"]))
            room["mapping_status"] = (
                parts[0]["mapping_status"]
                if len({p["mapping_status"] for p in parts}) == 1
                else "mixed"
            )
            room["room_group"] = ""
            if any(p["room_group_count"] > 1 for p in parts):
                room["room_group"] = "; ".join(
                    (f"{p['section'] or 'Section not recorded'}: " if len(parts) > 1 else "")
                    + f"{p['room_group_index']}/{p['room_group_count']}"
                    for p in parts
                )
