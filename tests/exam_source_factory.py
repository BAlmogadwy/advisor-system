"""Explicit scraped-registration setup for exam workflow test populations."""

from itertools import groupby

from core.models import Course, Student, StudentTermSection, TermSection
from core.services.real_sections import Term
from tests.section_terms import in_term

#: The term of these registrations unless a test names another. It is also the one
#: that is running in a fresh test database.
EXAM_TERM = Term("1448", "1")


def scraped_exam_registration(
    student, course, *, section_label=None, year=EXAM_TERM.year, term=EXAM_TERM.term
):
    """Create one deliberate scraped link, never infer links from studying rows."""
    if not isinstance(student, Student):
        student = Student.objects.get(student_id=student)
    if isinstance(course, Course):
        code, name = course.course_code, course.description
    else:
        code, name = str(course), ""
    label = section_label if section_label is not None else f"{student.section}1"
    section, _ = TermSection.objects.get_or_create(
        academic_year=year,
        term=term,
        course_key=code,
        section=label,
        scenario=None,
        defaults={
            "course_code": code,
            "course_number": "",
            "course_name": name,
            "source_tag": "scraper_timetable",
        },
    )
    link, _ = StudentTermSection.objects.get_or_create(
        student_id=student.student_id,
        academic_year=year,
        term=term,
        term_section=section,
        source="scraper_timetable",
    )
    return link


def registrations_arrive_for(of):
    """Another term beside this one, as when students register for it during these exams.

    Each class is taught in it again, and every other student of the class is in it there
    too: every course has students in both terms, and hardly a list is the same. NX900 is
    a course of that term alone.
    """
    links = StudentTermSection.objects.filter(
        academic_year=EXAM_TERM.year, term=EXAM_TERM.term, source="scraper_timetable"
    ).select_related("term_section")
    ordered = list(links.order_by("term_section_id", "student_id"))
    for _section, members in groupby(ordered, key=lambda link: link.term_section_id):
        members = list(members)
        there = in_term(members[0].term_section, *of)
        for link in members[::2]:
            StudentTermSection.objects.create(
                student_id=link.student_id,
                academic_year=of.year,
                term=of.term,
                term_section=there,
                source=link.source,
            )
    for student_id in sorted({link.student_id for link in ordered})[:6]:
        scraped_exam_registration(student_id, "NX900", year=of.year, term=of.term)
