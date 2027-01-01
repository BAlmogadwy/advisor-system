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
from dataclasses import asdict, dataclass
from typing import Any

from django.core import signing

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
    Slot,
    assignment_programmes,
    invalidate_scope,
    load_assignment,
)
from core.services.timetable_flags import is_one_teacher_active
from core.services.timetable_instructor_availability import (
    online_exempt_sections,
    rules_enabled,
)
from core.services.timetable_pr4_instructor import section_instructor_resolver

#: Day (0 is Sunday), start and end in minutes.
Meeting = tuple[int, int, int]


class TeacherChangeRefused(ValueError):
    def __init__(self, message: str, *, code: str, status: int = 409) -> None:
        super().__init__(message)
        self.code = code
        self.status = status


@dataclass(frozen=True)
class Held:
    """Who has a section: a teacher of the list (an id) with the source of that choice, or
    nobody. Then its classes may say names all the same, typed ones or those of the registrar's
    who are not on our list: ``classes`` has each class as (day, start, name), and is empty when
    none says any."""

    teacher: int | None = None
    source: str = ""
    classes: tuple[tuple[str, str, str], ...] = ()

    @property
    def names(self) -> list[str]:
        """Who teaches it by its classes."""
        said = (name.strip() for _day, _start, name in self.classes)
        return list(dict.fromkeys(filter(None, said)))

    @property
    def name(self) -> str:
        return " / ".join(self.names)


@dataclass(frozen=True)
class TeacherChange:
    """Who had the section and who has it now. ``back`` takes it back (:func:`take_back`)."""

    before: Held
    after: Held
    back: str

    @property
    def changed(self) -> bool:
        one, other = self.before, self.after
        return (one.teacher, one.classes) != (other.teacher, other.classes)


#: ``back`` is signed, so what it gives back was there: nobody writes a name of their own.
_BACK = "core.timetable_teacher_change"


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


def _held(section: TermSection) -> Held:
    row = _rows(section).filter(role=ROLE_PRIMARY).values_list("instructor_id", "source").first()
    if row is not None:
        return Held(*row)
    now = Held(
        classes=tuple(
            section.meetings.order_by("pk").values_list("day", "start_time", "instructor")
        )
    )
    return now if now.names else Held()


def teacher_choices(section: TermSection) -> dict[str, Any]:
    """Everyone who may be chosen for ``section``, and who teaches it now.

    Each teacher with what a person wants to know before choosing: whether they are named
    for the course on the Instructors screen, the sections of this timetable they have at
    that time (``busy``), and whether their hours forbid it (``away``; an online section is
    bound by nobody's). Those named for the course come first. Somebody who has the section
    already in another role is left out. ``name``: who teaches it by its classes, when that
    is nobody of the list.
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

    held = _held(section)
    now = held.teacher
    roles = dict(_rows(section).values_list("instructor_id", "role"))
    people = [
        one
        for one in Instructor.objects.order_by("full_name", "pk")
        if one.pk == now or (one.is_active and one.pk not in roles)
    ]
    bound = rules_enabled() and (
        (section.course_key or section.course_code, section.section)
        not in online_exempt_sections(scenario.pk)
    )
    ids = [one.pk for one in people] if bound else []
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
        "name": held.name,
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
    section: TermSection, teacher_id: int | None, *, seen: int | None
) -> TeacherChange:
    """``teacher_id`` teaches ``section`` from now on; None: still to be decided.

    ``seen`` is the teacher the person saw when they chose; another one by now refuses it,
    so nobody overwrites what they have not read.

    The caller holds the timetable's row locked, inside a transaction.
    """
    source = "" if teacher_id is None else SOURCE_DEPARTMENT
    return _put(section, Held(teacher_id, source), seen=seen)


def take_back(section: TermSection, back: str, *, seen: int | None) -> TeacherChange:
    """``section`` has again exactly what it had before a change (``TeacherChange.back``): the
    teacher with the source of that choice, also one who is not active any more, or the names of
    its classes that are nobody's on the list. ``seen`` and the lock as for
    :func:`change_teacher`."""
    try:
        was = signing.loads(back, salt=_BACK)
    except signing.BadSignature:
        was = {}
    if was.pop("section", None) != section.pk:
        raise TeacherChangeRefused(
            "This change cannot be undone any more.", code="INVALID_INPUT", status=400
        )
    classes = tuple((day, start, name) for day, start, name in was["classes"])
    then = Held(was["teacher"], was["source"], classes)
    return _put(section, then, seen=seen, left=True)


def _put(
    section: TermSection, then: Held, *, seen: int | None, left: bool = False
) -> TeacherChange:
    """``left``: also a teacher who is not active any more."""
    scenario = _timetable_of(section)
    rows = _rows(section)
    now = _held(section)
    if now.teacher != seen:
        raise TeacherChangeRefused(
            "Somebody else has changed this section's teacher.", code="TEACHER_CHANGED"
        )
    back = signing.dumps({"section": section.pk, **asdict(now)}, salt=_BACK)
    change = TeacherChange(now, then, back)
    if not change.changed:
        return change
    # A class that was moved since a change has the first of the names it takes back.
    name = next(iter(then.names), "")
    if then.teacher is not None:
        person = Instructor.objects.filter(pk=then.teacher).first()
        if person is None or not (person.is_active or left):
            raise TeacherChangeRefused(
                "This teacher is not on the list any more.", code="TEACHER_NOT_FOUND", status=404
            )
        if rows.exclude(role=ROLE_PRIMARY).filter(instructor=person).exists():
            raise TeacherChangeRefused(
                "This teacher has the section already, in another role.", code="TEACHER_HAS_ROLE"
            )
        name = person.full_name
    rows.filter(role=ROLE_PRIMARY).delete()
    if then.teacher is not None:
        course_key, label = _row_key(section)
        SectionInstructor.objects.create(
            scenario=scenario,
            course_key=course_key,
            section=label,
            instructor_id=then.teacher,
            role=ROLE_PRIMARY,
            source=then.source,
        )
    said = {(day, start): one for day, start, one in then.classes}
    classes = list(TermSectionMeeting.objects.filter(term_section=section))
    for one in classes:
        one.instructor = said.get((one.day, one.start_time), name)
    TermSectionMeeting.objects.bulk_update(classes, ["instructor"])
    invalidate_scope(scenario.pk)
    return change
