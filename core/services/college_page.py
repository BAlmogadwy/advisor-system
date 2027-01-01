"""Read the college's page of sections (شعب المقررات لكلية) into the real sections.

The page is the registrar's own list: courses, sections, times, seats and who teaches. It has
no rooms; those come with the students' own timetables. One reading makes or renews sections
and gives every teacher's name its person (``core.services.people_names``).

- What the page says wins; an empty cell changes nothing.
- How many are registered in a section is known for the day of the last page and no longer: where
  the page of the whole college does not say it, the number we have is taken away.
- Of two classes on one day it often prints only one: ours stay on a day where it prints
  nothing new. A section known only from the page may lack such a class until its students
  are read.
- A meeting whose day and times stay keeps its row, and so its room.
- A row without a time, a teacher and a registered student is no section yet: skipped, counted.
  Where we do have times for it, the registrar has closed it since: it is marked closed, and
  offered to nobody until it has a time or a student again. Its times and rooms stay.
- A section we have and the page does not is counted for the reader and stays: with it would go
  the registrations of its students.
- Programmes come from the study plans, for a section that has none. The page has no such column.
  A section of the NEXT term gets them too when all it has is what its first students showed:
  they say who is in it so far, and it would be offered to nobody else.
- The page is read into the sections of ITS term: the running one or the next, whose sections
  are read while the exams of the running one are still held. A page of any other term is
  refused, and so is one that does not say its year, term and side.
"""

from __future__ import annotations

import hashlib
import json
import re
from collections import Counter, defaultdict
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from django.db import transaction

from core.models import (
    Instructor,
    ProgrammeRequirement,
    StudentTermSection,
    TermSection,
    TermSectionMeeting,
    TermSectionProgram,
)
from core.services import people_names, real_sections
from core.services.course_identity import registrar_course_name
from core.services.faculty_sections_import import (
    FacultySectionRow,
    PageHeader,
    parse_college_page,
)
from core.services.people_names import KNOWN, NEW, QUESTION, TEACHER, Found, Incoming
from core.services.section_programmes import (
    is_the_course,
    normalize_section_program,
    plans_of_electives,
)
from core.services.section_snapshot_guard import section_snapshot_operation_guard
from core.services.student_helpers import normalize_code
from core.services.student_sections import section_gender
from core.services.timetable_snapshots import REGISTRAR_SOURCES

SOURCE_TAG = "college_page"
#: The mark of a teacher the registrar named; the timetable engine never overwrites it.
TEACHER_SOURCE = "registrar_faculty_sections"
_SPAN = re.compile(r"(\d{1,2}):(\d{2})\s*-\s*(\d{1,2}):(\d{2})")
_CODE = re.compile(r"^([A-Z]+)(\d.*)$")
Time = tuple[str, str, str]


class PageRefused(ValueError):
    """This page is not read at all. The text says why, in both languages."""

    def __init__(self, en: str, ar: str, code: str) -> None:
        self.text, self.text_ar, self.code = en, ar, code
        super().__init__(en)


@dataclass(frozen=True)
class CollegePage:
    header: PageHeader
    rows: tuple[FacultySectionRow, ...]
    #: Rows that are no section: without time, teacher and students / unreadable / of the
    #: other side / printed twice in two ways.
    empty: tuple[FacultySectionRow, ...]
    unreadable: int
    other_side: int
    contradictions: int
    #: The second way, of the sections printed in two.
    left_out: tuple[FacultySectionRow, ...] = ()


@dataclass
class _Line:
    """One section of the page beside what we have of it."""

    row: FacultySectionRow
    times: tuple[Time, ...]
    section: TermSection | None
    had: tuple[Time, ...]
    links: tuple[str, ...]
    #: What the study plans give it; a programme its students showed can be among them.
    new_links: tuple[str, ...]
    teacher: Instructor | None
    key: str

    @property
    def new_times(self) -> bool:
        return bool(self.times) and self.times != self.had


@dataclass(frozen=True)
class _Closed:
    """A real section with times here that the page prints without a time and a student."""

    row: FacultySectionRow
    section: TermSection
    #: How many students the registrar's own records have there; they keep it.
    students: int


