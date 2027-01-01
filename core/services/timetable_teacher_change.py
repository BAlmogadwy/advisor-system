"""Another teacher for one section of a timetable that keeps its teachers.

Such a timetable (``timetable_kept_teachers``) does not follow the Instructors screen. So a
teacher who leaves is replaced here, and a section without one gets one: section by section,
also after the timetable is published. Days, times, rooms and students stay as they are.

The choice is a pin of the timetable's own (``SectionInstructor``), and the section's classes
carry the name, as the rest of the system reads it. A teacher who is busy at that time, or
whose hours do not allow it, is pointed out and never refused: a person decides.

A timetable that follows the Instructors screen is refused here. There the engine picks, and
who may teach the course is said on that screen.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any

from core.models import (
    Instructor,
    SectionInstructor,
    TermSection,
    TermSectionMeeting,
    TimetableScenario,
)
from core.services.board_ownership import external_shared_section_ids
from core.services.instructor_availability import (
    EMPTY_AVAILABILITY,
    load_instructor_availability,
)
from core.services.section_teacher_assignment import (
    CHARGED,
    ROLE_PRIMARY,
    SOURCE_DEPARTMENT,
    SOURCE_KEPT,
    Slot,
    assignment_programmes,
    invalidate_scope,
    load_assignment,
)
from core.services.timetable_flags import is_one_teacher_active
from core.services.timetable_instructor_availability import rules_enabled
from core.services.timetable_pr4_instructor import section_instructor_resolver

#: Day (0 is Sunday), start and end in minutes.
Meeting = tuple[int, int, int]


class TeacherChangeRefused(ValueError):
    def __init__(self, message: str, *, code: str, status: int = 409) -> None:
        super().__init__(message)
        self.code = code
        self.status = status


@dataclass(frozen=True)
class TeacherChange:
    """Who taught the section and who does now (an id, or None). ``was_kept``: nobody had
    chosen the one before, the timetable kept the engine's pick."""

    before: int | None
    after: int | None
    was_kept: bool

    @property
    def changed(self) -> bool:
        return self.before != self.after


def _row_key(section: TermSection) -> tuple[str, str]:
    return (
        str(section.course_key or section.course_code or "").strip().upper(),
        str(section.section or "").strip().upper(),
    )


def _timetable_of(section: TermSection) -> TimetableScenario:
    """The timetable whose teacher of ``section`` may change; refused when there is none."""
    scenario = section.scenario
    if scenario is None:
        raise TeacherChangeRefused(
            "This section is the registrar's, so its teacher cannot be changed here.",
            code="SECTION_NOT_SCENARIO_OWNED",
        )
    if section.pk in external_shared_section_ids(scenario.pk):
        raise TeacherChangeRefused(
            "This section is also in another timetable, so its teacher cannot be changed here.",
            code="PLACEMENT_EXTERNALLY_OWNED",
        )
    if not is_one_teacher_active() or scenario.teachers_kept_at is None:
        raise TeacherChangeRefused(
            "This timetable's teachers come from the Instructors page.",
            code="TEACHERS_FROM_LIST",
        )
    return scenario


def _rows(section: TermSection) -> Any:
    course_key, label = _row_key(section)
    return SectionInstructor.objects.filter(
        scenario_id=section.scenario_id, course_key=course_key, section=label
    )


def teacher_choices(section: TermSection) -> dict[str, Any]:
    """Everyone who may be chosen for ``section``, and who teaches it now.

    Each teacher with what a person wants to know before choosing: whether they are named
    for the course on the Instructors screen, the sections of this timetable they have at
    that time (``busy``), and whether their hours forbid it (``away``). Those named for the
    course come first. Somebody who has the section already in another role is left out.
    """
    scenario = _timetable_of(section)
    assignment = load_assignment(scenario.pk, incomplete="collect")
    own = next((one for one in assignment.slots if one.term_section_id == section.pk), None)
    meetings = own.meetings if own is not None else ()

    busy: dict[int, list[str]] = defaultdict(list)
    for slot in assignment.slots:
        teacher = assignment.teacher.get(slot.key)
        if (
            slot is not own
            and teacher is not None
            and assignment.status[slot.key] in CHARGED
            and _at_one_time(slot.meetings, meetings)
        ):
            busy[teacher].append(_name(slot))

    programmes, _source = assignment_programmes(scenario)
    resolve = section_instructor_resolver(programmes, scenario.gender or "")
    named = resolve(own.course_key, own.display_code) if own is not None else set()

    roles = dict(_rows(section).values_list("instructor_id", "role"))
    now = next((one for one, role in roles.items() if role == ROLE_PRIMARY), None)
    people = [
        one
        for one in Instructor.objects.order_by("full_name", "pk")
        if one.pk == now or (one.is_active and one.pk not in roles)
    ]
    ids = [one.pk for one in people] if rules_enabled() else []
    hours = load_instructor_availability(ids) if ids else EMPTY_AVAILABILITY
    teachers = [
        {
            "id": one.pk,
            "name": one.full_name,
            "name_ar": one.full_name_ar,
            "named": one.pk in named,
            "busy": busy.get(one.pk, []),
            "away": any(hours.blocks(one.pk, *meeting) for meeting in meetings),
        }
        for one in people
    ]
    return {
        "term_section_id": section.pk,
        "teacher_id": now,
        "teachers": sorted(teachers, key=lambda one: not one["named"]),
    }


def _name(slot: Slot) -> str:
    return f"{slot.display_code} {slot.label}"


def _at_one_time(one: Iterable[Meeting], other: Iterable[Meeting]) -> bool:
    return any(
        day == at and start < until and since < end
        for day, start, end in one
        for at, since, until in other
    )


def change_teacher(
    section: TermSection, teacher_id: int | None, *, seen: int | None, kept: bool = False
) -> TeacherChange:
    """``teacher_id`` teaches ``section`` from now on; None: still to be decided.

    ``seen`` is the teacher the person saw when they chose; another one by now refuses it,
    so nobody overwrites what they have not read. ``kept`` takes a change back: the one
    before was the engine's pick, and it may be somebody who is not active any more.

    The caller holds the timetable's row locked, inside a transaction.
    """
    scenario = _timetable_of(section)
    rows = _rows(section)
    primary = rows.filter(role=ROLE_PRIMARY)
    row = primary.values_list("instructor_id", "source").first()
    now, source = row or (None, "")
    if now != seen:
        raise TeacherChangeRefused(
            "Somebody else has changed this section's teacher.", code="TEACHER_CHANGED"
        )
    change = TeacherChange(now, teacher_id, was_kept=source == SOURCE_KEPT)
    if not change.changed:
        return change
    name = ""
    if teacher_id is not None:
        person = Instructor.objects.filter(pk=teacher_id).first()
        if person is None or not (person.is_active or kept):
            raise TeacherChangeRefused(
                "This teacher is not on the list any more.", code="TEACHER_NOT_FOUND", status=404
            )
        if rows.exclude(role=ROLE_PRIMARY).filter(instructor=person).exists():
            raise TeacherChangeRefused(
                "This teacher has the section already, in another role.", code="TEACHER_HAS_ROLE"
            )
        name = person.full_name
    primary.delete()
    if teacher_id is not None:
        course_key, label = _row_key(section)
        SectionInstructor.objects.create(
            scenario=scenario,
            course_key=course_key,
            section=label,
            instructor_id=teacher_id,
            role=ROLE_PRIMARY,
            source=SOURCE_KEPT if kept else SOURCE_DEPARTMENT,
        )
    TermSectionMeeting.objects.filter(term_section=section).update(instructor=name)
    invalidate_scope(scenario.pk)
    return change
