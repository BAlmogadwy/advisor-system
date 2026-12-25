"""People, timetables and exam runs for the role tests, written out by hand.

``person`` gives roles the way the people screen does, through the one writer.
"""

from __future__ import annotations

import json
from datetime import date
from typing import Any

from django.contrib.auth.models import User

from core.models import (
    DeliveryBoard,
    ExamTimetableRun,
    SectionPlacement,
    Student,
    TermSection,
    TimetableScenario,
)
from core.services.access import writer
from core.services.access.structure import ensure_structure
from core.services.access.writer import AreaSpec, RoleSpec

ACTOR = writer.Actor(None, "tests", "SYSTEM", "tests", "TEST")


def college(side: str = "B") -> AreaSpec:
    return AreaSpec("college", "", side)


def department(code: str, side: str = "B") -> AreaSpec:
    return AreaSpec("department", code, side)


def programme(code: str, side: str = "B") -> AreaSpec:
    return AreaSpec("programme", code, side)


def role(name: str, *areas: AreaSpec, ends_on: date | None = None) -> RoleSpec:
    return RoleSpec(name, areas, ends_on)


def keep_superuser() -> User:
    """The account that always stays: every change must leave one."""
    ensure_structure()
    user, _ = User.objects.get_or_create(
        username="the-superuser", defaults={"is_superuser": True, "is_staff": True}
    )
    return user


def person(username: str, *roles: RoleSpec, advisor_id: str | None = None) -> User:
    keep_superuser()
    user = User.objects.create_user(username=username, password=None)
    writer.set_roles(ACTOR, user.pk, roles, advisor_id=advisor_id)
    return User.objects.get(pk=user.pk)


def student(
    student_id: int, program: str = "CS", section: str = "M", advisor_id: str = "", name: str = ""
) -> Student:
    return Student.objects.create(
        student_id=student_id,
        program=program,
        section=section,
        advisor_id=advisor_id,
        name=name or f"Student {student_id}",
    )


def timetable(
    name: str,
    programs: list[str],
    gender: str = "M",
    *,
    boards: list[str] | None = None,
) -> TimetableScenario:
    """A timetable with one board per entry of ``boards`` and one class on the first."""
    scenario = TimetableScenario.objects.create(
        academic_year="1448",
        term="1",
        name=name,
        programs=programs,
        gender=gender,
        slot_config=[{"label": "8", "start": "08:00", "end": "08:50"}],
    )
    for number, program in enumerate(boards or [",".join(programs)], start=1):
        DeliveryBoard.objects.create(
            scenario=scenario, label=f"Term {number}", nominal_term=number, program=program
        )
    return scenario


def lesson(scenario: TimetableScenario, course: str = "CS111", section: str = "M1") -> Any:
    owned = TermSection.objects.create(
        scenario=scenario,
        source_tag="budget",
        course_code=course[:2],
        course_number=course[2:],
        course_key=course,
        section=section,
        available_capacity=25,
    )
    board = scenario.boards.order_by("pk").first()
    return SectionPlacement.objects.create(
        board=board, term_section=owned, day="SUN", start_time="08:00", end_time="08:50"
    )


def exam_run(label: str, programs: list[str], sections: list[str], **extra: Any) -> Any:
    result = {"enrollment_scope": {"programs": programs, "sections": sections}, **extra}
    return ExamTimetableRun.objects.create(label=label, result_json=json.dumps(result))
