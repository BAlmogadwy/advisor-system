"""Let every finished timetable keep its teachers now.

A timetable that is published, or whose term is running or over, keeps the teachers it has
(``core.services.timetable_kept_teachers``). That happens by itself: when it is published, when
a term is moved, and before the next change of who teaches what. This command does it at once,
so a release can say which timetables they are, and check them.

It says what it would do. ``--apply`` does it.
"""

from __future__ import annotations

from typing import Any

from django.core.management.base import BaseCommand

from core.models import TimetableScenario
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
        rows = TimetableScenario.objects.filter(pk__in=due_ids(follow=True)).order_by("pk")
        for one in rows:
            what = "follows the Instructors page again" if one.teachers_kept_at else "keeps them"
            self.stdout.write(
                f"{one.pk}  {one.academic_year}/{one.term}  {one.gender or '-'}  {one.status}: {what}"
            )
        if not rows:
            self.stdout.write("Nothing to do.")
        elif options["apply"]:
            done = settle()
            self.stdout.write(
                f"Done: {len(done.kept)} keep them, {len(done.following)} follow again."
            )
        else:
            self.stdout.write("Nothing was changed. --apply does it.")
