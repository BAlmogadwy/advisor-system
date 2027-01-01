"""One made-up study plan and student for the tests of the student planner.

Real rows, no mocks: every rule under test (the plan, the prerequisites, the sections of the
student's cohort, the registrar's rows) is read from the database, and the timetables are made
by the real solver. Nobody and nothing in it exists.

The student joined in 1447, plans term 1 of 1448, has passed SP101 and SP102, and holds:

=======  =====  ==============================================  =========================
SP201    3 h    M1 SUN/TUE 09:00-10:15                          the only section
SP202    3 h    M1 MON/WED 09:00-10:15 (held), M2 13:00-14:15   may change its section
SP203    2 h    M1 THU 19:00-20:40, online                      the only section
=======  =====  ==============================================  =========================

They could add, or not:

=======  =====  ==============================================  =========================
SP211    3 h    M1 SUN/TUE 10:30, M2 MON/WED 10:30              fits; waiting costs terms
SP212    3 h    M1 MON/WED 09:00-10:15                          only if SP202 moves
SP213    2 h    no section                                      nothing to add
SP301    3 h    M1 THU 09:00-10:40                              needs SP201, held now
SP302    3 h    M1 THU 11:00-12:40                              needs SP211
SP401    3 h    M1 THU 13:00-14:40                              needs 24 passed hours
SPE1     3 h    an elective the department has not named        nothing to add
=======  =====  ==============================================  =========================

SP302 follows SP211 a term later and SP401 follows them both, so a student who takes SP211 now
graduates two terms sooner than one who waits a year for it.
"""

from __future__ import annotations

from datetime import date, timedelta
from types import SimpleNamespace
from typing import Any

from django.test import Client
from django.utils import timezone

from core.models import (
    AuditLog,
    Course,
    ElectiveCourse,
    Prerequisite,
    ProgrammeRequirement,
    Student,
    StudentCourse,
    StudentTermSection,
    TermSection,
    TermSectionMeeting,
    TermSectionProgram,
)
from core.services import student_otp
from core.services.academic_settings import save_defaults
from core.services.rbac import ensure_role_groups
from tests.electives_support import map_elective

SID = 4777001
OTHER_SID = 4777002
PROGRAM = "SPT"
YEAR, TERM = "1448", "1"
REGISTERED = "scraper_timetable"
FORECAST = "registration_plan_1448_t1"
ONLINE = "أونلاين"

SUN_TUE_9 = (("SUN", "09:00", "10:15"), ("TUE", "09:00", "10:15"))
MON_WED_9 = (("MON", "09:00", "10:15"), ("WED", "09:00", "10:15"))
SUN_TUE_1030 = (("SUN", "10:30", "11:45"), ("TUE", "10:30", "11:45"))
MON_WED_1030 = (("MON", "10:30", "11:45"), ("WED", "10:30", "11:45"))
MON_WED_13 = (("MON", "13:00", "14:15"), ("WED", "13:00", "14:15"))
THU_EVENING = (("THU", "19:00", "20:40"),)

#: code: (name, Arabic name, hours, plan term, type)
COURSES: dict[str, tuple[str, str, int, int, str]] = {
    "SP101": ("FOUNDATIONS", "الأساسيات", 3, 1, "Mandatory"),
    "SP102": ("METHODS OF WORK", "أساليب العمل", 4, 1, "Mandatory"),
    "SP201": ("ALGORITHMS I", "الخوارزميات 1", 3, 3, "Mandatory"),
    "SP202": ("DATABASE SYSTEMS", "نظم قواعد البيانات", 3, 3, "Mandatory"),
    "SP203": ("COMMUNICATION SKILLS", "مهارات الاتصال", 2, 3, "Mandatory"),
    "SP211": ("ALGORITHMS II", "الخوارزميات 2", 3, 3, "Mandatory"),
    "SP212": ("STATISTICS", "الإحصاء", 3, 3, "Mandatory"),
    "SP213": ("ETHICS", "الأخلاقيات", 2, 3, "Mandatory"),
    "SPE1": ("PROGRAM ELECTIVE I", "مقرر اختياري 1", 3, 3, "Program Elective"),
    "SP301": ("PROJECT", "المشروع", 3, 4, "Mandatory"),
    "SP302": ("SYSTEMS DESIGN", "تصميم النظم", 3, 4, "Mandatory"),
    "SP401": ("FIELD TRAINING", "التدريب الميداني", 3, 5, "Mandatory"),
}
PREREQUISITES = (("SP211", "SP101"), ("SP301", "SP201"), ("SP302", "SP211"), ("SP401", "24(HOURS)"))
#: (code, label): (classes, building)
SECTIONS: dict[tuple[str, str], tuple[tuple[tuple[str, str, str], ...], str]] = {
    ("SP201", "M1"): (SUN_TUE_9, "B1"),
    ("SP202", "M1"): (MON_WED_9, "B1"),
    ("SP202", "M2"): (MON_WED_13, "B1"),
    ("SP203", "M1"): (THU_EVENING, ONLINE),
    ("SP211", "M1"): (SUN_TUE_1030, "B1"),
    ("SP211", "M2"): (MON_WED_1030, "B1"),
    ("SP212", "M1"): (MON_WED_9, "B1"),
    ("SP301", "M1"): ((("THU", "09:00", "10:40"),), "B1"),
    ("SP302", "M1"): ((("THU", "11:00", "12:40"),), "B1"),
    ("SP401", "M1"): ((("THU", "13:00", "14:40"),), "B1"),
}
PASSED = ("SP101", "SP102")
HELD = (("SP201", "M1"), ("SP202", "M1"), ("SP203", "M1"))


