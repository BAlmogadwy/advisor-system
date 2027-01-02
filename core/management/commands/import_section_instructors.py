"""Import per-section instructor assignments from the registrar's faculty report.

Usage:
    python manage.py import_section_instructors --file "<saved page>.html" --dry-run
    python manage.py import_section_instructors --file "<saved page>.html"
    python manage.py import_section_instructors --file a.html --file b.mhtml

Reads ``facultySectionsAvilableSeats.do`` (the only source that names an
instructor per section) and writes ``SectionInstructor`` rows keyed on the
registrar's own key: the term the page is of, the course and the section.

This command is **additive and inert**: it creates people (``core.services.people_names``),
their ``Instructor`` rows and ``SectionInstructor`` rows only.  It never touches ``TermSectionMeeting.instructor``
and never touches who may teach a course, so no planner, clash, cap, compaction or
export behaviour changes as a result of running it.

The pages of one run are all of one term, the running one or the next.

With ``TIMETABLE_ONE_TEACHER_PER_SECTION`` on, one thing reads its global rows:
a global section placed on a scenario's board is frozen there, and its row
names the teacher charged for it (fixed load, never changed). It still writes no
scenario row and no meeting name.
"""

from __future__ import annotations

from argparse import ArgumentParser
from typing import Any

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from core.management.console import console_safe
from core.models import Instructor, SectionInstructor
from core.services import people_names, real_sections
from core.services.college_page import link_teacher, teachers_named
from core.services.faculty_sections_import import parse_college_page, summarise
from core.services.student_sections import section_gender


