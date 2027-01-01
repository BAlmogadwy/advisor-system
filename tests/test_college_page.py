"""The college's page of sections on the upload page: sections, times, seats and teachers.

All names here are invented; the page has the layout of the registrar's own.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from django.contrib.auth.models import User
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client
from django.urls import reverse
from django.utils import timezone

from core.models import (
    AcademicSettings,
    ElectiveCourse,
    Instructor,
    Person,
    ProgrammeRequirement,
    SectionInstructor,
    Student,
    StudentTermSection,
    TermSection,
    TermSectionMeeting,
    TermSectionProgram,
    TimetableScenario,
)
from core.services import college_page, people_names
from core.services.open_sections import seats_uploaded
from core.services.real_sections import Term
from core.services.student_timetable_ingest import _ensure_term_section
from tests.electives_support import map_elective, save_electives
from tests.section_terms import term_of
from tests.test_section_instructor_import import _row

pytestmark = pytest.mark.django_db

SALEM, AHMAD, HUDA = "سالم ناصر علي الغانم", "أحمد فهد سعد الراشد", "هدى محمد عمر الزيد"
OLD_COURSE, NEW_COURSE = "برمجة (1)", "أساسيات البرمجة"


def head(side: str = "M", year: str = "1448 هـ", term: str = "الأول", department: str = "") -> str:
    who = {"M": "طلاب", "F": "طالبات"}.get(side, "")
    pairs = (
        (f"انتظام - {who}", ":نوع الدراسة"),
        ("علوم وهندسة الحاسب الآلي", ":الكلية"),
        (term, ":الفصل الدراسي"),
        (year, ":السنة الدراسية"),
    ) + (((department, ":القسم"),) if department else ())
    return "<tr>" + "".join(f"<td>{v}</td><td>{n}</td>" for v, n in pairs) + "</tr>"


def page(*rows: str, header: str | None = None) -> bytes:
    header = head() if header is None else header
    return f"<html><body><table>{header}{''.join(rows)}</table></body></html>".encode()


def section(label: str = "M1", teacher: str = SALEM, **cells) -> str:
    times = {"sun": "10:30-11:45", "mon": "", "wed": "10:30-11:45"}
    return _row(section=label, instructor=teacher, **{**times, **cells})


def read(raw: bytes, answers: dict[str, str] | None = None) -> dict:
    shown = college_page.preview(raw)
    return college_page.store(
        raw, expected_fingerprint=shown["preview_fingerprint"], by="tester", answers=answers
    )


def times(label: str = "M1", course: str = "CS111") -> set[tuple[str, str, str, str]]:
    rows = TermSectionMeeting.objects.filter(
        term_section__course_key=course, term_section__section=label
    )
    return set(rows.values_list("day", "start_time", "end_time", "room"))


@pytest.fixture(autouse=True)
def _here(settings, tmp_path, monkeypatch):
    AcademicSettings.objects.update_or_create(
        pk=1, defaults={"current_year": 1448, "current_term": 1}
    )
    settings.BASE_DIR = tmp_path
    from core.services import db_admin_ops

    monkeypatch.setattr(db_admin_ops, "create_backup_snapshot", lambda: {"ok": True})


# ── The page itself ──────────────────────────────────────────────


def test_a_page_makes_sections_with_times_seats_and_teachers():
    result = read(page(section(), section("M2", AHMAD, registered="3", capacity="20", serial="2")))
    one = TermSection.objects.get(section="M2")
    assert (one.scenario, one.course_code, one.course_number, one.course_key) == (
        None,
        "CS",
        "111",
        "CS111",
    )
    assert (one.available_capacity, one.registered_count) == (20, 3)
    assert times() == {("SUN", "10:30", "11:45", ""), ("WED", "10:30", "11:45", "")}
    held = SectionInstructor.objects.get(course_key="CS111", section="M1")
    assert (held.instructor.full_name, held.role, held.scenario) == (SALEM, "primary", None)
    assert held.instructor.full_name_ar == SALEM  # the page is Arabic
    assert not TermSectionMeeting.objects.exclude(instructor="").exists()
    assert (result["impact"]["sections_new"], result["people"]["new_people"]) == (2, 2)
    assert not User.objects.exists()


@pytest.mark.parametrize(
    ("header", "code"),
    [
        (head(year="1447 هـ"), "OTHER_TERM"),
        (head(term="الصيفي"), "OTHER_TERM"),
        (head(year="1449 هـ"), "OTHER_TERM"),
        (head(side=""), "NO_HEADER"),
        (head(year=""), "NO_HEADER"),
        ("", "NO_HEADER"),
    ],
)
def test_a_page_of_another_term_or_without_a_header_is_refused(header, code):
    with pytest.raises(college_page.PageRefused) as refused:
        college_page.preview(page(section(), header=header))
    assert refused.value.code == code


def test_a_page_without_sections_is_refused():
    with pytest.raises(college_page.PageRefused, match="no section"):
        college_page.preview(b"<html><body>hello</body></html>")


def test_empty_rows_and_rows_of_the_other_side_are_counted_and_left_out():
    empty = section("M2", "", sun="", wed="", registered="0", serial="2")
    result = read(page(section(), empty, section("F3", AHMAD, serial="3")))
    assert (result["page"]["empty_rows"], result["page"]["other_side_rows"]) == (1, 1)
    assert list(TermSection.objects.values_list("section", flat=True)) == ["M1"]
    assert Person.objects.count() == 1


def test_a_cell_with_two_times_is_two_meetings():
    read(page(section(sun="08:00-08:50 13:00-13:50", wed="")))
    assert times() == {("SUN", "08:00", "08:50", ""), ("SUN", "13:00", "13:50", "")}


# ── Reading it again ─────────────────────────────────────────────


def test_the_same_page_twice_changes_nothing():
    raw = page(section(), section("M2", AHMAD, serial="2"))
    read(raw)
    models = (TermSection, TermSectionMeeting, SectionInstructor, Instructor, Person)
    before = [list(model.objects.order_by("pk").values()) for model in models]
    result = read(raw)
    assert [list(model.objects.order_by("pk").values()) for model in models] == before
    assert (result["people"]["new_people"], result["impact"]["sections_new"]) == (0, 0)


def test_a_kept_time_keeps_its_room_and_a_changed_one_is_replaced():
    read(page(section()))
    row = TermSection.objects.get()
    keep = TermSectionMeeting.objects.get(day="SUN")
    TermSectionMeeting.objects.update(room="A101")
    student = Student.objects.create(student_id=1, program="CS", section="M")
    StudentTermSection.objects.create(
        student_id=student.pk, term_section=row, academic_year="1448", term="1"
    )
    result = read(page(section(wed="", tue="08:00-09:15")))
    assert times() == {("SUN", "10:30", "11:45", "A101"), ("TUE", "08:00", "09:15", "")}
    assert TermSectionMeeting.objects.get(day="SUN").pk == keep.pk
    assert (result["page"]["times_changed"], StudentTermSection.objects.count()) == (1, 1)


def test_a_second_class_on_one_day_that_the_page_leaves_out_stays():
    sunday, wednesday = ("SUN", "10:30", "11:45", ""), ("WED", "10:30", "11:45", "")
    monday = {("MON", "08:00", "09:15", ""), ("MON", "10:30", "11:45", "")}
    read(page(section(mon="08:00-09:15 10:30-11:45")))
    one_left_out = page(section(mon="10:30-11:45"))
    assert college_page.preview(one_left_out)["page"]["times_changed"] == 0
    read(one_left_out)
    assert times() == {sunday, wednesday, *monday}
    # Neither does it go when another day has really changed.
    read(page(section(mon="10:30-11:45", sun="12:00-13:15")))
    assert times() == {("SUN", "12:00", "13:15", ""), wednesday, *monday}
    # A day with a new time is as the page prints it, and a day it leaves empty has no class.
    read(page(section(mon="10:30-11:45 13:00-14:15", wed="")))
    assert times() == {sunday, ("MON", "10:30", "11:45", ""), ("MON", "13:00", "14:15", "")}
    read(page(section(mon="10:30-11:45 13:00-14:50", wed="")))
    assert times() == {sunday, ("MON", "10:30", "11:45", ""), ("MON", "13:00", "14:50", "")}


def test_an_empty_cell_changes_nothing_and_a_missing_section_stays():
    read(page(section(), section("M2", AHMAD, serial="2")))
    result = read(page(section(teacher="", sun="", wed="", registered="7")))
    assert times() == {("SUN", "10:30", "11:45", ""), ("WED", "10:30", "11:45", "")}
    held = SectionInstructor.objects.get(section="M1")
    assert held.instructor.full_name == SALEM
    assert TermSection.objects.get(section="M1").registered_count == 7
    assert (TermSection.objects.count(), result["page"]["not_on_page"]) == (2, 1)


def taken() -> dict[str, int | None]:
    return dict(TermSection.objects.values_list("section", "registered_count"))


def test_a_number_the_page_does_not_say_is_not_known_any_more():
    """Students are told the free seats with the day of the last page of the whole college."""
    men = [section(label, "", registered="5", serial=label[1]) for label in ("M1", "M2", "M3")]
    read(page(*men))
    read(page(section("F1", registered="5"), header=head("F")))
    assert taken() == {"M1": 5, "M2": 5, "M3": 5, "F1": 5}
    unread = section("M2", "", registered="?", serial="2")
    # One department's page leaves the day as it was, and the numbers of that day too.
    done = read(page(section(registered="6"), unread, header=head(department="علوم الحاسب")))
    assert taken() == {"M1": 6, "M2": 5, "M3": 5, "F1": 5}
    assert done["page"]["seats_unknown"] == 0
    whole = page(section(registered="7"), unread)
    # Whoever uploads it reads first how many numbers go.
    assert college_page.preview(whole)["page"]["seats_unknown"] == 2
    read(whole)
    assert taken() == {"M1": 7, "M2": None, "M3": None, "F1": 5}


def test_a_number_that_changed_after_the_preview_asks_for_a_new_one():
    read(page(section(), section("M2", AHMAD, serial="2")))
    raw = page(section())
    shown = college_page.preview(raw)["preview_fingerprint"]
    TermSection.objects.filter(section="M2").update(registered_count=9)
    with pytest.raises(college_page.PageChanged):
        college_page.store(raw, expected_fingerprint=shown, by="tester")
    assert taken()["M2"] == 9


def bare(label: str, serial: str = "9", **cells) -> str:
    """A row as the page prints a closed section: no time, no teacher, nobody registered."""
    return section(label, "", serial=serial, **{"sun": "", "wed": "", "registered": "0", **cells})


def closed_here() -> set[str]:
    return set(TermSection.objects.filter(closed=True).values_list("section", flat=True))


def test_a_section_the_page_closed_is_named_and_marked_and_keeps_what_it_has():
    read(page(section(), section("M2", AHMAD, serial="2"), section("M4", HUDA, serial="4")))
    two = TermSection.objects.get(section="M2")
    TermSection.objects.create(
        academic_year="1448",
        term="1",
        course_code="CS",
        course_number="111",
        course_key="CS111",
        section="M5",
    )
    for number, source, year, term in (
        (4400001, "scraper_timetable", "1448", "1"),
        (4400002, "registration_plan_1448_t1", "1448", "1"),  # a plan is no registration
        (4400003, "scraper_timetable", "1448", "2"),  # another term
        (4400004, "scraper_timetable", "1447", "1"),  # another year
    ):
        StudentTermSection.objects.create(
            student_id=number, academic_year=year, term=term, term_section=two, source=source
        )
    result = read(
        page(
            section(registered="0"),  # has its times: open, and nobody there yet
            bare("M2", "2"),
            bare("M3", "3"),  # not known here
            bare("M4", "4", registered="?"),  # does not say that nobody is there
            bare("M5", "5"),  # known here, but without a time
        )
    )
    assert result["page"]["closed"] == [
        {"course_key": "CS111", "course_name": NEW_COURSE, "section": "M2", "students": 1}
    ]
    assert result["page"]["not_on_page"] == 0  # a closed section is on the page
    assert closed_here() == {"M2"}
    assert times("M2") == {("SUN", "10:30", "11:45", ""), ("WED", "10:30", "11:45", "")}
    assert SectionInstructor.objects.get(section="M2").instructor.full_name == AHMAD
    assert StudentTermSection.objects.filter(term_section=two).count() == 4


def test_a_section_without_a_time_that_has_students_is_not_closed():
    read(page(section()))
    result = read(page(section(teacher="", sun="", wed="", registered="7")))
    assert result["page"]["closed"] == []


def test_a_closed_section_that_still_has_its_teacher_is_named_too():
    read(page(section()))
    result = read(page(section(sun="", wed="", registered="0")))
    assert [one["section"] for one in result["page"]["closed"]] == ["M1"]
    assert closed_here() == {"M1"}


@pytest.mark.parametrize(
    "again",
    [
        section(registered="0"),
        section(teacher="", sun="", wed="", registered="3"),
    ],
    ids=["a time", "a student"],
)
def test_a_closed_section_opens_again_with_a_time_or_a_student(again):
    read(page(section()))
    closing = page(bare("M1", "1"))
    read(closing)
    row = TermSection.objects.values().get()
    still = read(closing)  # printed the same once more: nothing is new, and it is still named
    assert [one["section"] for one in still["page"]["closed"]] == ["M1"]
    assert (still["page"]["opened"], TermSection.objects.values().get()) == ([], row)
    result = read(page(again))
    assert result["page"]["opened"] == [
        {"course_key": "CS111", "course_name": NEW_COURSE, "section": "M1"}
    ]
    assert (result["page"]["closed"], closed_here()) == ([], set())
    assert times() == {("SUN", "10:30", "11:45", ""), ("WED", "10:30", "11:45", "")}
    assert read(page(again))["page"]["opened"] == []


def test_a_page_without_the_section_leaves_the_mark_as_it_is():
    read(page(section(), section("M2", AHMAD, serial="2")))
    read(page(section(), bare("M2", "2")))
    read(page(section()))
    assert closed_here() == {"M2"}


def test_a_section_printed_twice_in_two_ways_is_not_closed():
    read(page(section()))
    twice = read(page(bare("M1", "1"), section(registered="4", serial="2")))
    assert twice["page"]["contradictions"] == 1
    assert (twice["page"]["closed"], closed_here()) == ([], set())
    # A section closed here opens again by either printing.
    TermSection.objects.update(closed=True)
    twice = read(page(bare("M1", "1"), section(registered="4", serial="2")))
    assert [one["section"] for one in twice["page"]["opened"]] == ["M1"]
    assert closed_here() == set()
    # Two ways that both say closed: only the teacher differs.
    twice = read(page(bare("M1", "1"), section(sun="", wed="", registered="0", serial="2")))
    assert (twice["page"]["contradictions"], closed_here()) == (1, {"M1"})


def test_the_other_sides_rows_open_nothing():
    read(page(section("F3", HUDA), header=head("F")))
    TermSection.objects.update(closed=True)
    twice = page(section(), section("F3", HUDA, serial="2"), section("F3", AHMAD, serial="3"))
    assert (read(twice)["page"]["opened"], closed_here()) == ([], {"F3"})


def test_a_mark_changed_after_the_preview_asks_for_a_new_one():
    read(page(section()))
    for raw, mark in ((page(bare("M1", "1")), True), (page(section()), True)):
        shown = college_page.preview(raw)["preview_fingerprint"]
        TermSection.objects.update(closed=mark)
        with pytest.raises(college_page.PageChanged):
            college_page.store(raw, expected_fingerprint=shown, by="tester")
        TermSection.objects.update(closed=False)


def test_the_heading_row_of_the_table_is_no_unreadable_row():
    names = "المسجل المتاح الخميس الاربعاء الثلاثاء الاثنين الاحد الأستاذ الشعبة الاسم الرمز م"
    cells = names.split()
    assert len(cells) == 12
    heading = "<tr>" + "".join(f"<th>{one}</th>" for one in cells) + "</tr>"
    assert college_page.preview(page(heading, section()))["page"]["unreadable_rows"] == 0
    damaged = heading.replace("th>", "td>")  # as wide, but a row of the table
    assert college_page.preview(page(damaged, section()))["page"]["unreadable_rows"] == 1


def test_a_page_of_one_department_says_which():
    one = college_page.preview(page(section(), header=head(department="علوم الحاسب")))
    assert one["page"]["department"] == "علوم الحاسب"
    assert college_page.preview(page(section()))["page"]["department"] == ""


#: As the portal prints it on the pages of 1448/2: stretched to the width of its cell.
SECOND_TERM = "الث" + chr(0x640) * 6 + "اني"


@pytest.mark.parametrize("second", ["الثاني", SECOND_TERM])
def test_the_page_of_the_next_term_is_read_beside_this_ones(second):
    """While the exams of this term are held. The same label in both is two sections."""
    read(page(section()))
    held = TermSection.objects.get()
    sit = {"student_id": 1, "academic_year": "1448", "term": "1", "source": "scraper_timetable"}
    StudentTermSection.objects.create(term_section=held, **sit)
    next_page = page(
        section(teacher=AHMAD, sun="", mon="13:00-14:15", capacity="40"),
        section("M2", HUDA, serial="2"),
        header=head(term=second),
    )
    shown = college_page.preview(next_page)
    assert (shown["page"]["year"], shown["page"]["term"]) == (1448, 2)
    assert (shown["impact"]["sections_new"], shown["impact"]["sections_existing"]) == (2, 0)
    # M1 of this term has another teacher and other times: nothing of it is replaced.
    assert (shown["page"]["teachers_replaced"], shown["page"]["times_changed"]) == (0, 0)
    read(next_page)

    held.refresh_from_db()
    assert (held.academic_year, held.term, held.available_capacity) == ("1448", "1", 24)
    assert set(held.meetings.values_list("day", "start_time")) == {
        ("SUN", "10:30"),
        ("WED", "10:30"),
    }
    assert held.student_sections.count() == 1
    later = TermSection.objects.get(term="2", section="M1")
    assert (later.academic_year, later.available_capacity) == ("1448", 40)
    assert set(later.meetings.values_list("day", "start_time")) == {
        ("MON", "13:00"),
        ("WED", "10:30"),
    }
    taught = SectionInstructor.objects.filter(section="M1").order_by("term")
    assert [(one.term, one.instructor.full_name) for one in taught] == [("1", SALEM), ("2", AHMAD)]
    # This term's page again: the next term's section is not missing from it.
    again = college_page.preview(page(section()))
    assert (again["page"]["not_on_page"], again["impact"]["sections_existing"]) == (0, 1)
    assert again["page"]["teachers_replaced"] == 0


def test_another_teacher_on_the_page_replaces_the_first():
    read(page(section()))
    shown = college_page.preview(page(section(teacher=AHMAD)))
    assert shown["page"]["teachers_replaced"] == 1
    read(page(section(teacher=AHMAD)))
    assert SectionInstructor.objects.get().instructor.full_name == AHMAD


def test_the_preview_says_which_sections_change_and_what_they_were():
    """Section by section, and no more of them than the numbers of the same preview count."""
    read(page(section(), section("M2", serial="2"), section("M4", AHMAD, serial="4")))
    shown = college_page.preview(
        page(
            section(wed="", tue="08:00-09:15"),
            section("M2", AHMAD, serial="2"),
            section("M3", HUDA, serial="3"),
            section("M4", AHMAD, serial="4", registered="9"),
        )
    )
    assert shown["changes"] == {
        "CS111 M1": {"times_were": (("SUN", "10:30", "11:45"), ("WED", "10:30", "11:45"))},
        "CS111 M2": {"teacher_was": SALEM},
        "CS111 M3": {"new": True},
    }
    page_says, impact = shown["page"], shown["impact"]
    counted = (page_says["times_changed"], page_says["teachers_replaced"], impact["sections_new"])
    assert counted == (1, 1, 1)


def test_the_students_timetable_brings_the_room_to_the_same_section():
    read(page(section()))
    meetings = [
        {"day": day, "start_time": "10:30", "end_time": "11:45", "room": "B7"}
        for day in ("SUN", "WED")
    ]
    of = Term("1448", "1")
    found = _ensure_term_section("CS111", "CS", "111", NEW_COURSE, "M1", meetings, of=of)
    assert found == TermSection.objects.get().pk
    assert times() == {("SUN", "10:30", "11:45", "B7"), ("WED", "10:30", "11:45", "B7")}


# ── Programmes ───────────────────────────────────────────────────


def plan(program: str, code: str, name: str) -> None:
    ProgrammeRequirement.objects.create(
        program=program, course_code=code, course_name=name, programme_term=1, credit_hours=3
    )


def programmes(label: str) -> set[str]:
    rows = TermSectionProgram.objects.filter(term_section__section=label)
    return set(rows.values_list("program", flat=True))


def test_programmes_come_from_the_plans_that_mean_this_course():
    plan("AI", "CS111", "PROGRAMMING I")
    plan("AI2", "CS111", "FUNDAMENTALS OF PROGRAMMING")
    plan("IS", "CS112", "PROGRAMMING II")
    old = section("M1", course_name=OLD_COURSE)
    new = section("M2", AHMAD, course_name=NEW_COURSE, serial="2")
    lost = section("M3", HUDA, dept="GS", number="104", serial="3")
    result = read(page(old, new, lost))
    assert (programmes("M1"), programmes("M2"), programmes("M3")) == ({"AI"}, {"AI2"}, set())
    assert result["impact"]["predicted_fully_unassigned_sections"] == 1


@pytest.mark.parametrize(("side", "course"), [("M", "461"), ("F", "463")])
def test_an_elective_gets_its_programme_by_the_list_of_the_pages_side(side, course):
    """AI461 is the men's course for AI1, and AI463 the women's. Both sides teach both."""
    for its, number in (("M", "461"), ("F", "463")):
        map_elective(
            sides=its,
            academic_year="1448",
            term=1,
            programme="AI",
            placeholder_code="AI1",
            elective=ElectiveCourse.objects.create(
                course_code=f"AI{number}", course_name="X", programme="AI"
            ),
        )
    rows = [
        section(f"{side}1", teacher, dept="AI", number=number, serial=serial)
        for number, teacher, serial in (("461", SALEM, "1"), ("463", AHMAD, "2"))
    ]
    read(page(*rows, header=head(side=side)))
    links = TermSectionProgram.objects.values_list("term_section__course_key", "program")
    assert list(links) == [(f"AI{course}", "AI")]


def test_an_elective_of_this_term_gets_its_programme_and_old_links_stay():
    course = ElectiveCourse.objects.create(course_code="AI461", course_name="X", programme="AI")
    map_elective(
        academic_year="1448", term=1, programme="AI", placeholder_code="AI1", elective=course
    )
    raw = page(section(dept="AI", number="461"))
    read(raw)
    assert programmes("M1") == {"AI"}
    TermSectionProgram.objects.update(program="CS")
    read(raw)
    assert programmes("M1") == {"CS"}


@pytest.mark.parametrize("mapped_first", [True, False], ids=["page last", "page first"])
def test_an_elective_gets_its_sections_whichever_comes_first_the_page_or_the_department(
    mapped_first,
):
    """AI2 goes by the electives mapped for AI. The other term's sections are not touched."""
    ElectiveCourse.objects.create(
        course_code="AI461", course_name="X", programme="AI", credit_hours=3
    )
    for program, code in (("AI", "AI1"), ("AI2", "AI1"), ("CS", "CS1")):
        ProgrammeRequirement.objects.create(
            program=program, course_code=code, type="Program Elective", credit_hours=3
        )
    TermSection.objects.create(academic_year="1448", term="1", course_key="AI461", section="M1")
    steps = [
        lambda: save_electives(
            "AI", [{"placeholder_code": "AI1", "course_code": "AI461"}], year="1448", term=2
        ),
        lambda: read(page(section(dept="AI", number="461"), header=head(term="الثاني"))),
    ]
    for step in steps if mapped_first else reversed(steps):
        step()
    links = TermSectionProgram.objects.values_list(
        "term_section__term", "program", "assignment_source"
    )
    assert set(links) == {("2", "AI", "import"), ("2", "AI2", "import")}