@dataclass
class _Plan:
    page: CollegePage
    lines: list[_Line]
    names: dict[str, Found] = field(default_factory=dict)
    not_on_page: int = 0
    closed: list[_Closed] = field(default_factory=list)
    #: Closed here, and the page has a time or a student for it again.
    opened: list[TermSection] = field(default_factory=list)
    #: With a number of registered students from an older page, which this one does not give.
    outdated: list[TermSection] = field(default_factory=list)


# ── Reading the file ─────────────────────────────────────────────


def looks_like_college_page(raw: bytes) -> bool:
    return bool(parse_college_page(raw)[1].rows)


def read_page(raw: bytes) -> CollegePage:
    header, parsed = parse_college_page(raw)
    if not parsed.rows:
        raise PageRefused(
            "This is not the college's page of sections: no section could be read from it.",
            "هذه ليست صفحة شعب المقررات للكلية: لم تُقرأ منها أي شعبة.",
            "NOT_THE_PAGE",
        )
    if not (header.year and header.term and header.side):
        raise PageRefused(
            "The page does not say its year, term and side (men or women), so nothing was "
            "read. Save the whole page from the portal and try again.",
            "لا تذكر الصفحة السنة والفصل ونوع الدراسة (طلاب أو طالبات)، فلم يُقرأ شيء. "
            "احفظ الصفحة كاملة من البوابة ثم حاول مرة أخرى.",
            "NO_HEADER",
        )
    page, (now, following) = _term_of(header), real_sections.open_terms()
    if page not in (now, following):
        raise PageRefused(
            f"The page is of term {page}. The current term here is {now} and the next is "
            f"{following}. Nothing was read.",
            f"الصفحة للفصل {page}، والفصل الحالي هنا هو {now} والتالي {following}. لم يُقرأ شيء.",
            "OTHER_TERM",
        )
    rows, empty, other_side = [], [], 0
    for row in parsed.rows:
        if section_gender(row.section) not in ("", header.side):
            other_side += 1
        elif not row.meetings and not row.has_instructor and not row.registered:
            empty.append(row)
        else:
            rows.append(row)
    return CollegePage(
        header,
        tuple(rows),
        tuple(empty),
        parsed.skipped,
        other_side,
        parsed.duplicates,
        tuple(row for row in parsed.left_out if section_gender(row.section) in ("", header.side)),
    )


def _term_of(header: PageHeader) -> real_sections.Term:
    return real_sections.as_term(header.year, header.term)


def _times(row: FacultySectionRow) -> tuple[Time, ...]:
    found = set()
    for day, text in row.meetings.items():
        for h1, m1, h2, m2 in _SPAN.findall(text):
            start, end = f"{int(h1):02d}:{m1}", f"{int(h2):02d}:{m2}"
            if start < end:
                found.add((day.upper(), start, end))
    return tuple(sorted(found))


def _with_left_out(times: tuple[Time, ...], had: tuple[Time, ...]) -> tuple[Time, ...]:
    """The page's times, and ours on each day where all that it prints is known to us."""
    days = {one[0] for one in times} - {one[0] for one in times if one not in had}
    return tuple(sorted({*times, *(one for one in had if one[0] in days)}))


# ── Comparing it with what we have ───────────────────────────────


def _programmes_of(header: PageHeader, codes: Iterable[str]) -> Mapping[str, list[tuple[str, str]]]:
    """Course code to (programme, the course's name there): the study plans, and the electives
    of this term and side."""
    assert header.term is not None  # a page without its term is refused before
    wanted = set(codes)
    found: dict[str, list[tuple[str, str]]] = defaultdict(list)
    for program, code, name in ProgrammeRequirement.objects.values_list(
        "program", "course_code", "course_name"
    ):
        if normalize_code(code) in wanted:
            found[normalize_code(code)].append((normalize_section_program(program), name or ""))
    for code, plans in plans_of_electives(header.year, header.term, side=header.side).items():
        found[code] += plans
    return found


