"""Take the electives of a term from the online site to the local copy.

They are typed once, online, in the window "Elective courses" (ADR-035). A timetable that is
made on the local copy needs the same lists:

    online   manage.py term_electives export --year 1448 --term 2 > electives.json
    local    manage.py term_electives take electives.json             shows what would change
    local    manage.py term_electives take electives.json --apply     does it

The lists of that term are then those of the file, for every programme and both sides, and the
catalogue describes the courses on them as the online one does. A list is checked as the window
checks it: where one does not fit the plans here, nothing at all is taken.
"""

from __future__ import annotations

import json
from argparse import ArgumentParser
from pathlib import Path
from typing import Any

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from core.management.console import console_safe
from core.models import ElectiveCourse
from core.services.elective_lists import lists_to_edit
from core.services.elective_validation import ElectiveMappingError, replace_mappings
from core.services.student_helpers import normalize_code
from core.services.term_electives import SIDES, offered

#: What the catalogue says of a course besides whose it is and its code.
DESCRIBED = ("course_name", "category", "credit_hours", "prerequisites_csv")


class Command(BaseCommand):
    help = "Write the electives of a term to a file (export), or take them from one (take)."

    def add_arguments(self, parser: ArgumentParser) -> None:
        what = parser.add_subparsers(dest="what", required=True)
        export = what.add_parser("export", help="Print the lists of a term, on the online site.")
        export.add_argument("--year", required=True, help="The academic year, for example 1448.")
        export.add_argument("--term", required=True, type=int, choices=(1, 2, 3))
        take = what.add_parser("take", help="Let the lists here be those of the file.")
        take.add_argument("file", help="What export printed.")
        take.add_argument("--apply", action="store_true", help="Do it.")

    def handle(self, *args: Any, **options: Any) -> None:
        if options["what"] == "export":
            self.stdout.write(json.dumps(_lists_of(options["year"], options["term"]), indent=1))
            return
        try:
            data = json.loads(Path(options["file"]).read_bytes())
            # It is done in any case, and without --apply taken back: what is said is what happens.
            with transaction.atomic():
                changes = _take(data)
                transaction.set_rollback(not options["apply"])
        except ElectiveMappingError as refused:
            raise CommandError(f"Nothing was taken: {refused}") from refused
        except (OSError, ValueError, KeyError, TypeError) as wrong:
            raise CommandError(f"This is no file of 'export': {wrong!r}") from wrong
        for line in changes or ["The lists here are the same already."]:
            self.stdout.write(console_safe(line, self.stdout._out))
        if changes:
            self.stdout.write(
                "Done." if options["apply"] else "Nothing was changed. --apply does it."
            )


def _lists_of(year: str, term: int) -> dict[str, Any]:
    rows = [
        {"programme": normalize_code(row.programme), "section": side, "row": row}
        for side in SIDES
        for row in offered(year, term, side).select_related("elective").order_by("pk")
    ]
    if not rows:
        raise CommandError(f"No programme has electives in {year}/{term}.")
    courses = {one["row"].elective_id: one["row"].elective for one in rows}
    return {
        "academic_year": str(year),
        "term": term,
        "catalogue": [
            {
                "programme": course.programme,
                "course_code": course.course_code,
                **{field: getattr(course, field) for field in DESCRIBED},
            }
            for _pk, course in sorted(courses.items())
        ],
        "mappings": [
            {
                "programme": one["programme"],
                "section": one["section"],
                "placeholder_code": one["row"].placeholder_code,
                "course_code": one["row"].elective.course_code,
            }
            for one in rows
        ],
    }


def _take(data: dict[str, Any]) -> list[str]:
    """Let the term of the file have its lists, and say what that changed."""
    year, term = data["academic_year"], data["term"]
    said = []
    for course in data["catalogue"]:
        whose = {"programme": course["programme"], "course_code": course["course_code"]}
        now = {field: course[field] for field in DESCRIBED}
        before = ElectiveCourse.objects.filter(**whose).values(*DESCRIBED).first()
        if before != now:
            ElectiveCourse.objects.update_or_create(**whose, defaults=now)
            what = "new" if before is None else "changed"
            said.append(f"catalogue: {whose['programme']} {whose['course_code']} is {what}")
    wanted: dict[tuple[str, str], list[dict[str, str]]] = {
        (normalize_code(programme), side): []
        for side in SIDES
        for programme in offered(year, term, side).values_list("programme", flat=True)
    }
    for one in data["mappings"]:
        wanted.setdefault((one["programme"], one["section"]), []).append(one)
    for (programme, side), mappings in sorted(wanted.items()):
        seen = lists_to_edit(programme, year, term)["lists"][side]["version"]
        done = replace_mappings(year, term, programme, mappings, side=side, seen=seen)
        if done["before"] != done["after"]:
            said.append(
                f"{programme} ({side}): {_words(done['before'])} -> {_words(done['after'])}"
            )
    return said


def _words(courses: dict[str, list[str]]) -> str:
    return ", ".join(f"{slot} {' '.join(codes)}" for slot, codes in courses.items()) or "nothing"
