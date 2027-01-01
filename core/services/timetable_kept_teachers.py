"""A timetable that is finished keeps its teachers.

Who may teach a course is said once, on the Instructors screen, for every term. A timetable
follows that list while it is planned: the teacher of a section is the engine's pick among
the people named for its course, and another list gives another pick. Without this module,
naming the teachers of the next term would change the timetables of this one.

A timetable keeps its teachers (:func:`is_due`) once it is published, or once its term is
running or over and a later one is planned. ``TimetableScenario.teachers_kept_at`` says since
when. :func:`keep` stores the teachers exactly as the timetable shows them that moment, in
its own rows (``SectionInstructor``, the engine's picks with the source ``kept``), and from
then on ``section_teacher_assignment`` reads nothing but these rows. A draft that is due no
more, because a term was moved by mistake and set back, follows the list again.

What brings the timetables up to date:

* publishing one, and moving a term (:func:`settle`);
* every writer of what the engine picks from first calls :func:`keep_due`: the teachers of a
  course, a teacher's hours, free times and active mark, and the study plans, which say which
  programme's teachers a course has. So one that became due unnoticed, such as a draft made
  for the running term, keeps the teachers it had before that change.
  ``tests/test_timetable_kept_teachers.py`` lists these writers and fails on a new one.

A teacher who leaves is replaced in the timetable itself, section by section
(``timetable_teacher_change``).

Only with one teacher per section (``timetable_flags.is_one_teacher_active``). Without it a
course's teachers are all charged with all its sections, and no row says more.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field

from django.db import transaction
from django.db.models import Exists, OuterRef
from django.utils import timezone

from core.models import SectionInstructor, SectionPlacement, TimetableScenario
from core.services.academic_settings import load_defaults
from core.services.section_teacher_assignment import (
    ROLE_PRIMARY,
    SOURCE_ENGINE,
    SOURCE_KEPT,
    STATUS_ENGINE,
    STATUS_FROZEN,
    STATUS_FROZEN_UNKNOWN,
    STATUS_UNKNOWN,
    invalidate_scope,
    load_assignment,
    write_names,
)
from core.services.timetable_flags import is_one_teacher_active

#: Kept with a run whose timetable began to keep its teachers, or stopped to, meanwhile.
CHANGED_MEANWHILE = (
    "This timetable's teachers were settled while it was running, so nothing was changed. "
    "Run it again. "
    "ثُبِّت مدرّسو هذا الجدول أثناء التشغيل، فلم يتغير شيء. أعد التشغيل."
)
#: A timetable whose teachers follow the Instructors screen.
NOT_KEPT = {"teachers_kept_at": None, "teachers_kept_courses": None}
_MARK = ["teachers_kept_at", "teachers_kept_courses"]


@dataclass(frozen=True)
class Settled:
    """The timetables :func:`settle` changed, by id."""

    kept: list[int] = field(default_factory=list)
    following: list[int] = field(default_factory=list)


def is_due(scenario: TimetableScenario, terms: Mapping[str, int] | None = None) -> bool:
    """Whether the timetable keeps its teachers: it is published, or its term is running or
    over and a later one is planned. ``terms`` as ``load_defaults`` gives them."""
    return scenario.status == "published" or is_due_as_draft(scenario, terms)


def is_due_as_draft(scenario: TimetableScenario, terms: Mapping[str, int] | None = None) -> bool:
    """:func:`is_due` for a draft of the timetable's term."""
    terms = terms or load_defaults()
    try:
        own = (int(scenario.academic_year), int(scenario.term))
    except ValueError:
        return False
    running = (terms["currentYear"], terms["currentTerm"])
    planned = (terms["academic_year"], terms["term"])
    return own <= running and own < planned