def _compare(page: CollegePage) -> _Plan:
    side, term = page.header.side, _term_of(page.header)
    of_the_term = real_sections.of_term(*term)
    ours = {(one.course_key, one.section): one for one in of_the_term}
    times: dict[int, set[Time]] = defaultdict(set)
    for section_id, day, start, end in TermSectionMeeting.objects.filter(
        term_section__in=of_the_term
    ).values_list("term_section_id", "day", "start_time", "end_time"):
        times[section_id].add((day, start, end))
    links: dict[int, set[str]] = defaultdict(set)
    settled: set[int] = set()
    shown_is_enough = term == real_sections.running()
    for section_id, program, source in TermSectionProgram.objects.filter(
        term_section__in=of_the_term
    ).values_list("term_section_id", "program", "assignment_source"):
        links[section_id].add(program)
        if shown_is_enough or source != "observed":
            settled.add(section_id)
    teachers = {
        (one.course_key, one.section): one.instructor
        for one in real_sections.teachers_of_term(*term)
        .filter(role="primary")
        .select_related("instructor")
    }
    plans = _programmes_of(page.header, {row.course_key for row in page.rows})
    lines = []
    for row in page.rows:
        section = ours.get((row.course_key, row.section))
        had = tuple(sorted(times[section.pk])) if section else ()
        have = tuple(sorted(links[section.pk])) if section else ()
        served = {
            program
            for program, name in plans.get(row.course_key, ())
            if program and is_the_course(row.course_name, name)
        }
        lines.append(
            _Line(
                row=row,
                times=_with_left_out(_times(row), had),
                section=section,
                had=had,
                links=have,
                new_links=() if section and section.pk in settled else tuple(sorted(served)),
                teacher=teachers.get((row.course_key, row.section)),
                key=people_names.name_key(row.instructor),
            )
        )
    plan = _Plan(page, lines)
    plan.names = people_names.check(_incoming(plan), TEACHER)
    printed = (*page.rows, *page.empty)
    on_page = {(row.course_key, row.section) for row in printed}
    courses = {row.course_key for row in page.rows}
    plan.not_on_page = sum(
        1
        for key, label in ours
        if key in courses and section_gender(label) == side and (key, label) not in on_page
    )
    plan.closed, plan.opened = _closed_and_opened(page, ours, times)
    if not page.header.department:
        # Students are told the free seats of this side with the day of this page.
        said = {(row.course_key, row.section) for row in page.rows if row.registered is not None}
        plan.outdated = [
            section
            for key, section in ours.items()
            if section.registered_count is not None
            and section_gender(section.section) == side
            and key not in said
        ]
    return plan


def _closed_and_opened(
    page: CollegePage,
    ours: Mapping[tuple[str, str], TermSection],
    times: Mapping[int, set[Time]],
) -> tuple[list[_Closed], list[TermSection]]:
    """The sections the page has closed, and those closed here that it has open again."""
    printed = defaultdict(list)
    for row in (*page.rows, *page.empty, *page.left_out):
        printed[row.course_key, row.section].append(row)
    found, opened = {}, []
    for key, rows in printed.items():
        section = ours.get(key)
        if section is None:
            continue
        if any(_times(row) or row.registered for row in rows):
            if section.closed:
                opened.append(section)
        # A number that could not be read is None: it does not say that nobody is there.
        elif times.get(section.pk) and not any(
            row.meetings or row.registered is None for row in rows
        ):
            found[section.pk] = (rows[0], section)
    students = Counter(
        StudentTermSection.objects.filter(
            term_section__in=found,
            source__in=REGISTRAR_SOURCES,
            academic_year=str(page.header.year),
            term=str(page.header.term),
        ).values_list("term_section_id", flat=True)
    )
    closed = sorted(
        (_Closed(row, section, students[pk]) for pk, (row, section) in found.items()),
        key=lambda one: (one.row.course_key, one.row.section),
    )
    return closed, opened


def _incoming(plan: _Plan) -> list[Incoming]:
    side = frozenset({plan.page.header.side})
    return [Incoming(line.row.instructor, side) for line in plan.lines if line.key]


