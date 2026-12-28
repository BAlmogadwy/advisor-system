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
"""

from __future__ import annotations

import json
from collections.abc import Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from functools import cached_property
from typing import Any

from django.utils import timezone

from core.models import AuditLog, Student
from core.services import real_sections
from core.services.class_week import clash_days, in_week_order, label_order
from core.services.real_sections import Term
from core.services.section_programmes import filter_sections_for_program
from core.services.student_helpers import normalize_code
from core.services.student_plan import is_online
from core.services.student_sections import cohort_of_student_section, gender_section_filter

#: For so many days after the upload of the college's page its seat numbers are told to students.
SEATS_FRESH_DAYS = 7
#: The entry the upload leaves in the log.
_PAGE_UPLOADED = "sections_import.college_page"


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
        if day is None or timezone.localdate() - day > timedelta(days=SEATS_FRESH_DAYS):
            return None
        return day

    def of(self, codes: Collection[str]) -> dict[str, list[dict[str, Any]]]:
        """The sections of each of those courses, by label. A course with none is not in it.

        Each with its ``id``, ``label`` and ``meetings`` in the order of the week; its ``free``
        seats, None where they are not known; and whether it is ``full``, which nobody can say
        where they are not.
        """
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
            seats = (section.available_capacity, section.registered_count)
            free = real_sections.free_seats(*seats) if counts else None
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
                    # More can be registered than the limit; there are no fewer than no seats.
                    "free": None if free is None else max(0, free),
                    "full": free is not None and real_sections.is_full(*seats),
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
    "Choice",
    "OpenSections",
    "SEATS_FRESH_DAYS",
    "beside",
    "fewest_free",
    "seats_uploaded",
]
