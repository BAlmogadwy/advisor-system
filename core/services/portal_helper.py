"""A student's pages, brought by the Chrome helper and laid beside what the site has.

The pages are the portal's own. The browser of the person who is signed in there brings them
(``core/chrome_helper/``), so the site needs no sign-in of its own. What is done with them is what
every scrape does: the same function checks and stores them. Here it runs first to SHOW what would
change, and keeps none of it; with ``save`` the same is kept. Many students one after the other are in
``portal_list.py``.

What is said in two languages stands here as (English, Arabic), and ``arabic`` picks one.
"""

from __future__ import annotations

from typing import Any

from bs4 import BeautifulSoup
from django.db import transaction

from core.management.commands.scrape_students import StudentRefusedError, _process_student
from core.models import AcademicAdvisor, PortalResult, Student, StudentCourse
from core.services import real_sections
from core.services.caretaker_marks import fresh_backup
from core.services.course_classifier import PASSING_LETTER_GRADES, parse_course_result
from core.services.db_admin_ops import backups_are_nightly
from core.services.elective_resolver import resolve_elective_placeholders
from core.services.elective_rows_taken import elective_rows_taken_now
from core.services.scrape_student_source import ScrapeStudentRow, load_database_students
from core.services.student_helpers import get_student_passed_and_studying, normalize_code
from core.services.student_parser import parse_study_plan
from core.services.student_timetable_ingest import DAY_COLS, year_and_term
from core.services.timetable_feedback_copy import DAY

_COMPLETE = "complete_schedule"
_SCRAPED = "scraper_timetable"
#: What a scrape writes of the student themselves, as the page names it.
_ABOUT = {
    "name": ("Name", "الاسم"),
    "nationality": ("Nationality", "الجنسية"),
    "status": ("Status", "الحالة"),
    "gpa": ("GPA", "المعدل التراكمي"),
    "total_registered_credits": ("Hours registered so far", "مجموع الساعات المسجلة"),
    "total_earned_credits": ("Hours earned", "الساعات المكتسبة"),
    "current_registered_credits": ("Hours of this term", "ساعات هذا الفصل"),
}
_ADVISOR = ("Advisor", "المرشد الأكاديمي")
_PARTS = (("The student", "الطالب"), ("Courses", "المقررات"), ("Timetable of {}", "جدول الفصل {}"))
_STATES = {
    StudentCourse.Status.PASSED: ("Passed", "مجتاز"),
    StudentCourse.Status.STUDYING: ("Studying", "قيد الدراسة"),
    StudentCourse.Status.FAILED: ("Failed", "لم يُجتز"),
    StudentCourse.Status.NOT_TAKEN: ("Not taken", "لم يُدرس"),
}
_COMMA = (", ", "، ")
_SEMICOLON = ("; ", "؛ ")
_NO_TIME = ("no time yet", "بلا موعد حتى الآن")

#: The refusals that are this page's own. Its script has the words for them.
NOT_OURS = "not_ours"
HAS_RESULT = "has_result"
RESULTS_OUT = "results_out"
#: So many different students with a result of the running term: the results are out. One or two may
#: be odd cases. They wait themselves, and the others are read.
SEVERAL = 3


class ResultsAreOut(ValueError):
    """The results of the running term are on the portal, and the next term is not planned yet. Then
    nobody is stored (docs/CHANGE-OF-TERM.md, "Before step 1")."""

    def __init__(self) -> None:
        super().__init__(RESULTS_OUT)


def next_term_is_planned() -> bool:
    return real_sections.planned() != real_sections.running()


def results_are_out() -> bool:
    """Whether :class:`ResultsAreOut` holds, by all that was seen on the portal so far."""
    if next_term_is_planned():
        return False
    seen = PortalResult.objects.filter(term=str(real_sections.running()))
    return seen.count() >= SEVERAL


def may_store() -> None:
    """Asked before anything is stored. Raises ``BackupMissing`` where the site is online and has no
    fresh backup, and :class:`ResultsAreOut`."""
    if backups_are_nightly():
        fresh_backup()
    if results_are_out():
        raise ResultsAreOut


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


def _courses_of_this_term(sid: int) -> set[str]:
    """The courses of the running term that the registrar has the student in, as on file."""
    links = real_sections.links_of_term(*real_sections.running())
    mine = links.filter(student_id=sid, source=_SCRAPED)
    keys = mine.values_list("term_section__course_key", flat=True)
    return {normalize_code(key.partition("::")[0]) for key in keys}


def _electives_of_this_term(sid: int, program: str) -> set[str]:
    """The elective rows of the plan that some of those are taken for (GS303 for GSE1): the portal
    posts the results there.

    To be asked before the new pages are stored. With a week of this term on file the record is of
    this term too, and a row it calls open was not passed in an older one.
    """
    record = {sid: get_student_passed_and_studying(sid)}
    return {*elective_rows_taken_now(program, record).get(sid, {})}


def _has_a_result(plan: str, rows: set[str]) -> bool:
    """Whether one of these rows is passed by a letter. A course being taken has none on the portal,
    also where it was passed before and is taken again. A failing letter says nothing: at an
    elective's row it may be of the course that was taken for it in an older term."""
    return any(
        parse_course_result(row)["grade"] in PASSING_LETTER_GRADES
        for row in parse_study_plan(plan)
        if normalize_code(f"{row['dept']} {row['no']}") in rows
    )