def _fingerprint(plan: _Plan) -> str:
    """Of the page and of everything here that the reading would change or ask about."""
    said = [
        [
            [
                line.row.course_key,
                line.row.section,
                line.row.course_name,
                line.row.instructor,
                line.row.capacity,
                line.row.registered,
                line.times,
                line.new_links,
            ],
            [
                line.section.pk if line.section else None,
                line.section.course_name if line.section else "",
                line.section.available_capacity if line.section else None,
                line.section.registered_count if line.section else None,
                line.had,
                line.links,
                line.teacher.pk if line.teacher else None,
            ],
        ]
        for line in plan.lines
    ]
    names = [
        [
            key,
            one.status,
            one.person_id,
            [who.person_id for who in one.candidates],
            one.old_row.pk if one.old_row else None,
        ]
        for key, one in sorted(plan.names.items())
    ]
    header = plan.page.header
    closed = [[one.section.pk, one.section.closed] for one in plan.closed]
    opened = [section.pk for section in plan.opened]
    outdated = [[section.pk, section.registered_count] for section in plan.outdated]
    whole = [header.year, header.term, header.side, said, names, closed, opened, outdated]
    return hashlib.sha256(json.dumps(whole, ensure_ascii=True).encode()).hexdigest()


# ── What the reader sees first ───────────────────────────────────


def _other_teacher(line: _Line, names: Mapping[str, Found]) -> bool:
    """Whether the page names somebody else than the section's teacher until now."""
    if line.teacher is None or not line.key:
        return False
    found = names[line.key]
    if found.old_row is not None:
        return found.old_row.pk != line.teacher.pk
    if found.status == KNOWN:
        return found.person_id != line.teacher.person_id
    return found.status == NEW


def _summary(plan: _Plan) -> dict[str, Any]:
    page = plan.page
    lines = plan.lines
    return {
        "impact": {
            "sections_unique": len(lines),
            "meeting_rows_unique": sum(len(line.times) for line in lines),
            "sections_new": sum(line.section is None for line in lines),
            "sections_existing": sum(line.section is not None for line in lines),
            "membership_adds": sum(len({*line.new_links} - {*line.links}) for line in lines),
            "predicted_fully_unassigned_sections": sum(
                not line.links and not line.new_links for line in lines
            ),
            "programme_assignments_effective": sum(
                len({*line.links, *line.new_links}) for line in lines
            ),
        },
        "page": {
            "year": page.header.year,
            "term": page.header.term,
            "side": page.header.side,
            "college": page.header.college,
            "department": page.header.department,
            "empty_rows": len(page.empty),
            "unreadable_rows": page.unreadable,
            "other_side_rows": page.other_side,
            "contradictions": page.contradictions,
            "times_changed": sum(
                line.new_times and line.section is not None and bool(line.had) for line in lines
            ),
            "teachers_replaced": sum(_other_teacher(line, plan.names) for line in lines),
            "without_teacher": sum(not line.key for line in lines),
            "not_on_page": plan.not_on_page,
            "seats_unknown": len(plan.outdated),
            "closed": [
                {
                    "course_key": one.row.course_key,
                    "course_name": one.row.course_name,
                    "section": one.row.section,
                    "students": one.students,
                }
                for one in plan.closed
            ],
            "opened": [
                {
                    "course_key": section.course_key,
                    "course_name": section.course_name,
                    "section": section.section,
                }
                for section in plan.opened
            ],
        },
        "names": {
            "known": sum(one.status == KNOWN for one in plan.names.values()),
            "new": [
                {"name": one.name, "similar": list(one.similar)}
                for one in sorted(plan.names.values(), key=lambda one: one.name)
                if one.status == NEW
            ],
            "questions": [
                people_names.describe(one)
                for one in sorted(plan.names.values(), key=lambda one: one.name)
                if one.status == QUESTION
            ],
        },
    }


def _changes(plan: _Plan) -> dict[str, dict[str, Any]]:
    """What reading the page does to each section it changes, by "CS111 M1": ``new``, or the
    times and the teacher the section has until then. The counts of ``_summary``, one by one."""
    found: dict[str, dict[str, Any]] = {}
    for line in plan.lines:
        change: dict[str, Any] = {}
        if line.section is None:
            change["new"] = True
        elif line.new_times and line.had:
            change["times_were"] = line.had
        if line.teacher is not None and _other_teacher(line, plan.names):
            change["teacher_was"] = line.teacher.full_name
        if change:
            found[f"{line.row.course_key} {line.row.section}"] = change
    return found


