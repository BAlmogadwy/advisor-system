"""The students that the site reads from the portal one after the other, by the Chrome helper.

There are two lists: all students of the site, and those of a file that somebody hands in
(``students_file.py``), some of whom the site may not have yet. The browser of the person who is
signed in there goes through a list and hands in the pages of one student at a time. They are stored
as after every scrape (:func:`portal_helper.read`). How far it is stands in a row for each student,
which changes in the same step as the student does. So the reading may stop anywhere, even with the
browser or the site, and goes on with who is left. What one list does leaves the other as it is.
"""

from __future__ import annotations

import logging
from typing import Any

from django.db import transaction
from django.db.models import Count, Q
from django.utils import timezone

from core.management.commands.scrape_students import StudentRefusedError
from core.models import PortalFileReading, PortalReading, ReadingFromPortal, Student
from core.services import portal_helper
from core.services.advisor_names import is_numeric_advisor_id
from core.services.caretaker_marks import BackupMissing
from core.services.scrape_student_source import PORTAL_STUDENT_ID_PATTERN, ScrapeStudentRow

logger = logging.getLogger(__name__)
State = ReadingFromPortal.State
#: The helper's word for "the portal knows no such number". Nothing else it says is final.
NO_STUDENT = "no_student"
#: The site's own words: a student it could not store, and one who is not on the list.
NOT_STORED = "not_stored"
NOT_LISTED = "not_listed"


def _table(of_file: bool) -> type[PortalFileReading] | type[PortalReading]:
    return PortalFileReading if of_file else PortalReading


def begin() -> int:
    """A new list of all students with everybody waiting, and how many they are. The one before is
    forgotten."""
    portal_helper.may_store()
    rows = [PortalReading(student_id=int(one["student_id"])) for one in portal_helper.students()]
    with transaction.atomic():
        PortalReading.objects.all().delete()
        PortalReading.objects.bulk_create(rows)
    return len(rows)


def begin_file(name: str, students: list[ScrapeStudentRow]) -> int:
    """The same with the students of a file."""
    portal_helper.may_store()
    longest = PortalFileReading._meta.get_field("file").max_length
    rows = [
        PortalFileReading(
            student_id=int(one["student_id"]),
            program=one["program"],
            section=one["section"],
            file=name[:longest],
        )
        for one in students
    ]
    with transaction.atomic():
        PortalFileReading.objects.all().delete()
        PortalFileReading.objects.bulk_create(rows)
    return len(rows)


def _how_far(of_file: bool) -> dict[str, int]:
    def those(**which: object) -> Count:
        return Count("pk", filter=Q(**which))

    return _table(of_file).objects.aggregate(
        total=Count("pk"),
        read=those(state=State.READ),
        new=those(state=State.READ, changes__gt=0),
        refused=those(state=State.REFUSED),
        failed=those(state=State.FAILED),
    )


def _new_advisors() -> int:
    """How many advisors the portal has named whom the site does not know. Their students are
    nobody's until Seed Advisors gives them a number."""
    named = Student.objects.order_by().values_list("advisor_id", flat=True).distinct()
    return sum(1 for one in named if one.strip() and not is_numeric_advisor_id(one.strip()))


def standing(*, of_file: bool = False) -> dict[str, Any]:
    """How far the reading is, who was not read, and how many advisors are new.

    ``left`` has who was not asked yet, and ``again`` who failed: what was wrong may have passed.
    Whoever was asked longest ago comes first there, so a second try that is stopped goes on too.
    ``file`` is the name of the file. A student of it whom the site does not have has no name here.
    """
    rows = _table(of_file).objects

    def those(state: State, *order: str) -> list[str]:
        found = rows.filter(state=state).order_by(*order)
        return [str(number) for number in found.values_list("pk", flat=True)]

    def about(row: PortalFileReading | PortalReading) -> dict[str, str]:
        student = here.get(row.pk)
        said = row if isinstance(row, PortalFileReading) else student
        return {
            "id": str(row.pk),
            "name": student.name if student else "",
            "program": (said and said.program) or "",
            "why": row.why,
        }

    not_read = rows.filter(state__in=(State.REFUSED, State.FAILED)).order_by("why", "pk")
    here = Student.objects.in_bulk([row.pk for row in not_read])
    found: dict[str, Any] = {
        **_how_far(of_file),
        "left": those(State.WAITING, "pk"),
        "again": those(State.FAILED, "read_at", "pk"),
        "not_read": [about(row) for row in not_read],
        "new_advisors": _new_advisors(),
    }
    if of_file:
        found["file"] = PortalFileReading.objects.values_list("file", flat=True).first() or ""
    return found


def hand_in(
    student_id: str, pages: tuple[str, str] | None, *, why: str, report: str, of_file: bool = False
) -> dict[str, Any]:
    """Stores the study plan and the timetable of one student, or why there are none.

    Raises ``ValueError`` for somebody who is not on the list, and as :func:`portal_helper.may_store`
    does where nobody may be stored now: this student then still waits. One who shows a result too
    early is asked again after all others, and the reading goes on until it is clear that the
    results are out.
    """
    known = PORTAL_STUDENT_ID_PATTERN.fullmatch(student_id)
    row = _table(of_file).objects.filter(pk=int(student_id)).first() if known else None
    if row is None:
        raise ValueError(NOT_LISTED)
    row.report, row.read_at = report, timezone.now()
    if pages is None:
        row.state, row.why = State.REFUSED if why == NO_STUDENT else State.FAILED, why
        row.save()
    else:
        _store(row, student_id, pages)
        if row.why == portal_helper.HAS_RESULT and portal_helper.results_are_out():
            raise portal_helper.ResultsAreOut
    return {"state": row.state, **_how_far(of_file)}


def _store(row: PortalFileReading | PortalReading, student_id: str, pages: tuple[str, str]) -> None:
    of_file: ScrapeStudentRow | None = None
    if isinstance(row, PortalFileReading):
        of_file = {"student_id": student_id, "program": row.program, "section": row.section}
    try:
        with transaction.atomic():
            found = portal_helper.read(student_id, *pages, save=True, of_file=of_file)
            if found["saved"]:
                row.state, row.why = State.READ, ""
                # Added up: when the answer to the first time was lost, nothing is new the second time.
                row.changes += len(found["changes"])
            else:
                row.state, row.why = State.FAILED, portal_helper.HAS_RESULT
            row.save()
        return
    except (BackupMissing, portal_helper.ResultsAreOut):
        raise
    except StudentRefusedError as exc:
        row.state, row.why = State.REFUSED, str(exc)
    except ValueError as exc:  # the pages are not whole, or not the student's: as after a scrape
        row.state, row.why = State.FAILED, str(exc)
    except Exception as exc:
        # One student must not end the reading of all: it is said, and asked for again later.
        logger.exception("A student of the list could not be stored")
        row.state, row.why, row.changes = State.FAILED, NOT_STORED, 0
        row.report = f"{type(exc).__name__}: {exc}"
    row.save()