def test_mapping_an_elective_gives_it_the_sections_of_that_course_alone():
    """Not those of the other course with its code, of a draft, or of another programme's elective.
    What a section has stays, and a programme its students showed is now the department's word."""
    for program, code in (("AI", "CS111"), ("DS", "DS487")):
        elective = ElectiveCourse.objects.create(
            course_code=code,
            course_name="FUNDAMENTALS OF PROGRAMMING" if code == "CS111" else "X",
            programme=program,
            credit_hours=3,
        )
        ProgrammeRequirement.objects.create(
            program=program, course_code=f"{program}1", type="Program Elective", credit_hours=3
        )
        map_elective(
            academic_year="1448",
            term=1,
            programme=program,
            placeholder_code=f"{program}1",
            elective=elective,
        )
    draft = TimetableScenario.objects.create(name="Draft", academic_year="1448", term=1)
    made = {
        label: TermSection.objects.create(
            course_key=code,
            section=label,
            course_name=name,
            scenario=draft if label == "D1" else None,
            **term_of(draft if label == "D1" else None),
        )
        for label, code, name in (
            ("M1", "CS111", NEW_COURSE),
            ("M2", "CS111", OLD_COURSE),
            ("D1", "CS111", NEW_COURSE),
            ("M4", "DS487", "X"),
        )
    }
    for program in ("AI", "CS"):
        TermSectionProgram.objects.create(term_section=made["M1"], program=program)
    save_electives("AI", [{"placeholder_code": "AI1", "course_code": "CS111"}], year="1448", term=1)
    links = TermSectionProgram.objects.values_list(
        "term_section__section", "program", "assignment_source"
    )
    assert set(links) == {("M1", "AI", "import"), ("M1", "CS", "observed")}