def _table(plan: _Plan) -> list[dict[str, Any]]:
    rows = []
    for line in plan.lines:
        for day, start, end in line.times or line.had or (("", "", ""),):
            rows.append(
                {
                    "course_key": line.row.course_key,
                    "course_name": line.row.course_name,
                    "section": line.row.section,
                    "effective_programs": sorted({*line.links, *line.new_links}),
                    "day": day,
                    "start_time": start,
                    "end_time": end,
                    "available_capacity": line.row.capacity,
                    "registered_count": line.row.registered,
                    "room": "",
                    "instructor": line.row.instructor,
                    "source_tag": SOURCE_TAG,
                }
            )
    return rows


def preview(raw: bytes) -> dict[str, Any]:
    plan = _compare(read_page(raw))
    rows = _table(plan)
    count = len(plan.lines)
    return {
        **_summary(plan),
        "kind": "college_page",
        "source_tag": SOURCE_TAG,
        "default_programs": [],
        "preview_fingerprint": _fingerprint(plan),
        "confirmation_phrase": f"IMPORT {count}",
        "can_import": count > 0,
        "total_rows": len(rows),
        "preview_rows": rows,
        "changes": _changes(plan),
    }


# ── Writing it ───────────────────────────────────────────────────


class PageChanged(ValueError):
    """Something changed after the reader looked."""


def link_teacher(
    term: real_sections.Term,
    course_key: str,
    section: str,
    teacher: Instructor,
    role: str = "primary",
) -> str:
    """Make ``teacher`` the one the registrar names for this real section of that term."""
    rows = real_sections.teachers_of_term(*term).filter(course_key=course_key, section=section)
    # Probe by the identity the unique index enforces, (term, course_key, section, instructor),
    # which carries no role: a probe on the role alone cannot see the row it would hit.
    own = rows.filter(instructor=teacher).first()
    holder = rows.filter(role=role).first()
    if own is not None:
        if own.role == role:
            return "unchanged"
        # Free the role first: a section has one primary teacher at any moment.
        if holder is not None and holder.pk != own.pk:
            holder.delete()
        own.role, own.source = role, TEACHER_SOURCE
        own.save(update_fields=["role", "source", "updated_at"])
        return "updated"
    if holder is not None:
        holder.instructor, holder.source = teacher, TEACHER_SOURCE
        holder.save(update_fields=["instructor", "source", "updated_at"])
        return "updated"
    rows.create(
        academic_year=term.year,
        term=term.term,
        course_key=course_key,
        section=section,
        instructor=teacher,
        role=role,
        source=TEACHER_SOURCE,
    )
    return "created"


def teachers_named(
    incoming: Iterable[Incoming], *, source: str, by: str, answers: Mapping[str, str] | None = None
) -> tuple[dict[str, Instructor], people_names.Settled, int]:
    """The teacher of each name, by its key; a name with an open question has none."""
    settled = people_names.settle(incoming, TEACHER, source=source, by=by, answers=answers)
    teachers, made = {}, 0
    for key, person in settled.people.items():
        teacher, new = people_names.teacher_of(person)
        if new:
            teacher.full_name_ar = teacher.full_name  # the page is Arabic
            teacher.save(update_fields=["full_name_ar"])
        teachers[key] = teacher
        made += new
    return teachers, settled, made