def keep(scenario: TimetableScenario) -> None:
    """Store the teachers of ``scenario`` as it shows them now, and read them from there.

    The engine's picks that no row holds yet get one, and a stored pick that is no longer
    shown goes. A teacher a person named stays as named, and a section that another timetable
    owns or shows is not touched: its teacher is its owner's.

    The caller holds the timetable's row locked, inside a transaction.
    """
    assignment = load_assignment(scenario.pk, ignore_pin=True, incomplete="collect")
    stored = {
        (course_key, label): (pk, teacher)
        for pk, course_key, label, teacher in SectionInstructor.objects.filter(
            scenario=scenario, role=ROLE_PRIMARY, source=SOURCE_ENGINE
        ).values_list("pk", "course_key", "section", "instructor_id")
    }
    stay: list[int] = []
    gone: list[int] = []
    added: dict[tuple[str, str], SectionInstructor] = {}
    for slot in assignment.slots:
        row, held = stored.pop(slot.row_key, (None, None))
        status = assignment.status[slot.key]
        if status in (STATUS_FROZEN, STATUS_FROZEN_UNKNOWN):
            continue
        shown = assignment.teacher[slot.key] if status == STATUS_ENGINE else None
        if status == STATUS_UNKNOWN and held == slot.fixed:
            shown = held  # not shown, but held for it until its week is whole again
        if row is not None:
            (stay if shown == held else gone).append(row)
        if shown is not None and shown != held:
            added[slot.row_key] = SectionInstructor(
                scenario=scenario,
                course_key=slot.row_key[0],
                section=slot.row_key[1],
                instructor_id=shown,
                role=ROLE_PRIMARY,
                source=SOURCE_KEPT,
            )
    # Those left are of sections that stand nowhere now: one placed again has its teacher.
    stay += [row for row, _teacher in stored.values()]
    SectionInstructor.objects.filter(pk__in=gone).delete()
    SectionInstructor.objects.filter(pk__in=stay).update(source=SOURCE_KEPT)
    SectionInstructor.objects.bulk_create(added.values())
    write_names(scenario.pk, assignment)
    scenario.teachers_kept_at = timezone.now()
    scenario.teachers_kept_courses = sorted(
        {slot.row_key[0] for slot in assignment.slots if slot.eligible}
    )
    scenario.save(update_fields=_MARK)
    invalidate_scope(scenario.pk)


def released_source(source: str) -> str:
    """The source of a teacher's row once its timetable follows the list again."""
    return SOURCE_ENGINE if source == SOURCE_KEPT else source


def _follow(scenario: TimetableScenario) -> None:
    """The kept picks are the engine's again, and count as long as the list allows them."""
    SectionInstructor.objects.filter(scenario=scenario, source=SOURCE_KEPT).update(
        source=SOURCE_ENGINE
    )
    for name, value in NOT_KEPT.items():
        setattr(scenario, name, value)
    scenario.save(update_fields=_MARK)
    invalidate_scope(scenario.pk)


def due_ids(*, follow: bool = False) -> list[int]:
    """The timetables that should keep their teachers and do not yet; with ``follow`` also
    those that should no more. One without a class has no teachers to keep: whoever makes
    a timetable for the running term gets them from the engine first."""
    terms = load_defaults()
    rows = TimetableScenario.objects.only("pk", "status", "academic_year", "term")
    placed = Exists(SectionPlacement.objects.filter(board__scenario=OuterRef("pk")))
    ids = [one.pk for one in rows.filter(placed, teachers_kept_at=None) if is_due(one, terms)]
    if follow:
        kept = rows.exclude(teachers_kept_at=None)
        ids += [one.pk for one in kept if not is_due(one, terms)]
    return ids


def settle(*, follow: bool = True) -> Settled:
    """Bring every timetable to what its state and the two terms ask for."""
    done = Settled()
    if not is_one_teacher_active():
        return done
    with transaction.atomic():
        ids = due_ids(follow=follow)
        if not ids:
            return done
        terms = load_defaults()
        for one in list(
            TimetableScenario.objects.select_for_update().filter(pk__in=ids).order_by("pk")
        ):
            # Another request may have done it while this one waited.
            is_kept = one.teachers_kept_at is not None
            if is_due(one, terms) == is_kept:
                continue
            if is_kept:
                _follow(one)
                done.following.append(one.pk)
            else:
                keep(one)
                done.kept.append(one.pk)
    return done


def keep_due() -> None:
    """Called by whoever is about to change what the engine picks teachers from: a timetable
    that is finished keeps those it has now.

    It saves, so a page calls it after asking for the person's right (``write_guard``), and
    it locks timetables, so never inside ``audited_transaction``: a change of a timetable
    holds its lock while it waits for the audit one."""
    settle(follow=False)
