"""A small made-up term for the tests of the pages about moving a student to another section.

Real rows, no mocks: who may take which section, the registrar's rows and the academic record
are all read from the database. Nobody and nothing in it exists.

CS901 is the course looked at, and M1 the section that is opened:

===  =====================    ===  =====================
M1   SUN/TUE 08:00-09:15      M11  THU     08:00-10:30
M2   MON/WED 10:00-11:15      F1   SUN/TUE 08:00-09:15
M3   SUN/TUE 12:00-13:15      F2   MON/WED 08:00-09:15
===  =====================    ===  =====================

Each student of M1 is there for one answer:

========  ==================  =======================================================
GAIN      CS902 M1            M2 frees Sunday and Tuesday
WITH_ONE  CS902 M2            M2 too, and CS902 has to change with it
SAME      CS903 M1            only M3 keeps the days, and nothing gets better
LOSE      CS904 M1            every way adds a day
CLASH     CS904, CS905 and    something of theirs is in the way of M3, M2 and M11
          CS906
LAB       CS901 M11           in two sections of the course, a lecture and its lab
ONLY      CS902 M1            of a programme that no other section is open to
OUTSIDE   CS902 M1            as GAIN, but of a programme that is not the head's
BY_HAND   CS902 M1, CS907     as GAIN, and CS907 has no times on file
========  ==================  =======================================================

And these have no place in CS901, except SEATED, who sits in M2:

========  ==================  =======================================================
FITS_M1   CS904, CS905 and    nothing but M1 fits
          CS906
FITS_M2   CS904, CS906 and    nothing but M2 fits
          CS908
FITS_ANY  CS902 M1            every section fits
NOTHING   CS904, CS905,       nothing fits
          CS906 and CS908
CHANGES   CS902 M2, CS904,    M2, once CS902 has changed
          CS906 and CS908
NEW                           nothing registered at all
CLOSED                        of a programme that no section is open to
========  ==================  =======================================================
"""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

from django.urls import reverse
from django.utils import timezone

from core.models import (
    Course,
    Prerequisite,
    ProgrammeRequirement,
    Student,
    StudentCourse,
    StudentTermSection,
    TermSection,
    TermSectionMeeting,
    TermSectionProgram,
)
from core.services.academic_settings import save_defaults
from core.services.class_week import DAYS, Meeting
from core.services.rbac import (
    ROLE_ADVISOR,
    ROLE_EXAM_COMMITTEE,
    ROLE_GENERAL_ADVISOR,
    ROLE_SUPER_ADMIN,
)
from core.services.section_register import Register, Section
from tests.section_terms import in_term, term_of
from tests.timetable_request_support import staff_user

YEAR, TERM = "1448", "1"
REGISTERED = "scraper_timetable"
EXPECTED = "registration_plan_1448_t1"
ONLINE = "أونلاين"
#: The head of department has the first two of these. No section is open to the last one.
OWN, OWN_2, OTHER, NOWHERE = "MVP", "MVP2", "MVQ", "MVZ"

#: code: (name, Arabic name, hours)
COURSES = {
    "CS901": ("SHAPES OF DATA", "أشكال البيانات", 3),
    "CS902": ("SIGNALS", "الإشارات", 3),
    "CS903": ("LOGIC", "المنطق", 3),
    "CS904": ("NUMBERS", "الأعداد", 2),
    "CS905": ("LETTERS", "الحروف", 2),
    "CS906": ("MAPS", "الخرائط", 2),
    "CS907": ("PAPERS", "الأوراق", 2),
    "CS908": ("CLOCKS", "الساعات", 2),
    "CS999": ("GRADUATION PROJECT I", "مشروع التخرج 1", 3),
    "XX901": ("WRITING", "الكتابة", 2),
}
#: "code label": its classes, as `classes` reads them.
SECTIONS = {
    "CS901 M1": "SUN/TUE 08:00-09:15",
    "CS901 M2": "MON/WED 10:00-11:15",
    "CS901 M3": "SUN/TUE 12:00-13:15",
    "CS901 M11": "THU 08:00-10:30",
    "CS901 F1": "SUN/TUE 08:00-09:15",
    "CS901 F2": "MON/WED 08:00-09:15",
    "CS902 M1": "MON/WED 08:40-09:55",
    "CS902 M2": "MON/WED 10:00-11:15",
    "CS903 M1": "SUN/TUE 09:30-11:45",
    "CS904 M1": "SUN/TUE 12:00-13:15",
    "CS905 M1": "MON 10:30-12:00",
    "CS906 M1": "THU 09:00-10:15",
    "CS907 M1": "",
    "CS908 M1": "SUN 08:30-09:45",
    "CS999 M1": "SUN 16:00-17:00",
    "CS999 M2": "MON 16:00-17:00",
    "XX901 M1": "SUN 18:00-19:40 online",
    "XX901 M2": "MON 18:00-19:40 online",
}

