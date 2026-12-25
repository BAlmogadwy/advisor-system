"""Auto-register advisors from scraped student data, and give every advisor ONE sign-in.

``Student.advisor_id`` holds either an advisor id this database already knows
(a number) or the advisor's full name, which the scraper stores while no
advisor row carries that name. For every such name this command:

- reuses the id of the advisor row that already carries the name, or assigns
  the next free integer id (above every id a student, advisor row or user
  scope holds, so a new advisor never inherits a stale account);
- creates or updates the AcademicAdvisor row (placeholder e-mail for a new one);
- replaces the name with the id on every student;
- makes sure the advisor has ONE sign-in. An advisor id that already has an
  ADVISOR account keeps it and only its scope is refreshed: re-seeding after a
  new intake used to add a second account (``name_2``) for the same advisor.
  Otherwise one account is created; its username is the first, second and last
  transliterated name parts (owner 2026-12-03), with a numeric suffix only if
  two people still match.

Students that already hold an advisor id get the same guarantee: an id that
students reach, that a named advisor row carries and that no ADVISOR account
holds gets one account. This is how production's advisors get their sign-ins
after a student-delta publish, which creates advisor rows but never accounts
(ADR-008). An id no advisor row carries, a row without a usable name and a name
two advisor rows share are reported and skipped.

Every new name is compared with the list of people (``core.services.people_names``): a
teacher who already has the name becomes that advisor, the same person; two spellings of one
person are one advisor. When something does not fit - they teach only women and these students
are men, say - the preview asks, and also before somebody's existing account gets students.
The same person keeps that one account. The answer comes from the page (``answers``) or from
``--same`` / ``--another``; without one the name stays on its students and the next run asks
again.

Placeholder values such as ``null`` are not names: they are reported and left
alone (the next scrape clears them). A name two advisor rows share is skipped
until those rows are merged.

New accounts share one first password and must set their own at first sign-in
(``UserScope.password_change_required``; owner 2026-12-03). The password comes
from --ask-password (typed twice at a prompt that does not echo it), else
--password, else SEED_ADVISOR_PASSWORD, and must pass the site's password rules;
with none of them a random token is generated and printed once. A dry run writes
nothing and neither asks for, generates nor prints a password.

The dashboard's Seed Advisors button shows the dry run first. Its confirm passes
``expect_preview``, a stealth option that never appears on the command line: the
fingerprint (``preview_fingerprint``, a SHA-256 of the preview's text) of the
preview the page showed. That run refuses, writing nothing, unless its own preview
has the same fingerprint, and it takes the first password only from ``password``
(typed twice on the page), never from a prompt, the environment or a generated one.
"""

import getpass
import hashlib
import io
import os
import secrets
import sys
import warnings
from collections import defaultdict
from collections.abc import Callable
from dataclasses import dataclass, replace
from typing import Any

from django.contrib.auth.hashers import make_password
from django.contrib.auth.models import Group, User
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError
from django.db.models import Q

from core.models import AcademicAdvisor, Student, UserScope
from core.services import people_names
from core.services.access import writer
from core.services.access.catalogue import Role
from core.services.access.resolver import enabled
from core.services.advisor_names import clean_advisor_name, is_numeric_advisor_id
from core.services.advisors import transliterate_arabic, upsert_academic_advisor
from core.services.audit import audited_transaction
from core.services.rbac import (
    ROLE_ADVISOR,
    ensure_role_groups,
    set_user_scope,
)
from core.services.student_sections import cohort_of_student_section


def _is_integer_id(value: object) -> bool:
    """Return True if *value* is an already-assigned integer ID (plain ASCII digits)."""
    return is_numeric_advisor_id(str(value if value is not None else "").strip())


def _username_candidate(full_name: str) -> str:
    """First, second and last transliterated name parts (owner 2026-12-03)."""
    parts = transliterate_arabic(full_name).split()
    if len(parts) > 3:
        parts = [parts[0], parts[1], parts[-1]]
    return "_".join(parts) or "advisor"


