"""The name of its teacher on the classes of a section (``TermSectionMeeting.instructor``).

The clash checks and the exports read that text. Where each section has a teacher of its own
(``section_teacher_assignment``) it is theirs, else that of the main teacher of the course, the
first who was named for it (``course_teachers``).
"""

from __future__ import annotations

from collections.abc import Callable, Iterable

from core.models import Instructor
from core.services.course_teachers import TeacherLists
from core.services.timetable_online import normalise_course_code


def _main_teacher(gender: str, programmes: Iterable[str]) -> Callable[[object, object], str | None]:
    """``(course key, course code)`` -> the name of the course's main teacher in a timetable of
    these programmes; None where nobody is named, or the main one is not active any more."""
    lists = TeacherLists(gender)
    teachers = lists.in_timetable(programmes)

    def name(course_key: object, course_code: object) -> str | None:
        main = next((lists.people[pk] for pk, _most in teachers(course_key, course_code)), None)
        return main.full_name if main and main.is_active else None

    return name


def _one_teacher_name(assignment, ts, names: dict | None = None) -> tuple[bool, str]:
    """``(write, name)`` for ``ts`` under one teacher per section.

    Engine and pinned sections show their own teacher; a section still to be
    decided shows no name; frozen, unknown-frozen and no-links sections are not
    written (their names belong to their owner, or to the registrar's text).
    """
    from core.services.section_teacher_assignment import (
        STATUS_ENGINE,
        STATUS_PINNED,
        STATUS_TBD,
    )

    key = f"{ts.course_key or ts.course_code}_{ts.section}"
    status = assignment.status.get(key)
    if status in (STATUS_ENGINE, STATUS_PINNED):
        teacher = assignment.teacher.get(key)
        if names is not None:
            return True, names.get(teacher, "")
        instructor = Instructor.objects.filter(pk=teacher).first() if teacher else None
        return True, instructor.full_name if instructor else ""
    if status == STATUS_TBD:
        return True, ""
    return False, ""


def apply_primary_instructor(ts, scenario, board, display_code: str, *, assignment=None) -> bool:
    """Write the name of a section's teacher into its meeting rows.

    The single source of the meeting-level instructor write-through (the legacy
    display/clash cache): the main teacher of the course, on the side of the
    scenario. Returns ``True`` when a name is applied; ``False`` (no-op) when the
    scenario has no gender or the course has no main teacher who is active. For a
    course of another college the board's programmes come before the scenario's.

    The greedy placer applies this as each section is placed. Every solver /
    local-search / load-balancer persist MUST re-apply it after recreating
    meeting rows: those recreate the meetings with a blank ``instructor``, so
    without this re-fan the name is lost — which silently suppresses the
    Instructors export sheet (it no-ops when no meeting carries a name) after
    a full rebuild, CP-SAT polish, or rebalance.

    With one teacher per section the name is the section's OWN teacher, from
    ``assignment`` or else the map in force (pinned for a run, memoised for a
    request) — so 309 appears on the sections 309 teaches — and a section still
    to be decided is blanked. See :func:`_one_teacher_name`.
    """
    from core.models import TermSectionMeeting
    from core.services.timetable_flags import is_one_teacher_active

    if is_one_teacher_active():
        from core.services.section_teacher_assignment import load_assignment

        write, name = _one_teacher_name(assignment or load_assignment(scenario.id), ts)
        if write:
            TermSectionMeeting.objects.filter(term_section=ts).update(instructor=name)
        return bool(write and name)

    gender = getattr(scenario, "gender", "")
    if not gender:
        return False

    programs: list[str] = []
    for prog in str(getattr(board, "program", "") or "").split(","):
        prog = prog.strip()
        if prog and prog not in programs:
            programs.append(prog)
    for prog in getattr(scenario, "programs", []) or []:
        if prog not in programs:
            programs.append(prog)

    name = _main_teacher(gender, programs)(getattr(ts, "course_key", ""), display_code)
    if name is None:
        return False
    TermSectionMeeting.objects.filter(term_section=ts).update(instructor=name)
    return True


def reconcile_scenario_instructors(scenario, *, excluded_section_ids=(), assignment=None) -> int:
    """Write the names of the teachers, as they are named now, into an existing
    scenario's ``TermSectionMeeting.instructor`` rows (the display/clash cache).

    Lets an edit of who teaches a course reach an already-generated scenario
    without a full rebuild. Returns the number of sections updated. Same teacher
    as :func:`apply_primary_instructor`; with one teacher per section each section
    gets its own teacher's name (or none, while it is to be decided), from
    ``assignment`` or the map in force.
    """
    from core.models import TermSection, TermSectionMeeting
    from core.services.timetable_flags import is_one_teacher_active

    if is_one_teacher_active():
        from core.services.section_teacher_assignment import load_assignment

        current = assignment or load_assignment(scenario.id)
        names = dict(
            Instructor.objects.filter(
                pk__in={t for t in current.teacher.values() if t is not None}
            ).values_list("pk", "full_name")
        )
        updated = 0
        for ts in TermSection.objects.filter(scenario=scenario).exclude(
            id__in=excluded_section_ids
        ):
            write, name = _one_teacher_name(current, ts, names)
            if write and TermSectionMeeting.objects.filter(term_section=ts).update(instructor=name):
                updated += 1
        return updated

    if not scenario.gender:
        return 0
    main_teacher = _main_teacher(scenario.gender, scenario.programs or [])
    updated = 0
    for ts in TermSection.objects.filter(scenario=scenario).exclude(id__in=excluded_section_ids):
        name = main_teacher(ts.course_key, normalise_course_code(ts.course_code))
        if name is not None:
            if TermSectionMeeting.objects.filter(term_section=ts).update(instructor=name):
                updated += 1
    return updated
