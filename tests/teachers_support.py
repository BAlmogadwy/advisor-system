"""Who may teach a course, as the tests put it on file and as a page saves it."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from core.models import (
    CourseTeacher,
    ElectiveCourse,
    Instructor,
    Programme,
    ProgrammeRequirement,
)
from core.services.course_identity import planner_course_key
from core.services.course_teachers import (
    ListKey,
    TeacherList,
    TeacherLists,
    Teachers,
    list_version,
    save_teacher_lists,
)

SET_URL = "/ops/instructors/course-assignments/set/"


def a_plan_for_every_programme() -> None:
    """Every programme has courses; a page shows only those that have."""
    ProgrammeRequirement.objects.bulk_create(
        ProgrammeRequirement(program=code, course_code="GS101", course_name="ARABIC")
        for code in Programme.objects.values_list("code", flat=True)
    )


def list_of(program: str, code: str, lists: TeacherLists) -> ListKey:
    """The list that says who teaches the course that a programme has by this code."""
    plan = ProgrammeRequirement.objects.filter(program=program, course_code=code)
    catalogue = ElectiveCourse.objects.filter(course_code=code)
    names = [*plan.values_list("course_name", flat=True)] or [
        *catalogue.values_list("course_name", flat=True)
    ]
    course = planner_course_key(code, names[0] if names else "")
    return lists.key_of(course, lists.homes.get(program, ""))


def may_teach(
    program: str, code: str, teacher: Instructor, *, side: str = "M", most: int | None = None
) -> CourseTeacher:
    """Name somebody for a course that the students of a programme take, after those who are
    named already: the first is its main teacher. Put straight on file, as a page saved it."""
    key = list_of(program, code, TeacherLists(side))
    its = CourseTeacher.objects.filter(
        course_key=key.course, side=side, students_of=key.students_of
    )
    return its.filter(instructor=teacher).first() or its.create(
        course_key=key.course,
        side=side,
        students_of=key.students_of,
        instructor=teacher,
        place=its.count(),
        max_sections=most,
    )


def teachers_now(program: str, code: str, side: str = "M") -> Teachers:
    """``(instructor id, most sections)`` of each teacher of the course, the main one first."""
    lists = TeacherLists(side)
    return lists.teachers(list_of(program, code, lists))


def name_teachers(
    program: str,
    code: str,
    side: str,
    instructor_ids: Sequence[int],
    limits: Mapping[int, int | None] | None = None,
) -> None:
    """From now on these may teach the course, the first is the main one. Without ``limits``
    (instructor id -> most sections) whoever stays keeps the number they have."""
    lists = TeacherLists(side)
    key = list_of(program, code, lists)
    now = lists.teachers(key)
    numbers = dict(now) if limits is None else limits
    wanted = tuple((one, numbers.get(one)) for one in instructor_ids)
    edited = TeacherList(key, wanted, seen=list_version(now))
    save_teacher_lists(side, [edited], record=lambda *_: None)


def edited_list(
    program: str, code: str, entries: Any, *, side: str = "M", seen: str | None = None
) -> dict[str, Any]:
    """One list in the form in which a page sends it. ``seen``: the version it was read with,
    that of this moment unless one is given."""
    lists = TeacherLists(side)
    key = list_of(program, code, lists)
    return {
        "course": key.course,
        "students_of": key.students_of,
        "instructors": entries,
        "seen": list_version(lists.teachers(key)) if seen is None else seen,
    }
