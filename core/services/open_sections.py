"""The sections open to one student in one term, as every page shows them to that student.

ONE READER. The planner, the page of a course, the page of a request and what staff read beside
one ask here which sections of a course the student may take, when they meet and whether a seat is
free, so no page offers what another one does not.

WHICH ONES. The sections of the term for the student's programme and their side of the college,
that the registrar has not closed and whose every class has a day and two times. The planner's one
promise about a timetable is that no two classes clash, and of a missing time nothing can be
promised; the build leaves the same ones out. Where the student's record does not say the
programme or the side there are none: neither is guessed.

BESIDE A WEEK. `beside` compares the sections of one course with the classes a student has, for
the pages that show both.

SEATS. The college's page gives the limit of a section and how many are registered. Both are as old
as the day that page was uploaded, and they count for `SEATS_FRESH_DAYS` days. After that, or where
the day or a number is not on file, nothing is known of the seats, which is neither 0 nor a free
seat. What is shown is never held for anybody: the portal decides.

WHETHER THERE IS A SEAT. `walls` says of a whole course what somebody meets who looks for a seat in
it, for one student and for all who need a course. Every section open to them counts there, also
one whose times are not on file yet: it is a section, though no timetable can be planned with it.
"""

from __future__ import annotations

import json
from collections import defaultdict
from collections.abc import Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from functools import cached_property
from typing import Any, NamedTuple

from django.utils import timezone

from core.models import AuditLog, Student, TermSection
from core.services import real_sections
from core.services.class_week import clash_days, in_week_order, label_order
from core.services.course_identity import SharedCodes
from core.services.real_sections import Term
from core.services.section_programmes import filter_sections_for_program
from core.services.student_helpers import normalize_code
from core.services.student_plan import is_online
from core.services.student_sections import (
    cohort_of_student_section,
    gender_section_filter,
    section_is_open_to,
)

#: For so many days after the upload of the college's page its seat numbers are told to students.
SEATS_FRESH_DAYS = 7
#: The entry the upload leaves in the log.
_PAGE_UPLOADED = "sections_import.college_page"

#: What somebody meets who looks for a seat in a course: a section with a free seat; sections, but
#: nobody here can say whether one has a seat; sections that are all full; no section that is open
#: to them; or no section of any course, because those of the term are not here yet.
SEAT = "SEAT"
SEATS_UNKNOWN = "SEATS_UNKNOWN"
ALL_FULL = "ALL_FULL"
NO_SECTION = "NO_SECTION"
NOT_PUBLISHED = "NOT_PUBLISHED"


def seats_uploaded(term: Term) -> dict[str, date]:
    """The day the college's page of each side ('M', 'F') was last uploaded for ``term``. Only the
    log says it: the sections themselves are also written when a student's timetable is read. The
    page of one department says nothing of the others, whose numbers stay as old as they were."""
    found: dict[str, date] = {}
    for stamp, details in (
        AuditLog.objects.filter(action=_PAGE_UPLOADED, status="success")
        .order_by("-pk")
        .values_list("ts_utc", "details_json")[:200]
    ):
        try:
            page = json.loads(details)["page"]
            side = str(page["side"])
            if page.get("department"):
                continue
            if (str(page["year"]), str(page["term"])) == term and side not in found:
                found[side] = timezone.localdate(datetime.fromisoformat(stamp))
        except (KeyError, TypeError, ValueError):
            continue
        if len(found) == 2:
            break
    return found


def _count(day: date | None) -> bool:
    """Whether the seat numbers that were uploaded on ``day`` still count."""
    return day is not None and timezone.localdate() - day <= timedelta(days=SEATS_FRESH_DAYS)


def _free(section: TermSection, counts: bool) -> int | None:
    """The free seats of a section, None where they are not known. More can be registered than
    the limit; there are no fewer than no seats."""
    free = real_sections.free_seats(section.available_capacity, section.registered_count)
    return max(0, free) if counts and free is not None else None