GAIN, WITH_ONE, SAME, LOSE, CLASH, LAB, ONLY, OUTSIDE, BY_HAND = range(4788001, 4788010)
FITS_M1, FITS_M2, FITS_ANY, NOTHING, CHANGES, NEW, CLOSED, SEATED = range(4788021, 4788029)
M2_TOO, IN_M3, IN_F1, IN_F2, PROJECT, PROJECT_2, WRITER, WRITER_2 = range(4788031, 4788039)
#: The number of nobody.
NOBODY = 4788999

#: number: (what they are registered in, their programme)
STUDENTS: dict[int, tuple[str, str]] = {
    GAIN: ("CS901 M1, CS902 M1", OWN),
    WITH_ONE: ("CS901 M1, CS902 M2", OWN),
    SAME: ("CS901 M1, CS903 M1", OWN),
    LOSE: ("CS901 M1, CS904 M1", OWN),
    CLASH: ("CS901 M1, CS904 M1, CS905 M1, CS906 M1", OWN),
    LAB: ("CS901 M1, CS901 M11", OWN),
    ONLY: ("CS901 M1, CS902 M1", OWN_2),
    OUTSIDE: ("CS901 M1, CS902 M1", OTHER),
    BY_HAND: ("CS901 M1, CS902 M1, CS907 M1", OWN),
    FITS_M1: ("CS904 M1, CS905 M1, CS906 M1", OWN),
    FITS_M2: ("CS904 M1, CS906 M1, CS908 M1", OWN),
    FITS_ANY: ("CS902 M1", OWN),
    NOTHING: ("CS904 M1, CS905 M1, CS906 M1, CS908 M1", OWN),
    CHANGES: ("CS902 M2, CS904 M1, CS906 M1, CS908 M1", OWN),
    NEW: ("", OWN),
    CLOSED: ("", NOWHERE),
    SEATED: ("CS901 M2", OWN),
    M2_TOO: ("CS901 M2", OWN),
    IN_M3: ("CS901 M3", OWN),
    IN_F1: ("CS901 F1", OWN),
    IN_F2: ("CS901 F2", OWN),
    PROJECT: ("CS999 M1", OWN),
    PROJECT_2: ("CS999 M2", OWN),
    WRITER: ("XX901 M1", OWN),
    WRITER_2: ("XX901 M2", OWN),
}
FEMALE = {IN_F1, IN_F2}
#: Who sits in M1, and which of them the head of department may see.
IN_M1 = [sid for sid, (held, _programme) in STUDENTS.items() if "CS901 M1" in held.split(", ")]
OF_THE_HEAD = [sid for sid in IN_M1 if sid != OUTSIDE]


def classes(times: str) -> list[tuple[str, str, str, str]]:
    """(day, start, end, building) of "SUN/TUE 08:00-09:15; THU 10:00-11:00 online"."""
    found = []
    for part in filter(None, (text.strip() for text in times.split(";"))):
        days, hours, *online = part.split()
        start, end = hours.split("-")
        found += [(day, start, end, ONLINE if online else "B1") for day in days.split("/")]
    return found


def add_section(
    name: str,
    times: str,
    *,
    programmes: tuple[str, ...] = (OWN, OTHER),
    course_name: str | None = None,
    **fields: Any,
) -> TermSection:
    """A section as the registrar's import writes it, with a room and a teacher that must never
    reach the page."""
    code, label = name.split()
    letters = code.rstrip("0123456789")
    if course_name is None:
        # The registrar writes the Arabic name on a section.
        course_name = COURSES[code][1] if code in COURSES else code
    section = TermSection.objects.create(
        **{
            **term_of(fields.get("scenario")),
            "course_code": letters,
            "course_number": code[len(letters) :],
            "course_key": code,
            "course_name": course_name,
            "section": label,
            "available_capacity": 77,
            "registered_count": 76,
            **fields,
        },
    )
    if section.scenario_id is None:
        TermSectionProgram.objects.bulk_create(
            TermSectionProgram(term_section=section, program=programme) for programme in programmes
        )
    TermSectionMeeting.objects.bulk_create(
        TermSectionMeeting(
            term_section=section,
            day=day,
            start_time=start,
            end_time=end,
            building=building,
            room="ROOM-77",
            instructor="TEACHER NAME",
        )
        for day, start, end, building in classes(times)
    )
    return section


