"""Put the advisors and the teachers who are older than the list of people on it.

manage.py people_convert                                      looks only
manage.py people_convert --apply [--same NAME] [--another NAME]

Once in each database, after its update. Every advisor is one person, together with the account
linked to their number. A teacher with the name of one of them is the same person; where
something speaks against that, it is asked, and nothing is written before every question has
its answer. The answers go by name: people have other numbers in each database.

Run it again after a time on older code, which does not know the list. Rows made meanwhile get
their person, and an account that was linked to another number follows. Else nothing changes.

It writes the list and the links to it, nothing else (``_nothing_else``). What it prints holds
names: keep it in a private file.
"""

import re
from argparse import ArgumentParser
from collections import Counter
from collections.abc import Iterable
from typing import Any

from django.core.management.base import BaseCommand, CommandError
from django.db import connection
from django.db.models import F

from core.management.console import console_safe
from core.models import AcademicAdvisor, Instructor, Person, UserScope
from core.services import people_names
from core.services.access import people, writer
from core.services.access.writer import RoleChangeRefused
from core.services.people_names import (
    ADVISOR_SCREEN,
    ANOTHER,
    TEACHER_SCREEN,
    Candidate,
    Incoming,
    NameAsked,
    name_key,
)

_SAME = "same"
_MAY = re.compile(
    "SELECT |(RELEASE |ROLLBACK TO )?SAVEPOINT "
    '|(INSERT INTO|UPDATE|DELETE FROM) "(people|person_names)" '
    '|UPDATE "(academic_advisors|instructors)" SET "person_id" = %s WHERE '
)


def _nothing_else(execute: Any, sql: str, params: Any, many: bool, context: Any) -> Any:
    if not _MAY.match(sql):
        raise CommandError(f"Undone: it was about to do something else ({sql[:60]} ...).")
    return execute(sql, params, many, context)


def _who(ids: Iterable[int]) -> dict[int, str]:
    """What these people are here. Not their numbers: those of a look are gone after it."""
    told = people.who_they_are(Person.objects.filter(pk__in=ids).order_by("pk"), arabic=False)
    return {one["id"]: f"{one['name']}: {', '.join(one['is'])}" for one in told}


def _whose(one: Candidate | Incoming) -> str:
    """Whom they have: "F, IS"."""
    return ", ".join(["/".join(sorted(one.sides)) or "side unknown", *sorted(one.programmes)])