@pytest.mark.parametrize(
    ("term", "word", "offered", "adds"),
    [("1", "الأول", {"AI": "observed"}, 0), ("2", "الثاني", {"AI": "import", "AI2": "import"}, 1)],
)
def test_what_the_first_students_show_is_not_all_a_section_of_the_next_term_is_for(
    term, word, offered, adds
):
    """In the running term everybody has registered: who sits in a section shows whom it is for."""
    for program in ("AI", "AI2"):
        plan(program, "CS111", "FUNDAMENTALS OF PROGRAMMING")
    row = TermSection.objects.create(
        academic_year="1448", term=term, course_key="CS111", section="M1", course_name=NEW_COURSE
    )
    TermSectionProgram.objects.create(term_section=row, program="AI")
    raw = page(section(course_name=NEW_COURSE), header=head(term=word))
    shown = college_page.preview(raw)
    assert shown["impact"]["membership_adds"] == adds
    assert shown["impact"]["programme_assignments_effective"] == len(offered)
    assert shown["preview_rows"][0]["effective_programs"] == sorted(offered)
    read(raw)
    assert dict(row.program_links.values_list("program", "assignment_source")) == offered
    # What a page or a person has given stays: the plans add nothing to it the next time.
    row.program_links.filter(program="AI2").delete()
    row.program_links.update(assignment_source="import")
    read(raw)
    assert programmes("M1") == {"AI"}


