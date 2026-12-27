"""A small made-up plan with the sections of two terms, for the tests of the advising chat.

The state is that of the settings, and has a name in the tests:

A  1448/1 is running, and is the one being planned
B  1448/1 is running, and 1448/2 is being planned
C  1448/2 is running, and is the one being planned; 1448/1 is over

A label that starts with M1 is of 1448/1 and one that starts with M2 of 1448/2. BOTH is
registered in the two terms. The registration of NOW_ONLY in 1448/2 has not been read.
Nobody and nothing in it exists.
"""

from __future__ import annotations

import json
import re
from typing import Any

from core.models import (
    Course,
    Prerequisite,
    ProgrammeRequirement,
    TermSection,
    TermSectionMeeting,
)
from core.services import real_sections
from core.services.academic_settings import save_defaults
from core.services.rbac import ROLE_STUDENT
from core.services.virtual_advisor_capabilities import get_default_registry
from tests.section_moves_support import add_section, add_student, record, register

PROGRAMME = "TWP"
BOTH, NOW_ONLY = 4791001, 4791002
STATES = {"A": (1448, 1, 1448, 1), "B": (1448, 2, 1448, 1), "C": (1448, 2, 1448, 2)}

#: course: (term of the plan, what it needs). TW101 is passed, TW102 and TW103 are being taken.
PLAN = {
    "TW101": (1, ""),
    "TW102": (1, "TW101"),
    "TW103": (2, ""),
    "TW201": (2, "TW102"),
    "TW202": (2, ""),
    "TW203": (2, ""),
    "TW301": (3, "TW201"),
    "TW401": (4, "TW301"),
}
#: In 1448/2, M21 and M22 meet at the same time.
SECTIONS = {
    "TW102 M11": "SUN 08:00-09:15",
    "TW103 M12": "MON 08:00-09:15",
    "TW201 M13": "TUE 08:00-09:15",
    "TW202 M14": "WED 08:00-09:15",
    "TW203 M15": "THU 08:00-09:15",
    "TW201 M21": "SUN 10:00-11:15",
    "TW202 M22": "SUN 10:30-11:45",
    "TW202 M23": "MON 10:00-11:15",
    "TW203 M24": "TUE 10:00-11:15",
    "TW203 M25": "WED 10:00-11:15",
    "TW102 M26": "THU 10:00-11:15",
}


def in_state(name: str) -> None:
    save_defaults(*STATES[name])


def build_world() -> dict[str, TermSection]:
    """``build_world()["TW201 M21"]`` is a section."""
    for code, (level, needs) in PLAN.items():
        Course.objects.create(course_code=code, description=f"COURSE {code}", credit_hours=3)
        ProgrammeRequirement.objects.create(
            program=PROGRAMME,
            course_code=code,
            course_name=f"COURSE {code}",
            type="Mandatory",
            programme_term=level,
            credit_hours=3,
        )
        if needs:
            Prerequisite.objects.create(
                program=PROGRAMME, course_code=code, prerequisite_course_code=needs
            )
    sections = {
        name: add_section(name, times, programmes=(PROGRAMME,), term=name.split(" M")[1][0])
        for name, times in SECTIONS.items()
    }
    for sid in (BOTH, NOW_ONLY):
        add_student(sid, PROGRAMME, total_earned_credits=3, current_registered_credits=6)
        for code in PLAN:
            record(sid, code, "not_taken")
        record(sid, "TW101", "passed")
        for name in ("TW102 M11", "TW103 M12"):
            record(sid, name.split()[0], "studying")
            register(sid, sections[name])
    register(BOTH, sections["TW203 M24"], term="2")
    # The room of `add_section` reads like the code of a course.
    TermSectionMeeting.objects.update(room="12")
    return sections


def ask(tool: str, sid: int = BOTH, *, chat_term: int = 0, **args: Any) -> dict[str, Any]:
    """The answer of a tool to the student, in the term of the chat: the one being planned."""
    planned = real_sections.planned()
    result = get_default_registry().execute(
        tool,
        args,
        scope={"role": ROLE_STUDENT, "student_id": sid},
        ctx={"academic_year": int(planned.year), "term": chat_term or int(planned.term)},
    )
    return {**result, "tool": tool}


def labels(result: object) -> set[str]:
    """Every section that a result names."""
    return set(re.findall(r"\bM[12]\d\b", json.dumps(result, default=str)))