class Seeker(NamedTuple):
    """Somebody who looks for a seat in a course: their programme and their side ('M', 'F')."""

    program: str
    side: str
    code: str


@dataclass(frozen=True)
class Wall:
    """What they meet (`SEAT`, `SEATS_UNKNOWN`, `ALL_FULL`, `NO_SECTION`, `NOT_PUBLISHED`)."""

    kind: str
    #: The sections with a free seat and how many each has, the one with the most first.
    free: tuple[tuple[str, int], ...] = ()


def walls(term: Term, seekers: Iterable[Seeker], fresh: Collection[str]) -> dict[Seeker, Wall]:
    """What each of ``seekers`` meets, in a fixed number of questions. ``fresh``: the sides whose
    seat numbers count."""
    seekers = set(seekers)
    codes = {one.code for one in seekers}
    if not codes:
        return {}
    shared = SharedCodes(codes)
    offered: dict[str, list[TermSection]] = defaultdict(list)
    for section in (
        real_sections.of_term(*term).filter(course_key__in=codes).prefetch_related("program_links")
    ):
        offered[normalize_code(section.course_key)].append(section)
    here: dict[str, bool] = {}
    found: dict[Seeker, Wall] = {}
    for one in seekers:
        seats = {
            str(section.section): _free(section, one.side in fresh)
            for section in offered[one.code]
            if section_is_open_to(section, cohort=one.side, program=one.program, shared=shared)
        }
        free = [(label, n) for label, n in seats.items() if n]
        if free:
            kind = SEAT
        elif seats:
            kind = SEATS_UNKNOWN if None in seats.values() else ALL_FULL
        else:
            if one.side not in here:
                here[one.side] = _published(term, one.side)
            kind = NO_SECTION if here[one.side] else NOT_PUBLISHED
        found[one] = Wall(
            kind, tuple(sorted(free, key=lambda each: (-each[1], label_order(each[0]))))
        )
    return found


def _published(term: Term, side: str) -> bool:
    """Whether the sections of the term are here for one side of the college: any with a class."""
    return (
        real_sections.of_term(*term)
        .filter(gender_section_filter(side), meetings__isnull=False)
        .exists()
    )


def fresh_sides(term: Term) -> frozenset[str]:
    """The sides of the college whose seat numbers count today."""
    return frozenset(side for side, day in seats_uploaded(term).items() if _count(day))


