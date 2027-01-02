"""Who may teach a course, as the tests put it on file and as a page saves it."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from core.services.course_instructor_assignment import (
    TeacherList,
    Teachers,
    list_version,
    lists_on_file,
    save_teacher_lists,
    teachers_in,
)

SET_URL = "/ops/instructors/course-assignments/set/"


def teachers_now(program: str, code: str, side: str = "M") -> Teachers:
    """``(instructor id, most sections)`` of each teacher of the course, the primary first."""
    return teachers_in(lists_on_file(side, [program]).get((program, code), ()))


def name_teachers(
    program: str,
    code: str,
    side: str,
    instructor_ids: Sequence[int],
    limits: Mapping[int, int | None] | None = None,
) -> None:
    """From now on these may teach the course, the first is its primary. Without ``limits``
    (instructor id -> most sections) whoever stays keeps the number they have."""
    now = teachers_now(program, code, side)
    numbers = dict(now) if limits is None else limits
    wanted = tuple((one, numbers.get(one)) for one in instructor_ids)
    edited = TeacherList(program, code, wanted, seen=list_version(now))
    save_teacher_lists(side, [edited], record=lambda *_: None)


def edited_list(
    program: str, code: str, entries: Any, *, side: str = "M", seen: str | None = None
) -> dict[str, Any]:
    """One list in the form in which a page sends it. ``seen``: the version it was read with,
    that of this moment unless one is given."""
    return {
        "program": program,
        "course_code": code,
        "instructors": entries,
        "seen": list_version(teachers_now(program, code, side)) if seen is None else seen,
    }