# ── Names ────────────────────────────────────────────────────────


def test_a_question_leaves_the_teacher_out_until_it_is_answered():
    advisor = people_names.settle([people_names.Incoming(SALEM)], "advisor", source="portal")
    ((key, who),) = advisor.people.items()
    people_names.write_advisor("5", SALEM, "a@x.test", "CS", who)
    Student.objects.create(student_id=1, program="CS", section="F", advisor_id="5")
    raw = page(section(), section("M2", AHMAD, serial="2"))
    (question,) = college_page.preview(raw)["names"]["questions"]
    assert (question["key"], question["why"]) == (key, "side")
    result = read(raw)
    assert result["people"]["waiting"] == [SALEM]
    assert list(SectionInstructor.objects.values_list("section", flat=True)) == ["M2"]
    assert TermSection.objects.count() == 2
    read(raw, {key: str(who.pk)})
    assert SectionInstructor.objects.get(section="M1").instructor.person == who


def test_nothing_is_written_when_something_changed_after_the_preview(monkeypatch):
    from core.services import db_admin_ops

    raw = page(section())
    shown = college_page.preview(raw)
    read(page(section("M9", AHMAD), section()))
    monkeypatch.setattr(db_admin_ops, "create_backup_snapshot", lambda: pytest.fail("no need"))
    with pytest.raises(college_page.PageChanged):
        college_page.store(raw, expected_fingerprint=shown["preview_fingerprint"], by="tester")

    def somebody_saves_meanwhile() -> dict:
        TermSection.objects.all().delete()
        return {"ok": True}

    shown = college_page.preview(raw)
    monkeypatch.setattr(db_admin_ops, "create_backup_snapshot", somebody_saves_meanwhile)
    with pytest.raises(college_page.PageChanged):
        college_page.store(raw, expected_fingerprint=shown["preview_fingerprint"], by="tester")
    assert not TermSection.objects.exists()