def in_memory(
    times: str, name: str = "CS901 M1", *, pk: int = 1, side: str = "M", students: int = 1
) -> Section:
    """A section that is in no database."""
    course, label = name.split()
    meetings = sorted(
        Meeting(
            DAYS.index(day),
            *(int(clock[:2]) * 60 + int(clock[3:]) for clock in (start, end)),
            building == ONLINE,
        )
        for day, start, end, building in classes(times)
    )
    return Section(pk, course, "", label, side, (), students, tuple(meetings), row=None)


def register(sid: int, *sections: TermSection, source: str = REGISTERED, term: str = TERM) -> None:
    now = timezone.now().isoformat()
    StudentTermSection.objects.bulk_create(
        StudentTermSection(
            student_id=sid,
            academic_year=YEAR,
            term=term,
            # The registrar's row is in the section of that term; a draft's section has no term.
            term_section=section if section.scenario_id else in_term(section, YEAR, term),
            source=source,
            created_at=now,
            updated_at=now,
        )
        for section in sections
    )


def add_student(sid: int, programme: str = OWN, side: str = "M", **fields: Any) -> Student:
    return Student.objects.create(
        **{
            "student_id": sid,
            "name": f"SAMPLE {sid}",
            "program": programme,
            "section": side,
            "status": "ACTIVE",
            "total_earned_credits": 30,
            "current_registered_credits": 0,
            **fields,
        }
    )


def record(sid: int, code: str, status: str) -> None:
    """What the student's academic record says of a course."""
    course, _ = Course.objects.get_or_create(
        course_code=code, defaults={"description": code, "credit_hours": 3}
    )
    StudentCourse.objects.update_or_create(
        student_id=sid, course=course, defaults={"status": status}
    )


def build_world() -> SimpleNamespace:
    """The term above. `world.sections["CS901 M1"]` is a section."""
    save_defaults(int(YEAR), int(TERM), int(YEAR), int(TERM))
    for code, (name, _arabic, hours) in COURSES.items():
        Course.objects.create(course_code=code, description=name, credit_hours=hours)
        ProgrammeRequirement.objects.create(
            program=OWN,
            course_code=code,
            course_name=name,
            type="Mandatory",
            programme_term=3,
            credit_hours=hours,
        )
    # CS901 is taken after CS801. Only FITS_ANY has not passed it.
    Prerequisite.objects.create(program=OWN, course_code="CS901", prerequisite_course_code="CS801")
    sections = {}
    for name, times in SECTIONS.items():
        everybody = (OWN, OTHER, OWN_2) if name in ("CS901 M1", "CS902 M1") else (OWN, OTHER)
        sections[name] = add_section(name, times, programmes=everybody)
    for sid, (held, programme) in STUDENTS.items():
        add_student(sid, programme, "F" if sid in FEMALE else "M")
        register(sid, *(sections[name] for name in filter(None, held.split(", "))))
        if sid != FITS_ANY:
            record(sid, "CS801", "passed")
    return SimpleNamespace(sections=sections)


def make_staff() -> SimpleNamespace:
    """Everybody who might ask for the pages. `head` has two programmes of the four."""
    return SimpleNamespace(
        admin=staff_user("mv-admin", ROLE_SUPER_ADMIN),
        head=staff_user("mv-head", ROLE_GENERAL_ADVISOR, departments=f"{OWN},{OWN_2}"),
        elsewhere=staff_user("mv-elsewhere", ROLE_GENERAL_ADVISOR, departments="ZZZ"),
        nowhere=staff_user("mv-nowhere", ROLE_GENERAL_ADVISOR),
        advisor=staff_user("mv-advisor", ROLE_ADVISOR, advisor_id="9001"),
        committee=staff_user("mv-committee", ROLE_EXAM_COMMITTEE, departments=OWN),
    )


def the_register() -> Register:
    """The register of the term, read afresh."""
    return Register(YEAR, TERM)


def url(section: TermSection) -> str:
    return reverse("section_move", args=[section.pk])


def more_like(world: SimpleNamespace, sid: int, count: int, *, first: int = 4789001) -> list[int]:
    """``count`` more students with the registration of this one."""
    held, programme = STUDENTS[sid]
    more = list(range(first, first + count))
    for new in more:
        add_student(new, programme)
        register(new, *(world.sections[name] for name in held.split(", ")))
        record(new, "CS801", "passed")
    return more
