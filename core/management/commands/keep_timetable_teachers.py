"""Let every finished timetable keep its teachers now.

A timetable that is published, or whose term is running or over, keeps the teachers it has
(``core.services.timetable_kept_teachers``). That happens by itself: when it is published, when
a term is moved, and before the next change of who teaches what. This command does it at once
for those that were finished before the program could do it.

The list of teachers may have changed since such a timetable was finished. What was stored for
it then stays. So the command names every section whose teacher is not the one the pages show
now, or whose classes say somebody else, and does nothing until ``--apply``: look at them first.
A teacher who is wrong there is changed afterwards in the timetable itself ("Change teacher").
"""

from __future__ import annotations

from typing import Any

from django.core.management.base import BaseCommand
from django.db import transaction

from core.models import TermSection, TermSectionMeeting, TimetableScenario
from core.services.section_teacher_assignment import (
    STATUS_FROZEN_UNKNOWN,
    STATUS_NO_LINKS,
    section_teacher_display,
)
from core.services.timetable_flags import is_one_teacher_active
from core.services.timetable_kept_teachers import due_ids, settle


class Command(BaseCommand):
    help = "Let every finished timetable keep the teachers it has (see it first, then --apply)."

    def add_arguments(self, parser: Any) -> None:
        parser.add_argument("--apply", action="store_true", help="Do it.")

    def handle(self, *args: Any, **options: Any) -> None:
        if not is_one_teacher_active():
            self.stdout.write("One teacher per section is off here: there is nothing to keep.")
            return
        # It is done in any case, and without --apply taken back: so what it says is exactly
        # what happens.
        with transaction.atomic():
            before = {pk: _teachers(pk) for pk in due_ids(follow=True)}
            done = settle(as_stored=True)
            changed = TimetableScenario.objects.filter(pk__in=[*done.kept, *done.following])
            for one in changed.order_by("pk"):
                kept = one.pk in done.kept
                self.stdout.write(
                    f"{one.pk}  {one.academic_year}/{one.term}  {one.gender or '-'}  {one.status}: "
                    + ("keeps them" if kept else "follows the Instructors page again")
                )
                for line in _others(before[one.pk], _teachers(one.pk)) if kept else ():
                    self.stdout.write(f"     {line}")
            transaction.set_rollback(not options["apply"])
        if not before:
            self.stdout.write("Nothing to do.")
        elif options["apply"]:
            self.stdout.write(
                f"Done: {len(done.kept)} keep them, {len(done.following)} follow again."
            )
        else:
            self.stdout.write("Nothing was changed. --apply does it.")


def _teachers(scenario_id: int) -> dict[int, tuple[str, str, list[str]]]:
    """Each section of the timetable's own: what it is called, the teacher the pages show, and
    every name its classes say."""
    shown = section_teacher_display(scenario_id)
    out = {}
    for section in (
        TermSection.objects.filter(scenario_id=scenario_id)
        .order_by("course_key", "section")
        .prefetch_related("meetings")
    ):
        classes = sorted(section.meetings.all(), key=lambda one: one.pk)
        said = list(dict.fromkeys(filter(None, map(_name, classes))))
        row = shown.get(section.pk) or {"name": None, "status": STATUS_NO_LINKS}
        by_name = row["status"] in (STATUS_NO_LINKS, STATUS_FROZEN_UNKNOWN)
        teacher = row["name"] or (said[0] if by_name and said else "")
        # CS111 is two courses: the key has the name too.
        out[section.pk] = (f"{section.course_key} {section.section}", teacher, said)
    return out


def _name(meeting: TermSectionMeeting) -> str:
    return str(meeting.instructor or "").strip()


def _others(
    before: dict[int, tuple[str, str, list[str]]], after: dict[int, tuple[str, str, list[str]]]
) -> list[str]:
    """The sections whose teacher is not the one that was shown, or said, before."""
    lines = []
    for pk, (section, teacher, _said) in after.items():
        _section, shown, said = before[pk]
        others = ", ".join(name for name in said if name != teacher)
        notes = [
            note
            for note, differs in (
                (f"the pages showed {shown or 'nobody'}", shown != teacher),
                (f"its classes said {others}", others),
            )
            if differs
        ]
        if notes:
            lines.append(f"{section}: {teacher or 'nobody'} ({', '.join(notes)})")
    return lines