# ── The upload page ──────────────────────────────────────────────


@pytest.fixture
def boss() -> Client:
    client = Client()
    client.force_login(User.objects.create_superuser("the.boss", password="x"))
    return client


def upload(client: Client, raw: bytes, name: str = "page.html"):
    file = SimpleUploadedFile(name, raw, content_type="text/html")
    return client.post(reverse("sections_import_preview"), {"oracle_file": file})


def confirm(client: Client, **body):
    return client.post(
        reverse("sections_import_insert"), json.dumps(body), content_type="application/json"
    )


def test_the_upload_page_reads_the_college_page_without_programmes(boss, tmp_path: Path):
    shown = upload(boss, page(section())).json()
    assert (shown["kind"], shown["can_import"], shown["confirmation_phrase"]) == (
        "college_page",
        True,
        "IMPORT 1",
    )
    assert not TermSection.objects.exists() and not Person.objects.exists()
    wrong = confirm(boss, token=shown["token"], confirmation="IMPORT 2")
    assert (wrong.status_code, TermSection.objects.count()) == (400, 0)
    done = confirm(boss, token=shown["token"], confirmation="IMPORT 1", answers={})
    assert (done.status_code, done.json()["people"]["teachers"]) == (200, 1)
    assert TermSection.objects.count() == 1
    assert not list((tmp_path / "tmp" / "sections_import").iterdir())
    again = confirm(boss, token=shown["token"], confirmation="IMPORT 1")
    assert again.status_code == 400
    # The page that adds up what students ask for says from which day its seats are.
    assert seats_uploaded(Term("1448", "1")) == {"M": timezone.localdate()}
    assert seats_uploaded(Term("1448", "2")) == {}


def test_the_upload_page_reads_a_whole_saved_page_and_says_why_it_refuses(boss):
    whole = (
        b"From: <Saved by a browser>\r\nMIME-Version: 1.0\r\n"
        b"Content-Type: text/html; charset=utf-8\r\n"
        b"Content-Transfer-Encoding: 8bit\r\n\r\n" + page(section())
    )
    assert upload(boss, whole, "page.mhtml").json()["impact"]["sections_new"] == 1
    refused = upload(boss, page(section(), header=head(year="1447 هـ")))
    assert (refused.status_code, refused.json()["code"]) == (400, "OTHER_TERM")
    assert "1447/1" in refused.json()["error"]


def test_a_changed_database_asks_for_a_new_preview(boss):
    shown = upload(boss, page(section())).json()
    read(page(section()))
    late = confirm(boss, token=shown["token"], confirmation="IMPORT 1")
    assert (late.status_code, late.json()["code"]) == (409, "preview_stale")