def store(
    raw: bytes,
    *,
    expected_fingerprint: str,
    by: str,
    answers: Mapping[str, str] | None = None,
) -> dict[str, Any]:
    """Write the page as it was shown, or raise ``PageChanged`` and write nothing."""
    from core.services.db_admin_ops import create_backup_snapshot

    changed = "The sections or the names changed after Preview. Run Preview again."
    page = read_page(raw)
    with section_snapshot_operation_guard(blocking=False) as acquired:
        if not acquired:
            raise ValueError(
                "Another current section snapshot operation is in progress; retry shortly."
            )
        if _fingerprint(_compare(page)) != expected_fingerprint:
            raise PageChanged(changed)
        backup = create_backup_snapshot()
        if backup.get("ok") is not True:
            raise RuntimeError("Database backup failed; no sections were imported")
        with transaction.atomic():
            people_names.hold_the_list()
            plan = _compare(page)
            if _fingerprint(plan) != expected_fingerprint:
                raise PageChanged(changed)
            summary = _summary(plan)
            teachers, settled, made = teachers_named(
                _incoming(plan), source=SOURCE_TAG, by=by, answers=answers
            )
            _mark([one.section for one in plan.closed if not one.section.closed], closed=True)
            _mark(plan.opened, closed=False)
            TermSection.objects.filter(pk__in=[one.pk for one in plan.outdated]).update(
                registered_count=None, updated_at=datetime.now(UTC).isoformat()
            )
            counts = {"created": 0, "updated": 0, "unchanged": 0}
            term = _term_of(page.header)
            for line in plan.lines:
                _write_section(line, page.header)
                if line.key in teachers:
                    done = link_teacher(
                        term, line.row.course_key, line.row.section, teachers[line.key]
                    )
                    counts[done] += 1
    waiting = {one.key for one in settled.open}
    return {
        **summary,
        "kind": "college_page",
        "backup": backup,
        "people": {
            "new_people": settled.made,
            "new_teachers": made,
            "teachers": len(teachers),
            "sections_with_teacher": sum(counts.values()),
            "teacher_links": counts,
            "waiting": [one.name for one in settled.open],
            "sections_waiting": sum(line.key in waiting for line in plan.lines),
        },
    }


def _mark(sections: Iterable[TermSection], *, closed: bool) -> None:
    TermSection.objects.filter(pk__in=[one.pk for one in sections]).update(
        closed=closed, updated_at=datetime.now(UTC).isoformat()
    )


def _write_section(line: _Line, header: PageHeader) -> None:
    row, section = line.row, line.section
    now = datetime.now(UTC).isoformat()
    if section is None:
        split = _CODE.match(row.course_key)
        assert split is not None  # the page reader takes letters then digits only
        term = _term_of(header)
        section = TermSection.objects.create(
            academic_year=term.year,
            term=term.term,
            source_tag=SOURCE_TAG,
            source_file=f"{SOURCE_TAG}_{header.year}_{header.term}_{header.side}",
            course_code=split.group(1),
            course_number=split.group(2),
            course_key=row.course_key,
            course_name=row.course_name,
            section=row.section,
            available_capacity=row.capacity,
            registered_count=row.registered,
            created_at=now,
            updated_at=now,
        )
    else:
        changed: dict[str, Any] = {}
        if row.capacity is not None and row.capacity != section.available_capacity:
            changed["available_capacity"] = row.capacity
        if row.registered is not None and row.registered != section.registered_count:
            changed["registered_count"] = row.registered
        # Another way of writing the same name is no change; another name is another course.
        if row.course_name and registrar_course_name(row.course_name) != registrar_course_name(
            section.course_name
        ):
            changed["course_name"] = row.course_name
        if changed or line.new_times:
            TermSection.objects.filter(pk=section.pk).update(**changed, updated_at=now)
    if line.new_times:
        gone = [
            one.pk
            for one in TermSectionMeeting.objects.filter(term_section=section)
            if (one.day, one.start_time, one.end_time) not in line.times
        ]
        TermSectionMeeting.objects.filter(pk__in=gone).delete()
        TermSectionMeeting.objects.bulk_create(
            TermSectionMeeting(
                term_section=section,
                day=day,
                start_time=start,
                end_time=end,
                created_at=now,
                updated_at=now,
            )
            for day, start, end in line.times
            if (day, start, end) not in line.had
        )
    TermSectionProgram.objects.bulk_create(
        [
            TermSectionProgram(term_section=section, program=program, assignment_source="import")
            for program in line.new_links
        ],
        update_conflicts=True,
        unique_fields=["term_section", "program"],
        update_fields=["assignment_source"],
    )