def add_course(
    code: str,
    *,
    name: str = "",
    hours: int = 3,
    plan_term: int = 3,
    kind: str = "Mandatory",
    program: str = PROGRAM,
) -> Course:
    """One course of the plan, as the catalogue and the plan both know it."""
    course, _ = Course.objects.get_or_create(
        course_code=code, defaults={"description": name or code, "credit_hours": hours}
    )
    ProgrammeRequirement.objects.create(
        program=program,
        course_code=code,
        course_name=name or code,
        type=kind,
        programme_term=plan_term,
        credit_hours=hours,
    )
    return course


def add_section(
    code: str,
    label: str,
    classes: tuple[tuple[str, str, str], ...],
    *,
    building: str = "B1",
    programs: tuple[str, ...] = (PROGRAM,),
) -> TermSection:
    """One section of a course, with a room and a teacher that must never reach the page."""
    letters = code.rstrip("0123456789")
    section = TermSection.objects.create(
        academic_year=YEAR,
        term=TERM,
        course_code=letters,
        course_number=code[len(letters) :],
        course_key=code,
        # The university writes the Arabic title on its sections, and nowhere else.
        course_name=COURSES[code][1] if code in COURSES else code,
        section=label,
        available_capacity=30,
        registered_count=17,
    )
    for program in programs:
        TermSectionProgram.objects.create(term_section=section, program=program)
    for day, start, end in classes:
        TermSectionMeeting.objects.create(
            term_section=section,
            day=day,
            start_time=start,
            end_time=end,
            building=building,
            room="ROOM-77",
            instructor="TEACHER NAME",
        )
    return section


def name_elective(code: str, *, name: str = "", needs: str = "") -> None:
    """The department names a course for the elective SPE1 of the plan, for this term."""
    map_elective(
        academic_year=YEAR,
        term=int(TERM),
        programme=PROGRAM,
        placeholder_code="SPE1",
        elective=ElectiveCourse.objects.create(
            programme=PROGRAM,
            course_code=code,
            course_name=name or f"{code} TOPICS",
            credit_hours=3,
            prerequisites_csv=needs,
        ),
    )


def seats(section: TermSection, limit: int | None, taken: int | None) -> None:
    """What the college's page said of the seats of a section."""
    TermSection.objects.filter(pk=section.pk).update(
        available_capacity=limit, registered_count=taken
    )


def upload_seats(*, days_ago: int = 0, side: str = "M", term: str = TERM) -> date:
    """The college's page of one side was uploaded on that day. Until then no seat is known."""
    moment = timezone.now() - timedelta(days=days_ago)
    page = f'{{"page": {{"side": "{side}", "year": "{YEAR}", "term": "{term}"}}}}'
    AuditLog.objects.create(
        ts_utc=moment.isoformat(),
        action="sections_import.college_page",
        status="success",
        details_json=page,
    )
    return timezone.localdate(moment)


def hold(section: TermSection, *, sid: int = SID, source: str = REGISTERED) -> None:
    now = timezone.now().isoformat()
    StudentTermSection.objects.create(
        student_id=sid,
        academic_year=YEAR,
        term=TERM,
        term_section=section,
        source=source,
        created_at=now,
        updated_at=now,
    )


def record(code: str, status: str, *, sid: int = SID) -> None:
    """What the student's academic record says of a course."""
    StudentCourse.objects.update_or_create(
        student_id=sid,
        course=Course.objects.get(course_code=code),
        defaults={"status": status, "programme_term": COURSES.get(code, (0, 0, 0, 1))[3]},
    )


def add_student(sid: int, *, gpa: float = 3.42) -> Student:
    """One more student of the plan, who has passed what the plan starts with."""
    student = Student.objects.create(
        student_id=sid,
        name=f"SAMPLE {sid}",
        program=PROGRAM,
        section="M",
        status="ACTIVE",
        gpa=gpa,
        total_earned_credits=7,
        current_registered_credits=0,
    )
    for code in PASSED:
        record(code, "passed", sid=sid)
    return student


def build_world(
    *, source: str | None = REGISTERED, held: tuple[tuple[str, str], ...] = HELD, gpa: float = 3.42
) -> SimpleNamespace:
    """The plan, its sections and the student. ``source=None`` leaves the student with nothing."""
    ensure_role_groups()
    save_defaults(1448, 1, 1448, 1)
    for code, (name, _arabic, hours, plan_term, kind) in COURSES.items():
        add_course(code, name=name, hours=hours, plan_term=plan_term, kind=kind)
    for code, needed in PREREQUISITES:
        Prerequisite.objects.create(
            program=PROGRAM, course_code=code, prerequisite_course_code=needed
        )
    sections = {
        key: add_section(*key, classes, building=building)
        for key, (classes, building) in SECTIONS.items()
    }
    add_student(SID, gpa=gpa)
    add_student(OTHER_SID)
    if source is not None:
        for code, label in held:
            hold(sections[code, label], source=source)
            if source == REGISTERED:
                record(code, "studying")
    return SimpleNamespace(sections=sections, id_of=lambda code, label: sections[code, label].id)


def student_client(sid: int = SID, **extra: Any) -> Client:
    """Signed in as the student, the way the app signs a student in."""
    client = Client(**extra)
    client.force_login(student_otp.provision_student_user(sid))
    return client