def _taken_usernames() -> set[str]:
    return {username.lower() for username in User.objects.values_list("username", flat=True)}


def _free_username(full_name: str, taken: set[str]) -> str:
    """The name's username, suffixed ``_2``, ``_3``... while an account holds it."""
    base = _username_candidate(full_name)
    candidate = base
    suffix = 2
    while candidate.lower() in taken:
        candidate = f"{base}_{suffix}"
        suffix += 1
    taken.add(candidate.lower())
    return candidate


def _build_username_map(advisor_names: list[str], taken: set[str] | None = None) -> dict[str, str]:
    """Map each full name that needs an account to a username no account holds yet."""
    taken = _taken_usernames() if taken is None else taken
    return {full_name: _free_username(full_name, taken) for full_name in advisor_names}


def _advisor_accounts(advisor_id: str) -> list[tuple[int, str]]:
    """(user id, username) of every ADVISOR account scoped to *advisor_id*."""
    accounts = UserScope.objects.filter(advisor_id=advisor_id)
    if enabled():
        accounts = accounts.filter(user_id__in=writer.holding(Role.ADVISOR))
    else:
        accounts = accounts.filter(user__groups__name=ROLE_ADVISOR)
    return list(accounts.order_by("user_id").values_list("user_id", "user__username").distinct())


def _own_account(advisor_id: str, person_id: int | None) -> str:
    """The username of this advisor, whatever its roles: their one account."""
    if not enabled():
        return ""
    theirs = Q(userscope__advisor_id=advisor_id)
    if person_id is not None:
        theirs |= Q(person=person_id)
    accounts = User.objects.filter(theirs).order_by("pk")
    return accounts.values_list("username", flat=True).first() or ""


def _programmes(advisor_values: list[str]) -> str:
    """Every programme studied by the students holding one of *advisor_values*."""
    programs = (
        Student.objects.filter(advisor_id__in=advisor_values)
        .exclude(program="")
        .values_list("program", flat=True)
        .distinct()
    )
    return ";".join(sorted(p for p in programs if p is not None))


def _stdin_is_terminal() -> bool:
    return sys.stdin is not None and sys.stdin.isatty()


def _ask_password() -> str:
    """The shared first password, typed twice at a prompt that does not echo it."""
    if not _stdin_is_terminal():
        raise CommandError(
            "--ask-password needs an interactive terminal (over ssh: ssh -t). Nothing was changed."
        )
    with warnings.catch_warnings():
        # When getpass cannot control the terminal it warns (GetPassWarning) and
        # falls back to a prompt that ECHOES what is typed: refuse instead.
        warnings.simplefilter("error", getpass.GetPassWarning)
        try:
            first = getpass.getpass("Shared first password for the new advisor accounts: ")
            if not first:
                raise CommandError("No password was typed. Nothing was changed.")
            if getpass.getpass("Type it again: ") != first:
                raise CommandError("The two passwords differ. Nothing was changed.")
        except getpass.GetPassWarning as exc:
            raise CommandError(
                "This terminal cannot hide the password, so none was read. Nothing was changed."
            ) from exc
    return first


@dataclass(frozen=True)
class _MissingSignIn:
    """An advisor id students hold, with a named advisor row and no ADVISOR account."""

    advisor_id: str
    full_name: str
    departments: str
    students: int


class StalePreviewError(CommandError):
    """A confirmed seed whose preview is no longer the one the super admin saw."""