class Command(BaseCommand):
    help = "Import per-section instructor assignments from the registrar faculty-sections report"

    def add_arguments(self, parser: ArgumentParser) -> None:
        parser.add_argument(
            "--file",
            action="append",
            required=True,
            dest="files",
            help="Saved faculty-sections page (.html or .mhtml). Repeatable.",
        )
        parser.add_argument(
            "--dry-run",
            action="store_true",
            help="Report what would change and write nothing.",
        )
        parser.add_argument(
            "--role",
            default="primary",
            choices=("primary", "co", "lab"),
            help="Role to record for the imported assignment (default: primary).",
        )
        parser.add_argument(
            "--only-known-sections",
            action="store_true",
            help=(
                "Import an assignment only where the section already exists locally. "
                "Without it, an assignment for a not-yet-scraped section is kept and "
                "resolves when that section arrives."
            ),
        )

    @staticmethod
    def _term(
        year: int | None, term: int | None, before: real_sections.Term | None
    ) -> real_sections.Term:
        """The term this page says it is of, or a refusal: a teacher is one term's."""
        if year is None or term is None:
            raise CommandError("This page does not say its year and term; nothing was imported.")
        try:
            of = real_sections.chosen(f"{year}/{term}", real_sections.running())
        except ValueError as exc:
            raise CommandError(f"The page is of another term: {exc}") from exc
        if before not in (None, of):
            raise CommandError(f"The files are of two terms, {before} and {of}. Import each alone.")
        return of

    def handle(self, *args: Any, **options: Any) -> None:
        files: list[str] = list(options["files"])
        dry_run: bool = bool(options["dry_run"])
        role: str = str(options["role"])
        only_known: bool = bool(options["only_known_sections"])

        rows_by_key: dict[tuple[str, str], Any] = {}
        source_of: dict[tuple[str, str], str] = {}
        cross_file_conflicts: list[str] = []
        of: real_sections.Term | None = None
        for path in files:
            try:
                with open(path, "rb") as handle:
                    header, result = parse_college_page(handle.read())
            except OSError as exc:
                # FileNotFoundError, IsADirectoryError and PermissionError are all
                # OSError; a saved page's sibling "_files" directory hits the last.
                raise CommandError(
                    f"Cannot read {console_safe(path, self.stdout._out)}: {exc}"
                ) from exc
            self.stdout.write(console_safe(path, self.stdout._out))
            of = self._term(header.year, header.term, of)
            self.stdout.write(f"    term: {of}")
            for label, value in summarise(result).items():
                self.stdout.write(f"    {label}: {value}")
            if result.duplicates:
                # A real registrar contradiction, not the benign capacity repeat.
                self.stdout.write(
                    self.style.WARNING(
                        f"    {result.duplicates} section(s) published with conflicting "
                        f"instructor/meeting data — those rows were NOT merged."
                    )
                )
            for row in result.rows:
                key = (row.course_key, row.section)
                previous = rows_by_key.get(key)
                if previous is None or (row.has_instructor and not previous.has_instructor):
                    # Later files win, matching the shell habit of listing oldest
                    # first — and a named instructor always beats a blank, so a
                    # report that merely omits a section cannot erase it.
                    rows_by_key[key] = row
                    source_of[key] = path
                elif row.has_instructor and row.instructor != previous.instructor:
                    cross_file_conflicts.append(
                        f"{row.course_key}/{row.section}: "
                        f"{previous.instructor!r} ({console_safe(source_of[key], self.stdout._out)})"
                        f" -> {row.instructor!r}"
                    )
                    rows_by_key[key] = row
                    source_of[key] = path

        if cross_file_conflicts:
            # Silently resolving these by argument order loses real assignments:
            # on two saved snapshots of the male report, 105 of 305 shared sections
            # disagreed and 22 assignments vanished depending on --file order.
            self.stdout.write(
                self.style.WARNING(
                    f"\n{len(cross_file_conflicts)} section(s) disagree between files; "
                    f"the LAST file listed wins:"
                )
            )
            for line in cross_file_conflicts[:20]:
                self.stdout.write(f"    {line}")
            if len(cross_file_conflicts) > 20:
                self.stdout.write(f"    ... and {len(cross_file_conflicts) - 20} more")

        assignable = [r for r in rows_by_key.values() if r.has_instructor]
        if of is None or not assignable:
            raise CommandError("No rows carrying an instructor were found; nothing to import.")

        # Does the section exist locally?  Reported, never enforced — the link is
        # keyed on the registrar's identity, so an assignment for a section we have
        # not scraped yet is valid and resolves the moment that section arrives.
        known = {
            (str(ck).strip().upper(), str(sec).strip().upper())
            for ck, sec in real_sections.of_term(*of).values_list("course_key", "section")
        }
        matched = [r for r in assignable if (r.course_key, r.section) in known]
        if only_known:
            # The operator asked to record only what our own sections can carry.
            # Everything else is dropped here, loudly — a silent narrowing would
            # read as "the report had nothing more to give".
            dropped = len(assignable) - len(matched)
            assignable = matched
            if dropped:
                self.stdout.write(
                    self.style.WARNING(
                        f"--only-known-sections: dropped {dropped} assignment(s) "
                        f"for sections not present locally."
                    )
                )
            if not assignable:
                raise CommandError("No assignment matched a local section; nothing to import.")

        # Whose names these are: two spellings of one person are one person.
        incoming = [
            people_names.Incoming(
                row.instructor, frozenset({section_gender(row.section)}) & {"M", "F"}
            )
            for row in assignable
        ]
        found = people_names.check(incoming, people_names.TEACHER)
        new_names = [key for key, one in found.items() if one.status == people_names.NEW]
        questions = [one for one in found.values() if one.status == people_names.QUESTION]

        self.stdout.write("")
        self.stdout.write(f"sections carrying an instructor : {len(assignable)}")
        self.stdout.write(f"  matching a local section      : {len(matched)}")
        self.stdout.write(
            f"  no local section              : "
            f"{0 if only_known else len(assignable) - len(matched)}"
            f"{' (dropped)' if only_known else ' (kept anyway)'}"
        )
        known_names = len(found) - len(new_names) - len(questions)
        self.stdout.write(f"distinct instructors            : {len(found)}")
        self.stdout.write(f"  already known                 : {known_names}")
        self.stdout.write(f"  to be created                 : {len(new_names)}")
        if questions:
            self.stdout.write(
                self.style.WARNING(
                    f"  questions, left out here      : {len(questions)} (somebody already has "
                    "the name and something does not fit; answer them on the upload page): "
                    + console_safe("; ".join(one.name for one in questions), self.stdout._out)
                )
            )

        if dry_run:
            self.stdout.write(self.style.WARNING("\n--dry-run: nothing written."))
            return

        links = {"created": 0, "updated": 0, "unchanged": 0}
        with transaction.atomic():
            people, _settled, created_people = teachers_named(
                incoming, source="teacher_import", by=""
            )
            for row in assignable:
                assigned = people.get(people_names.name_key(row.instructor))
                if assigned is not None:
                    links[link_teacher(of, row.course_key, row.section, assigned, role)] += 1

        self.stdout.write("")
        self.stdout.write(self.style.SUCCESS(f"instructors created : {created_people}"))
        self.stdout.write(self.style.SUCCESS(f"assignments created : {links['created']}"))
        self.stdout.write(self.style.SUCCESS(f"assignments updated : {links['updated']}"))
        self.stdout.write(f"assignments unchanged: {links['unchanged']}")
        self.stdout.write(
            f"\nsection_instructors total: {SectionInstructor.objects.count()}"
            f"   instructors total: {Instructor.objects.count()}"
        )