@dataclass(frozen=True)
class OpenSections:
    """What is open to one student in one term, for one page: the student's record and the day of
    the seats are read once."""

    student_id: int
    term: Term
    #: Staff read the numbers at any age, as their checks do, beside the day they are from.
    any_age: bool = False

    @cached_property
    def _student(self) -> tuple[str, str]:
        """Programme and side ('M', 'F'), '' where the record does not say."""
        own = Student.objects.filter(student_id=self.student_id).values_list("program", "section")
        program, side = own.first() or ("", "")
        return str(program or "").strip(), cohort_of_student_section(side)

    @property
    def program(self) -> str:
        return self._student[0]

    @property
    def known(self) -> bool:
        """Whether the record says enough to tell which sections are open to the student. Where it
        does not, that `of` finds none says nothing."""
        return all(self._student)

    @cached_property
    def seats_on(self) -> date | None:
        """The day the seat numbers are from, while they count. None: no seat is known."""
        day = seats_uploaded(self.term).get(self._student[1])
        return day if _count(day) else None

    @cached_property
    def _asked(self) -> dict[str, Wall]:
        """What was found already, so a page that asked for a whole list asks for none again."""
        return {}

    def wall(self, code: str) -> Wall | None:
        """What the student meets who looks for a seat in this course. None where their record
        does not say enough."""
        return self.walls({code}).get(code)

    def walls(self, codes: Collection[str]) -> dict[str, Wall]:
        """The same for many courses at once."""
        if not (self.known and codes):
            return {}
        program, side = self._student
        if new := set(codes) - set(self._asked):
            fresh = {side} if self.seats_on is not None else set[str]()
            found = walls(self.term, (Seeker(program, side, code) for code in new), fresh)
            self._asked.update({one.code: wall for one, wall in found.items()})
        return {code: self._asked[code] for code in codes if code in self._asked}

    @cached_property
    def _listed(self) -> dict[str, list[dict[str, Any]]]:
        """The same for the sections."""
        return {}

    def of(self, codes: Collection[str]) -> dict[str, list[dict[str, Any]]]:
        """The sections of each of those courses, by label. A course with none is not in it.

        Each with its ``id``, ``label`` and ``meetings`` in the order of the week; its ``free``
        seats, None where they are not known; and whether it is ``full``, which nobody can say
        where they are not.
        """
        if new := set(codes) - set(self._listed):
            self._listed.update(dict.fromkeys(new, []) | self._read(new))
        return {code: self._listed[code] for code in sorted(set(codes)) if self._listed[code]}

    def _read(self, codes: Collection[str]) -> dict[str, list[dict[str, Any]]]:
        from core.services.planner_builder import meetings_complete

        program, side = self._student
        found: dict[str, list[dict[str, Any]]] = {}
        if not (program and side and codes):
            return found
        counts = self.any_age or self.seats_on is not None
        for section in (
            filter_sections_for_program(real_sections.of_term(*self.term), program)
            .filter(gender_section_filter(side))
            .prefetch_related("meetings")
            .order_by("course_key", "section")
        ):
            code = normalize_code(
                section.course_key or f"{section.course_code or ''}{section.course_number or ''}"
            )
            if code not in codes:
                continue
            meetings = list(section.meetings.all())
            if not meetings_complete([(m.day, m.start_time, m.end_time) for m in meetings]):
                continue
            free = _free(section, counts)
            found.setdefault(code, []).append(
                {
                    "id": int(section.id),
                    "label": str(section.section or ""),
                    "meetings": in_week_order(
                        {
                            "day": str(m.day).strip().upper()[:3],
                            "start": str(m.start_time),
                            "end": str(m.end_time),
                            "online": is_online(m.building),
                        }
                        for m in meetings
                    ),
                    "free": free,
                    "full": free == 0,
                }
            )
        return found


def fewest_free(sections: Collection[Mapping[str, Any]]) -> int | None:
    """The free seats of a course that is taken in all of those sections, as a lecture with its
    lab: as many as the fewest of them has, and not known where one of them is not known."""
    free = [section["free"] for section in sections]
    return min(free) if free and None not in free else None


@dataclass(frozen=True)
class Choice:
    """One of a course's open sections, beside the week a student has."""

    id: int
    label: str
    meetings: Sequence[Mapping[str, Any]]
    free: int | None
    full: bool
    #: The other courses of that week with a class at the same time.
    clashes: tuple[str, ...]

    @property
    def fits(self) -> bool:
        """Whether it could be taken in that week, as far as is known here."""
        return not self.full and not self.clashes


def beside(
    sections: Iterable[Mapping[str, Any]], week: Mapping[str, Iterable[Mapping[str, Any]]]
) -> list[Choice]:
    """Those sections of one course beside the classes of the OTHER courses, by course code. What
    could be taken comes first, then what meets another class, then what is full."""
    choices = [
        Choice(
            id=section["id"],
            label=section["label"],
            meetings=section["meetings"],
            free=section["free"],
            full=section["full"],
            clashes=tuple(
                code for code, classes in week.items() if clash_days(section["meetings"], classes)
            ),
        )
        for section in sections
    ]
    return sorted(
        choices, key=lambda one: (one.full, bool(one.clashes), not one.free, label_order(one.label))
    )


__all__ = [
    "ALL_FULL",
    "Choice",
    "NOT_PUBLISHED",
    "NO_SECTION",
    "OpenSections",
    "SEAT",
    "SEATS_FRESH_DAYS",
    "SEATS_UNKNOWN",
    "Seeker",
    "Wall",
    "beside",
    "fewest_free",
    "fresh_sides",
    "seats_uploaded",
    "walls",
]
