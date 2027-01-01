"""Let every finished timetable keep its teachers now.

A timetable that is published, or whose term is running or over, keeps the teachers it has
(``core.services.timetable_kept_teachers``). That happens by itself: when it is published, when
a term is moved, and before the next change of who teaches what. This command does it at once
for those that were finished before the program could do it.

The list of teachers may have changed since such a timetable was finished. What was stored for
it then stays. So the command names every section whose teacher is not the one the pages show
now, or not the one its classes say, and does nothing until ``--apply``: look at them first. A
teacher who is wrong there is changed afterwards in the timetable itself ("Change teacher").
"""

from __future__ import annotations

from typing import Any

from django.core.management.base import BaseCommand
from django.db import transaction

from core.models import TermSectionMeeting, TimetableScenario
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
                for line in _others(before.get(one.pk, {}), _teachers(one.pk)) if kept else ():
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


def _teachers(scenario_id: int) -> dict[str, tuple[str, str]]:
    """Each section of the timetable's own: the teacher the pages show, and the one its
    classes say."""
    shown = section_teacher_display(scenario_id)
    out: dict[str, tuple[str, str]] = {}
    for section_id, code, label, said in (
        TermSectionMeeting.objects.filter(term_section__scenario_id=scenario_id)
        .order_by("term_section__course_code", "term_section__section", "pk")
        .values_list(
            "term_section_id", "term_section__course_code", "term_section__section", "instructor"
        )
    ):
        row = shown.get(section_id) or {"name": None, "status": STATUS_NO_LINKS}
        by_name = row["status"] in (STATUS_NO_LINKS, STATUS_FROZEN_UNKNOWN)
        out.setdefault(f"{code} {label}", (row["name"] or (said if by_name else ""), said))
    return out


def _others(before: dict[str, tuple[str, str]], after: dict[str, tuple[str, str]]) -> list[str]:
    """The sections whose teacher is not the one that was shown, or said, before."""
    lines = []
    for section, (teacher, _said) in after.items():
        shown, said = before.get(section, (teacher, teacher))
        notes = [
            f"{who} {name or 'nobody'}"
            for who, name in (("the pages showed", shown), ("its classes said", said))
            if name != teacher
        ]
        if notes:
            lines.append(f"{section}: {teacher or 'nobody'} ({', '.join(notes)})")
    return lines