class Command(BaseCommand):
    help = "Auto-register advisors from scraped student data and give each advisor one sign-in"

    # The Seed Advisors button's confirm only (call_command, never the command
    # line): the fingerprint of the preview the page showed.
    # ``answers``: the replies to its questions about names, by the name's key.
    stealth_options = ("expect_preview", "answers")

    #: SHA-256 of the preview this run printed; None when there is nothing to do.
    preview_fingerprint: str | None = None
    #: Advisor sign-ins this run creates (a dry run: would create).
    new_accounts: int = 0
    #: The names somebody else already has and something does not fit.
    questions: list[people_names.Found]

    def add_arguments(self, parser: Any) -> None:
        parser.add_argument(
            "--dry-run",
            action="store_true",
            help="Preview without making changes",
        )
        parser.add_argument(
            "--password",
            type=str,
            default=None,
            help=(
                "First password for every new advisor account; each must set its own at "
                "first sign-in (overrides SEED_ADVISOR_PASSWORD env var)"
            ),
        )
        parser.add_argument(
            "--ask-password",
            action="store_true",
            help=(
                "Type the first password at a prompt that does not echo it (twice), so it "
                "lands in no shell history; needs a terminal (over ssh: ssh -t)"
            ),
        )

        parser.add_argument(
            "--same",
            action="append",
            default=[],
            metavar="NAME",
            help="This name of a question is the person who already has it (repeatable)",
        )
        parser.add_argument(
            "--another",
            action="append",
            default=[],
            metavar="NAME",
            help="This name of a question is another person with the same name (repeatable)",
        )

    def handle(self, *args: Any, **opts: Any) -> None:
        # Force UTF-8 stdout on Windows to handle Arabic names
        # Skip when called via call_command() with StringIO (no buffer attribute)
        if sys.platform == "win32" and not isinstance(self.stdout, io.TextIOWrapper):
            inner = getattr(self.stdout, "_out", None)
            if inner and hasattr(inner, "buffer"):
                self.stdout._out = io.TextIOWrapper(  # type: ignore[attr-defined]
                    inner.buffer,
                    encoding="utf-8",
                    errors="replace",
                )

        dry_run = opts["dry_run"]
        if opts.get("ask_password") and opts.get("password"):
            raise CommandError("Pass either --ask-password or --password, not both.")
        self._preview = hashlib.sha256()
        self.preview_fingerprint = None
        self.new_accounts = 0
        self.questions = []

        # 1. Every distinct advisor value on a student
        all_advisor_values = list(
            Student.objects.exclude(advisor_id="")
            .values_list("advisor_id", flat=True)
            .distinct()
            .order_by("advisor_id")
        )

        if not all_advisor_values:
            self.stdout.write(self.style.WARNING("No advisors found in student data."))
            self._check_preview(opts)
            return

        # 2. Ids already assigned, placeholders, and names (one per cleaned spelling)
        existing_int_ids: list[int] = []
        values_by_id: dict[str, list[str]] = defaultdict(list)
        placeholders: list[str] = []
        raw_by_name: dict[str, list[str]] = defaultdict(list)
        first_spelling: dict[str, str] = {}
        for val in all_advisor_values:
            if _is_integer_id(val):
                existing_int_ids.append(int(val))
                values_by_id[str(val).strip()].append(val)
            elif people_names.name_key(val):
                name = clean_advisor_name(val)
                raw_by_name[first_spelling.setdefault(people_names.name_key(name), name)].append(
                    val
                )
            else:
                placeholders.append(val)

        if values_by_id:
            self._show(f"Found {len(values_by_id)} advisor id(s) already on students.")
        if placeholders:
            on_students = Student.objects.filter(advisor_id__in=placeholders).count()
            self._show(
                f"Skipped placeholder value(s) {sorted(placeholders)!r} on {on_students} "
                "student(s): not a name, so no advisor or account is made "
                "(the next scrape clears them).",
                self.style.WARNING,
            )

        # 2b. Whose name it is: a new advisor may already be here as a teacher.
        incoming = {name: self._incoming(name, values) for name, values in raw_by_name.items()}
        by_key = people_names.check(incoming.values(), people_names.ADVISOR)
        found = {name: by_key[people_names.name_key(name)] for name in raw_by_name}

        # 3. The numbered advisor rows: the name each carries, and the ids per name,
        #    in any spelling the list of people has for them
        ids_by_name: dict[str, set[str]] = defaultdict(set)
        for name in raw_by_name:
            ids_by_name[name].update(people_names.advisor_ids_named(name))
        name_by_row_id: dict[str, str] = {}
        person_by_row_id: dict[str, int | None] = {}
        lettered: dict[int, str] = {}  # "A002" is no number a student can hold
        for adv_id, full_name, person_id in AcademicAdvisor.objects.values_list(
            "advisor_id", "full_name", "person_id"
        ):
            if not _is_integer_id(adv_id):
                if person_id is not None:
                    lettered[person_id] = str(adv_id)
                continue
            name = clean_advisor_name(full_name)
            name_by_row_id[str(adv_id).strip()] = name
            person_by_row_id[str(adv_id).strip()] = person_id
            if name:
                ids_by_name[name].add(str(adv_id))
        for name in sorted(raw_by_name):
            people = {who.person_id for who in found[name].candidates}
            numbers = sorted(lettered[one] for one in people & lettered.keys())
            if numbers:
                self._show(
                    f"Skipped {name}: this advisor's number {numbers} is not made of digits "
                    "only, so no student can get it here.",
                    self.style.WARNING,
                )
                del raw_by_name[name]

        # 3b. What the superuser is asked about a new advisor. An asked name is nobody's yet.
        asked = {
            name: question
            for name in sorted(raw_by_name)
            if not ids_by_name[name] and (question := self._question(found[name])) is not None
        }
        self.questions = list(asked.values())

        # 3c. A person under two spellings is one advisor, by the first of them.
        spellings = {name: [name] for name in raw_by_name}
        name_of_person: dict[int, str] = {}

        def same_person(name: str, person_id: int | None) -> str | None:
            """Put ``name`` under the name its person already has in this run, if any."""
            first = name if person_id is None else name_of_person.setdefault(person_id, name)
            if first == name:
                return None
            raw_by_name[first] += raw_by_name.pop(name)
            spellings[first] += spellings.pop(name)
            ids_by_name[first] |= ids_by_name[name]
            return first

        for name in [name for name in raw_by_name if name not in asked]:
            same_person(name, found[name].person_id)

        ambiguous = sorted(name for name in raw_by_name if len(ids_by_name[name]) > 1)
        for name in ambiguous:
            self._show(
                f"Skipped {' = '.join(spellings[name])}: advisor rows "
                f"{sorted(ids_by_name[name])} share this name; merge them first.",
                self.style.WARNING,
            )
        arabic_names = sorted(name for name in raw_by_name if name not in ambiguous)
        if arabic_names:
            self._show(f"Found {len(arabic_names)} advisor names to process.\n")

        # 4. The next free id sits above every id a student, an advisor row or a
        #    user scope holds, so a new advisor never inherits a stale account.
        known_ids = existing_int_ids + [
            int(value)
            for value in [
                *AcademicAdvisor.objects.values_list("advisor_id", flat=True),
                *UserScope.objects.exclude(advisor_id="").values_list("advisor_id", flat=True),
            ]
            if _is_integer_id(value)
        ]
        next_id = max(known_ids, default=0) + 1
        joined = {
            name: "teacher" if who.teaches else "known"
            for name in arabic_names
            if name not in asked and not ids_by_name[name]
            for who in found[name].candidates
            if who.person_id == found[name].person_id
        }
        id_map: dict[str, str] = {}
        reused: set[str] = set()
        for name in arabic_names:
            if ids_by_name[name]:
                id_map[name] = next(iter(ids_by_name[name]))
                reused.add(name)
            else:
                id_map[name] = str(next_id)
                next_id += 1

        if reused:
            self._show(
                f"  Reusing {len(reused)} existing advisor IDs, "
                f"assigning {len(arabic_names) - len(reused)} new IDs."
            )

        # 5. One sign-in per advisor: an id that already has an account keeps it, also when
        #    somebody took the advisor role from it. The seed never gives that back.
        accounts = {name: _advisor_accounts(id_map[name]) for name in arabic_names}
        without_role = {
            name: _own_account(id_map[name], found[name].person_id)
            for name in reused
            if not accounts[name]
        }
        needs_account = [
            name for name in arabic_names if not accounts[name] and not without_role.get(name)
        ]

        # 6. Advisor ids that students already hold and no ADVISOR account holds:
        #    production after a student-delta publish, which creates advisor rows
        #    but never accounts (ADR-008). An id a name above settles is left to it.
        missing = self._missing_sign_ins(
            values_by_id,
            name_by_row_id,
            person_by_row_id,
            ids_by_name,
            settled={str(adv_id).strip() for adv_id in id_map.values()},
        )

        taken = _taken_usernames()
        username_map = _build_username_map(needs_account, taken)
        missing_usernames = {
            item.advisor_id: _free_username(item.full_name, taken) for item in missing
        }

        if not arabic_names and not missing:
            self.stdout.write(
                self.style.SUCCESS(
                    "Nothing to do. Every advisor who is not named above has an integer ID and "
                    "a sign-in."
                )
            )
            self._check_preview(opts)
            return

        # 7. Departments (every programme the advisor's students study) and counts
        dept_map = {name: _programmes([*raw_by_name[name], id_map[name]]) for name in arabic_names}
        student_counts = {
            name: Student.objects.filter(advisor_id__in=raw_by_name[name]).count()
            for name in arabic_names
        }

        # 8. Preview tables
        if arabic_names:
            self._show(
                f"\n{'#':>3}  {'ID':<6} {'Status':<8} {'Username':<30} {'Dept':<15} "
                f"{'Students':>8}  {'Full Name'}"
            )
            self._show("-" * 115)
            for idx, name in enumerate(arabic_names, 1):
                status = "reuse" if name in reused else joined.get(name, "NEW")
                if name in asked:
                    status = "ASK"
                account = username_map.get(name) or "keeps " + (
                    ", ".join(username for _user_id, username in accounts[name])
                    or f"{without_role[name]} (no advisor role)"
                )
                row_name = name_by_row_id.get(id_map[name], "")
                also = [one for one in (*spellings[name][1:], row_name) if one not in {name, ""}]
                self._show(
                    f"{idx:>3}  {id_map[name]:<6} {status:<8} {account:<30} "
                    f"{dept_map[name]:<15} {student_counts[name]:>8}  "
                    + " = ".join([name, *dict.fromkeys(also)])
                )
        if joined:
            self._show(
                f"\n{len(joined)} of them are already here (teacher or known): the same person "
                "gets the advisor number."
            )
        for one in self.questions:
            who = "; ".join(
                f"{have.name} (person {have.person_id}, "
                f"{'/'.join(sorted(have.sides)) or 'side unknown'})"
                for have in one.candidates
            )
            self._show(
                f"ASK: {one.name} - the name is already here ({one.why}): {who}. The same "
                "person? Without an answer this advisor is not made now.",
                self.style.WARNING,
            )
        if missing:
            self._show(f"\nAdvisor ids on students with no sign-in yet ({len(missing)}):")
            self._show(
                f"{'#':>3}  {'ID':<6} {'Username':<30} {'Dept':<15} {'Students':>8}  {'Full Name'}"
            )
            self._show("-" * 106)
            for idx, item in enumerate(missing, 1):
                self._show(
                    f"{idx:>3}  {item.advisor_id:<6} {missing_usernames[item.advisor_id]:<30} "
                    f"{item.departments:<15} {item.students:>8}  {item.full_name}"
                )

        new_accounts = len(needs_account) + len(missing) - len(self.questions)
        self._show(
            f"\nTotal: {len(arabic_names)} advisor name(s) to process "
            f"({sum(student_counts.values())} student(s) to renumber), "
            f"{len(missing)} advisor id(s) without a sign-in, {new_accounts} new account(s)"
            + (f", {len(self.questions)} question(s)" if self.questions else "")
            + "\n"
        )
        self.new_accounts = new_accounts
        self.preview_fingerprint = self._preview.hexdigest()
        self._check_preview(opts)

        if dry_run:
            self.stdout.write(self.style.WARNING("Dry run -- no changes made."))
            return

        # 8b. The answers. A question without one leaves its name on the students.
        answers = self._answers(opts)
        waiting = [name for name in asked if found[name].key not in answers]
        # 8c. The same person as another name of this run: one advisor for both. Somebody who
        #     signs in already goes on with that account.
        merged = []
        for name in asked:
            answer = answers.get(found[name].key, people_names.ANOTHER)
            if answer == people_names.ANOTHER:
                continue
            first = same_person(name, int(answer))
            if first is not None:
                merged.append(name)
                if first in id_map:
                    dept_map[first] = _programmes([*raw_by_name[first], id_map[first]])
                else:
                    self.stdout.write(
                        self.style.WARNING(
                            f"Skipped {name}: the same person as {first}, whose advisor rows are "
                            "to be merged first."
                        )
                    )
            elif enabled():
                accounts[name] = list(
                    User.objects.filter(person=int(answer)).values_list("pk", "username")
                )
        arabic_names = [name for name in arabic_names if name not in {*waiting, *merged}]
        needs_account = [
            name for name in needs_account if name in arabic_names and not accounts[name]
        ]
        if waiting:
            left = [spelling for name in waiting for spelling in spellings[name]]
            self.stdout.write(
                self.style.WARNING(
                    f"{len(left)} name(s) wait for an answer and stay on their students: "
                    + "; ".join(left)
                )
            )

        new_accounts = self.new_accounts = len(needs_account) + len(missing)

        # 9. The shared first password, only when an account is created. It is hashed once and
        #    here: a hash takes a while, and everybody who changes something waits below.
        secret = make_password(self._first_password(opts)) if new_accounts else ""

        # 10. Execute everything in a single transaction
        ensure_role_groups()
        advisor_group = Group.objects.get(name=ROLE_ADVISOR)
        created = 0
        kept = 0

        # Each new account is an audit row. The audit lock comes first and stays to the end:
        # taken again for every account, it would meet somebody who holds it and waits for
        # this transaction, and both would wait for ever.
        with audited_transaction():
            settled = people_names.settle(
                (incoming[spelling] for name in arabic_names for spelling in spellings[name]),
                people_names.ADVISOR,
                source=people_names.PORTAL,
                answers=answers,
            )
            if settled.open:
                raise StalePreviewError(
                    "The names changed after the preview. Preview it again. Nothing was changed."
                )

            # 10a. Delete old AcademicAdvisor records whose PK is a name
            #      (they are recreated with integer IDs below).
            name_keys = {raw for name in arabic_names for raw in (name, *raw_by_name[name])}
            legacy = AcademicAdvisor.objects.filter(advisor_id__in=name_keys)
            if legacy.exists():
                removed = legacy.count()
                legacy.delete()
                self.stdout.write(f"  Removed {removed} old name-key advisor records.")

            for name in arabic_names:
                adv_id = id_map[name]
                dept = dept_map[name]

                # 10b. Create/update AcademicAdvisor with integer ID as primary key;
                #      an existing row keeps the name and the e-mail an administrator gave it.
                email = (
                    AcademicAdvisor.objects.filter(advisor_id=adv_id)
                    .values_list("email", flat=True)
                    .first()
                )
                upsert_academic_advisor(
                    advisor_id=adv_id,
                    full_name=name_by_row_id.get(adv_id) or name,
                    email=email or f"advisor{adv_id}@placeholder.local",
                    department=dept,
                    person=settled.people[found[name].key],
                )

                # 10c. Replace the name with the integer ID on every student
                replaced = Student.objects.filter(advisor_id__in=raw_by_name[name]).update(
                    advisor_id=adv_id
                )
                if replaced:
                    self.stdout.write(f"  {name[:40]:<40} -> ID {adv_id} ({replaced} students)")

                # 10d. An advisor that already has an account keeps it. Only the account of
                #      an answer has to become this advisor's.
                if name not in needs_account:
                    for user_id, _username in accounts[name]:
                        if not enabled():
                            set_user_scope(user_id, advisor_id=adv_id, departments=dept)
                        elif name in asked:
                            self._make_advisor(user_id, adv_id)
                    kept += 1
                    continue

                self._create_account(username_map[name], secret, adv_id, dept, advisor_group)
                created += 1

            # 10e. A numbered advisor without a sign-in gets one; its row is left as is
            for item in missing:
                self._create_account(
                    missing_usernames[item.advisor_id],
                    secret,
                    item.advisor_id,
                    item.departments,
                    advisor_group,
                )
                created += 1

        renamed = (
            " All advisor names on students replaced with integer IDs." if arabic_names else ""
        )
        self.stdout.write(
            self.style.SUCCESS(
                f"\nDone: {created} advisor account(s) created (each must set its own "
                f"password at first sign-in), {kept} advisor(s) kept their existing account."
                f"{renamed}"
            )
        )

    @staticmethod
    def _incoming(name: str, values: list[str]) -> people_names.Incoming:
        """The name with what its students tell of the advisor: their side and programmes."""
        students = Student.objects.filter(advisor_id__in=values).values_list("section", "program")
        rows = list(students.distinct())
        return people_names.Incoming(
            name,
            frozenset(cohort_of_student_section(side) for side, _program in rows) - {""},
            frozenset(str(program or "").strip().upper() for _side, program in rows) - {""},
        )

    def _by_name(self, name: str, values: list[str]) -> int | None:
        """Whose an advisor row is that is older than the list of people."""
        found = people_names.check([self._incoming(name, values)], people_names.ADVISOR)
        return next((one.person_id for one in found.values()), None)

    @staticmethod
    def _question(one: people_names.Found) -> people_names.Found | None:
        """What the superuser is asked about this new advisor, if anything."""
        if one.status == people_names.QUESTION:
            return one
        signs_in = {who.person_id for who in one.candidates if who.signs_in}
        if enabled() and one.person_id in signs_in:
            # Their account would get students because of a name: somebody has to say so.
            return replace(one, status=people_names.QUESTION, why="account")
        return None

    @staticmethod
    def _make_advisor(user_id: int, advisor_id: str) -> None:
        """The account keeps its roles, and is this advisor's as well."""
        roles = writer.held_by(User.objects.get(pk=user_id))
        if all(one.role != Role.ADVISOR for one in roles):
            roles = (*roles, writer.RoleSpec(Role.ADVISOR, (), None))
        writer.set_roles(writer.SERVER, user_id, roles, advisor_id=advisor_id)

    def _answers(self, opts: dict[str, Any]) -> dict[str, str]:
        """The usable answers, by key: one of the people the question named, or another."""
        given = dict(opts.get("answers") or {})
        for name in opts.get("same") or []:
            key = people_names.name_key(name)
            people = [who for one in self.questions if one.key == key for who in one.candidates]
            if len(people) == 1:
                given[key] = str(people[0].person_id)
        for name in opts.get("another") or []:
            given[people_names.name_key(name)] = people_names.ANOTHER
        return {
            one.key: given[one.key]
            for one in self.questions
            if given.get(one.key)
            in {people_names.ANOTHER, *(str(who.person_id) for who in one.candidates)}
        }

    def _missing_sign_ins(
        self,
        values_by_id: dict[str, list[str]],
        name_by_row_id: dict[str, str],
        person_by_row_id: dict[str, int | None],
        ids_by_name: dict[str, set[str]],
        settled: set[str],
    ) -> list[_MissingSignIn]:
        """Numbered advisors that students hold and no ADVISOR account holds.

        An id no advisor row carries, a row without a usable name (blank or a
        placeholder) and a name two advisor rows share are reported, never guessed.
        """
        missing: list[_MissingSignIn] = []
        for advisor_id in sorted(values_by_id, key=lambda value: (len(value), value)):
            if advisor_id in settled or _advisor_accounts(advisor_id):
                continue
            values = values_by_id[advisor_id]
            students = Student.objects.filter(advisor_id__in=values).count()
            name = name_by_row_id.get(advisor_id)
            if name is None:
                reason = "no advisor row carries it"
            elif not name:
                reason = "its advisor row has no usable name"
            elif len(ids_by_name.get(name, ())) > 1:
                reason = (
                    f"advisor rows {sorted(ids_by_name[name])} share its name; merge them first"
                )
            elif own := _own_account(
                advisor_id, person_by_row_id[advisor_id] or self._by_name(name, values)
            ):
                reason = f"{own} is this person's account and has no advisor role"
            else:
                missing.append(_MissingSignIn(advisor_id, name, _programmes(values), students))
                continue
            self._show(
                f"Skipped advisor id {advisor_id} on {students} student(s): {reason}.",
                self.style.WARNING,
            )
        return missing

    def _show(self, text: str, style: Callable[[str], str] | None = None) -> None:
        """Print one line of the preview and fold its text into the preview's fingerprint."""
        self._preview.update(text.encode("utf-8") + b"\n")
        self.stdout.write(style(text) if style else text)

    def _check_preview(self, opts: dict[str, Any]) -> None:
        """Refuse a confirmed seed whose preview differs from the one the page showed."""
        expected = opts.get("expect_preview")
        if expected is not None and expected != self.preview_fingerprint:
            raise StalePreviewError(
                "The student or advisor data changed after the preview, so this is no longer "
                "the seed you previewed. Preview it again. Nothing was changed."
            )

    def _first_password(self, opts: dict[str, Any]) -> str:
        """The shared first password; a typed or given one must pass the password rules."""
        if opts.get("expect_preview") is not None:
            # The Seed Advisors button: the password typed twice on the page, or none.
            password = opts.get("password") or ""
            if not password:
                raise CommandError(
                    "Type the shared first password for the new advisor accounts. "
                    "Nothing was changed."
                )
        elif opts.get("ask_password"):
            password = _ask_password()
        else:
            password = opts.get("password") or os.getenv("SEED_ADVISOR_PASSWORD") or ""
        if not password:
            password = secrets.token_urlsafe(9)  # 12-char URL-safe random string
            self.stdout.write(
                self.style.WARNING(f"No password provided. Generated random password: {password}")
            )
            self.stdout.write(
                self.style.WARNING("Save this password now -- it will not be shown again.")
            )
            return password
        try:
            validate_password(password)
        except ValidationError as exc:
            raise CommandError(
                "The shared first password breaks the password rules: "
                + " ".join(exc.messages)
                + " Nothing was changed."
            ) from exc
        return password

    @staticmethod
    def _create_account(
        username: str, secret: str, advisor_id: str, departments: str, group: Group
    ) -> None:
        """One ADVISOR sign-in that must replace the shared first password."""
        if enabled():
            user_id = writer.create_account_with(writer.SERVER, username, secret)
            advisor = writer.RoleSpec(Role.ADVISOR, (), None)
            writer.set_roles(writer.SERVER, user_id, [advisor], advisor_id=advisor_id)
            return
        user = User.objects.create(username=username, password=secret)
        user.groups.add(group)
        set_user_scope(user.id, advisor_id=advisor_id, departments=departments)
        UserScope.objects.filter(user_id=user.id).update(password_change_required=True)