class _Conversion:
    """One run over the rows as they are now."""

    def __init__(self, answers: dict[str, tuple[str, str]]) -> None:
        self.answers = answers
        self.asked: set[str] = set()
        self.open: list[str] = []
        self.lines: list[str] = []
        self.counts: dict[str, dict[str, int]] = {}
        accounts, everybody = self._accounts(), Person.objects.count()
        with connection.execute_wrapper(_nothing_else):
            # Older code links an account to another advisor without a word to the list.
            Person.objects.filter(
                advisor__isnull=False, user__userscope__advisor_id__gt=""
            ).exclude(user__userscope__advisor_id=F("advisor__advisor_id")).update(user=None)
            advisors = sorted(people_names.older_rows(AcademicAdvisor), key=lambda row: int(row.pk))
            self._rows("advisors", AcademicAdvisor, advisors, ADVISOR_SCREEN)
            self._rows("teachers", Instructor, people_names.older_rows(Instructor), TEACHER_SCREEN)
            linked = UserScope.objects.exclude(advisor_id="").order_by("user_id")
            for user_id, advisor_id in list(linked.values_list("user_id", "advisor_id")):
                people_names.link_account(user_id, advisor_id)
        for key, (name, _answer) in answers.items():
            if key not in self.asked:
                raise CommandError(f"No question is open about this name: {name}")
        now = self._accounts()
        self.changed = now != accounts or Person.objects.count() != everybody
        self.changed |= any(one["new"] or one["joined"] for one in self.counts.values())
        self.lines.append(
            f"people: {everybody} before, {Person.objects.count()} now; "
            f"with an account: {len(accounts)} before, {len(now)} now"
        )
        self._what_to_look_at()

    def _rows(self, what: str, model: Any, rows: Iterable[Any], source: str) -> None:
        there = set(Person.objects.values_list("pk", flat=True))
        done: Counter[str] = Counter()
        for row in rows:
            person = self._person_of(row, source)
            if person is None:
                done["asked"] += 1
                continue
            done["joined" if person.pk in there else "new"] += 1
        self.counts[what] = {one: done[one] for one in ("new", "joined", "asked")}
        self.lines.append(
            f"{what}: {model.objects.count()} in all; now a new person {done['new']}, now joined "
            f"with somebody who is there {done['joined']}, to be asked {done['asked']}"
        )

    def _person_of(self, row: Any, source: str) -> Person | None:
        if isinstance(row, AcademicAdvisor):
            # Whoever signs in with the (first) account of this number is this advisor.
            linked = UserScope.objects.filter(advisor_id=row.advisor_id).order_by("user_id")
            user_ids = linked.values_list("user_id", flat=True)[:1]
            theirs = Person.objects.filter(user_id__in=list(user_ids)).first()
            if theirs is not None:
                people_names.give_row(row, theirs, source=source)
                return theirs
        try:
            return people_names.person_of_row(row, source=source, answer="")
        except NameAsked as asked:
            found, free = asked.found, asked.free
        self.asked.add(found.key)
        name, answer = self.answers.get(found.key, ("", ""))
        if not answer:
            here = {one.person_id: _whose(one) for one in found.candidates}
            who = " | ".join(f"{text}, {here[pk]}" for pk, text in _who(here).items())
            what = "an advisor" if isinstance(row, AcademicAdvisor) else "a teacher"
            who += f". This one: {what}, {_whose(people_names.told_by(row))}"
            self.open.append(people_names.asked_line(found, who))
            return None
        if answer == _SAME:
            if found.why == "several":
                raise CommandError(
                    f"Several people have the name {name}. Answer --another, then join them on "
                    "the People page."
                )
            (answer,) = map(str, free)
        return people_names.person_of_row(row, source=source, answer=answer)

    def _accounts(self) -> dict[int, int]:
        return dict(Person.objects.filter(user__isnull=False).values_list("user_id", "pk"))

    def _what_to_look_at(self) -> None:
        for what, model in (("advisor", AcademicAdvisor), ("teacher", Instructor)):
            older = {row.pk for row in people_names.older_rows(model)}
            rows = model.objects.filter(person__isnull=True).exclude(pk__in=older)
            for row in rows.order_by("pk"):
                self.lines.append(f"LEFT OUT: {what} {row.pk}: {row.full_name}")
        for ids in people_names.namesakes():
            self.lines.append(f"ONE NAME, OR NEARLY: {' | '.join(_who(ids).values())}")
        nobodys = people.accounts(people.Filters()).filter(person__isnull=True)
        for username, number in nobodys.values_list("username", "userscope__advisor_id"):
            linked = f", linked to advisor no. {number}" if number else ""
            self.lines.append(f"NOBODY'S ACCOUNT: {username}{linked}")


class _LookedOnly(Exception):
    def __init__(self, seen: _Conversion) -> None:
        self.seen = seen


class Command(BaseCommand):
    help = "Put the advisors and teachers older than the list of people on it (once)."

    def add_arguments(self, parser: ArgumentParser) -> None:
        parser.add_argument(
            "--apply", action="store_true", help="Write it; without this flag nothing changes."
        )
        for name, text in (("same", "the person who has it"), ("another", "another person")):
            parser.add_argument(
                f"--{name}",
                action="append",
                default=[],
                metavar="NAME",
                help=f"The name of a question is {text} (repeatable).",
            )

    def handle(self, *args: Any, **options: Any) -> None:
        answers: dict[str, tuple[str, str]] = {}
        for answer in (_SAME, ANOTHER):
            for name in options[answer]:
                if answers.setdefault(name_key(name), (name, answer))[1] != answer:
                    raise CommandError(f"Both answers are given for {name}.")

        def work() -> _Conversion:
            done = _Conversion(answers)
            if done.open or not options["apply"]:
                raise _LookedOnly(done)
            if done.changed:
                given = {one: options[one] for one in (_SAME, ANOTHER) if options[one]}
                writer.audit(writer.SERVER, "people.convert", {**done.counts, **given})
            return done

        try:
            told = writer.alone(work, names=True)
        except _LookedOnly as looked:
            told = looked.seen
        except RoleChangeRefused as exc:
            raise CommandError(str(exc)) from exc
        for line in told.lines + told.open:
            self.stdout.write(console_safe(line, self.stdout._out))
        if told.open:
            text = (
                "Nothing was written. Answer every ASK line first, with --same NAME (the person "
                "who has it) or --another NAME."
            )
            if options["apply"]:
                raise CommandError(text)
            self.stdout.write(text)
        elif options["apply"]:
            self.stdout.write(self.style.SUCCESS("Written." if told.changed else "All was done."))
        else:
            again = " and the same answers" if answers else ""
            self.stdout.write(f"Nothing was written: run it with --apply{again}.")
