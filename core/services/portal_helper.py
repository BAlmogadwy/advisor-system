"""A student's pages, brought by the Chrome helper and laid beside what the site has. A TRIAL.

The pages are the portal's own. The browser of the person who is signed in there brings them
(``chrome_helper/``), so the site needs no sign-in of its own. What is done with them is what every
scrape does: the same function checks and stores them. Here it runs first to SHOW what would change,
and keeps nothing; with ``save`` the same is kept. All students one after the other are in
``portal_list.py``.
"""

from __future__ import annotations

from typing import Any

from bs4 import BeautifulSoup
from django.db import transaction

from core.management.commands.scrape_students import StudentRefusedError, _process_student
from core.models import AcademicAdvisor, Student, StudentCourse
from core.services import real_sections
from core.services.elective_resolver import resolve_elective_placeholders
from core.services.scrape_student_source import ScrapeStudentRow, load_database_students
from core.services.student_parser import parse_study_plan
from core.services.student_timetable_ingest import DAY_COLS, year_and_term

_COMPLETE = "complete_schedule"
#: What a scrape writes of the student themselves, as the page names it.
_ABOUT = (
    ("name", "Name"),
    ("nationality", "Nationality"),
    ("status", "Status"),
    ("gpa", "GPA"),
    ("total_registered_credits", "Hours registered so far"),
    ("total_earned_credits", "Hours earned"),
    ("current_registered_credits", "Hours of this term"),
)


def students() -> list[ScrapeStudentRow]:
    """Who is read from the portal. Raises ``ValueError`` where their records are not in order."""
    try:
        return load_database_students()
    except RuntimeError as exc:  # its way to say so
        raise ValueError(str(exc)) from exc


def _term_shown(timetable: str) -> real_sections.Term:
    """The term the page is of. One without a timetable names none: it is asked of the running one."""
    text = BeautifulSoup(timetable, "html.parser").get_text(" ", strip=True)
    year, term = year_and_term(text)
    running = real_sections.running()
    if not (year and term):  # with only one of them it is no timetable, and the scrape says so
        return running
    try:
        return real_sections.chosen(f"{year}/{term}", running)
    except ValueError as exc:
        raise StudentRefusedError(str(exc)) from exc


def _about(sid: int) -> dict[str, str]:
    student = Student.objects.get(pk=sid)
    values = {label: getattr(student, field) for field, label in _ABOUT}
    said = {label: "" if value is None else str(value) for label, value in values.items()}
    advisor = AcademicAdvisor.objects.filter(advisor_id=student.advisor_id).first()
    said["Advisor"] = advisor.full_name if advisor else student.advisor_id
    return said


def _courses(sid: int) -> dict[str, str]:
    rows = StudentCourse.objects.filter(student_id=sid).select_related("course")
    return {
        f"{row.course.course_code} {row.course.description}".strip(): " · ".join(
            part
            for part in (
                row.get_status_display(),
                row.grade,
                "" if row.mark is None else f"{row.mark:g}",
            )
            if part
        )
        for row in rows.order_by("programme_term", "course__course_code")
    }


def _week(sid: int, of: real_sections.Term) -> list[dict[str, str]]:
    """The sections the registrar has the student in, with their times and rooms."""
    links = (
        real_sections.links_of_term(of.year, of.term)
        .filter(student_id=sid, source="scraper_timetable")
        .select_related("term_section")
        .prefetch_related("term_section__meetings")
        .order_by("term_section__course_key")
    )
    week = []
    for link in links:
        days: dict[str, list[str]] = {}
        meetings = link.term_section.meetings.all()
        for one in sorted(meetings, key=lambda one: (DAY_COLS.index(one.day), one.start_time)):
            place = " ".join(dict.fromkeys(filter(None, (one.building, one.floor_wing, one.room))))
            at = f"{one.start_time}–{one.end_time}" + (f" ({place})" if place else "")
            days.setdefault(at, []).append(one.day.capitalize())
        week.append(
            {
                "course": link.term_section.course_key,
                "name": link.term_section.course_name,
                "section": link.term_section.section,
                "times": "; ".join(f"{' '.join(on)} {at}" for at, on in days.items()),
            }
        )
    return week


def _on_file(sid: int, of: real_sections.Term) -> dict[tuple[str, str], str]:
    """What a scrape of one student changes, in words.

    Two small things are left out: the term of the plan that a course stands in, and a section that
    was closed and is open again. They are saved with the rest.
    """
    week = {
        f"{one['course']} {one['section']}": one["times"] or "no time yet" for one in _week(sid, of)
    }
    parts = {"The student": _about(sid), "Courses": _courses(sid), f"Timetable of {of}": week}
    return {(part, what): said for part, lines in parts.items() for what, said in lines.items()}


def read(student_id: str, plan: str, timetable: str, *, save: bool) -> dict[str, Any]:
    """What the two pages say, and what of it the site does not have yet.

    Raises ``ValueError`` with the reason where the pages must not be used. It is the scrape's
    ``StudentRefusedError`` where the portal would only bring the same again.
    """
    row = next((one for one in students() if one["student_id"] == student_id), None)
    if row is None:
        raise StudentRefusedError(
            "This number is not among the students the site reads from the portal."
        )
    sid = int(student_id)
    of = _term_shown(timetable)
    with transaction.atomic():
        before = _on_file(sid, of)
        found = _process_student(
            student_id, plan, timetable, program=row["program"], section=row["section"], of=of
        )
        complete = found["schedule_state"] == _COMPLETE
        if complete and of == real_sections.running():
            # The last step of every scrape: which row of the plan an elective is taken for.
            resolve_elective_placeholders(
                row["program"], student_ids=[sid], student_snapshots={sid: (of.year, of.term)}
            )
        after = _on_file(sid, of)
        week = _week(sid, of)
        name = Student.objects.values_list("name", flat=True).get(pk=sid)
        if not save:
            transaction.set_rollback(True)
    return {
        "student": {"id": student_id, "name": name, "program": row["program"]},
        "term": str(of),
        "complete": complete,
        "saved": save,
        "courses": len(parse_study_plan(plan)),
        "week": week if complete else [],
        "changes": [
            {"part": key[0], "what": key[1], "before": before.get(key), "after": after.get(key)}
            for key in dict.fromkeys([*before, *after])
            if before.get(key) != after.get(key)
        ],
    }