def _as_written(text: str, arabic: bool) -> str:
    """Numbers and Latin letters inside an Arabic line, which would turn some of them round."""
    return f"\u2066{text}\u2069" if arabic else text


def _about(sid: int, arabic: bool) -> dict[str, str]:
    """Nothing of somebody whom the site does not have yet."""
    student = Student.objects.filter(pk=sid).first()
    if student is None:
        return {}
    values = {name[arabic]: getattr(student, field) for field, name in _ABOUT.items()}
    said = {name: "" if value is None else str(value) for name, value in values.items()}
    advisor = AcademicAdvisor.objects.filter(advisor_id=student.advisor_id).first()
    said[_ADVISOR[arabic]] = advisor.full_name if advisor else student.advisor_id
    return said


def _courses(sid: int, arabic: bool) -> dict[str, str]:
    rows = StudentCourse.objects.filter(student_id=sid).select_related("course")
    said = {}
    for row in rows.order_by("programme_term", "course__course_code"):
        mark = "" if row.mark is None else f"{row.mark:g}"
        result = " · ".join(filter(None, (row.grade, mark)))
        state = _STATES[StudentCourse.Status(row.status)][arabic]
        said[f"{row.course.course_code} {row.course.description}".strip()] = (
            f"{state} · {_as_written(result, arabic)}" if result else state
        )
    return said


def _week(sid: int, of: real_sections.Term, arabic: bool) -> list[dict[str, str]]:
    """The sections the registrar has the student in, with their times and rooms."""
    links = (
        real_sections.links_of_term(of.year, of.term)
        .filter(student_id=sid, source=_SCRAPED)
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
            days.setdefault(at, []).append(DAY[one.day][arabic])
        week.append(
            {
                "course": link.term_section.course_key,
                "name": link.term_section.course_name,
                "section": link.term_section.section,
                "times": _SEMICOLON[arabic].join(
                    f"{_COMMA[arabic].join(on)} {_as_written(at, arabic)}"
                    for at, on in days.items()
                )
                or _NO_TIME[arabic],
            }
        )
    return week


def _on_file(sid: int, of: real_sections.Term, arabic: bool) -> dict[tuple[str, str], str]:
    """What a scrape of one student changes, in words.

    Two small things are left out: the term of the plan that a course stands in, and a section that
    was closed and is open again. They are saved with the rest.
    """
    week = {f"{one['course']} {one['section']}": one["times"] for one in _week(sid, of, arabic)}
    term = _as_written(str(of), arabic)
    return {
        (part[arabic].format(term), what): said
        for part, lines in zip(
            _PARTS, (_about(sid, arabic), _courses(sid, arabic), week), strict=True
        )
        for what, said in lines.items()
    }


def read(
    student_id: str,
    plan: str,
    timetable: str,
    *,
    save: bool,
    arabic: bool = False,
    of_file: ScrapeStudentRow | None = None,
) -> dict[str, Any]:
    """What the two pages say, and what of it the site does not have yet.

    Read are the students that every scrape reads, or one ``of_file``: with the program and the
    section that the file says, and also when the site does not have this student yet.

    Raises ``ValueError`` with the reason where the pages must not be used. It is the scrape's
    ``StudentRefusedError`` where the portal would only bring the same again. With ``save`` it raises
    as :func:`may_store` does. Where this student shows a result before the next term is planned,
    nothing is ``saved``, and the site remembers that it has seen one. ``waits`` says why nothing may
    be saved now.
    """
    if save:
        may_store()
    row = of_file or next((one for one in students() if one["student_id"] == student_id), None)
    if row is None:
        raise StudentRefusedError(NOT_OURS)
    sid = int(student_id)
    of = _term_shown(timetable)
    early = not next_term_is_planned()
    with transaction.atomic():
        before = _on_file(sid, of, arabic)
        rows: set[str] = set()
        if early:
            rows = _courses_of_this_term(sid) | _electives_of_this_term(sid, row["program"])
        found = _process_student(
            student_id, plan, timetable, program=row["program"], section=row["section"], of=of
        )
        # Asked when the pages are known to be this student's. Of the week of before too: when the
        # results are out the portal may show none any more.
        has_result = early and _has_a_result(plan, rows | _courses_of_this_term(sid))
        saved = save and not has_result
        complete = found["schedule_state"] == _COMPLETE
        if complete and of == real_sections.running():
            # The last step of every scrape: which row of the plan an elective is taken for.
            resolve_elective_placeholders(
                row["program"], student_ids=[sid], student_snapshots={sid: (of.year, of.term)}
            )
        after = _on_file(sid, of, arabic)
        week = _week(sid, of, arabic)
        name = Student.objects.values_list("name", flat=True).get(pk=sid)
        if not saved:
            transaction.set_rollback(True)
    if has_result:
        PortalResult.objects.get_or_create(term=str(real_sections.running()), student_id=sid)
    return {
        "student": {"id": student_id, "name": name, "program": row["program"]},
        "term": str(of),
        "complete": complete,
        "saved": saved,
        "waits": RESULTS_OUT if results_are_out() else HAS_RESULT if has_result else "",
        "courses": len(parse_study_plan(plan)),
        "week": week if complete else [],
        "changes": [
            {"part": key[0], "what": key[1], "before": before.get(key), "after": after.get(key)}
            for key in dict.fromkeys([*before, *after])
            if before.get(key) != after.get(key)
        ],
    }
