"""Auto-register advisors from scraped student data.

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

Placeholder values such as ``null`` are not names: they are reported and left
alone (the next scrape clears them). A name two advisor rows share is skipped
until those rows are merged.

New accounts share one first password and must set their own at first sign-in
(``UserScope.password_change_required``; owner 2026-12-03). Password resolution
order: --password, SEED_ADVISOR_PASSWORD, else a random token printed once. A
dry run writes nothing and neither generates nor prints a password.
"""

import io
import os
import secrets
import sys
from collections import defaultdict
from typing import Any

from django.contrib.auth.models import Group, User
from django.core.management.base import BaseCommand
from django.db import transaction

from core.models import AcademicAdvisor, Student, UserScope
from core.services.advisor_names import clean_advisor_name, is_numeric_advisor_id
from core.services.advisors import transliterate_arabic, upsert_academic_advisor
from core.services.rbac import (
    ROLE_ADVISOR,
    ensure_role_groups,
    set_user_scope,
)


def _is_integer_id(value: object) -> bool:
    """Return True if *value* is an already-assigned integer ID (plain ASCII digits)."""
    return is_numeric_advisor_id(str(value if value is not None else "").strip())


def _username_candidate(full_name: str) -> str:
    """First, second and last transliterated name parts (owner 2026-12-03)."""
    parts = transliterate_arabic(full_name).split()
    if len(parts) > 3:
        parts = [parts[0], parts[1], parts[-1]]
    return "_".join(parts) or "advisor"


def _build_username_map(advisor_names: list[str]) -> dict[str, str]:
    """Map each full name that needs an account to a username no account holds yet."""
    taken = {username.lower() for username in User.objects.values_list("username", flat=True)}
    username_map: dict[str, str] = {}
    for full_name in advisor_names:
        base = _username_candidate(full_name)
        candidate = base
        suffix = 2
        while candidate.lower() in taken:
            candidate = f"{base}_{suffix}"
            suffix += 1
        taken.add(candidate.lower())
        username_map[full_name] = candidate
    return username_map


def _advisor_accounts(advisor_id: str) -> list[tuple[int, str]]:
    """(user id, username) of every ADVISOR account scoped to *advisor_id*."""
    return list(
        UserScope.objects.filter(advisor_id=advisor_id, user__groups__name=ROLE_ADVISOR)
        .order_by("user_id")
        .values_list("user_id", "user__username")
        .distinct()
    )


class Command(BaseCommand):
    help = "Auto-register advisors from scraped student data"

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

        # 1. Every distinct advisor value on a student
        all_advisor_values = list(
            Student.objects.exclude(advisor_id="")
            .values_list("advisor_id", flat=True)
            .distinct()
            .order_by("advisor_id")
        )

        if not all_advisor_values:
            self.stdout.write(self.style.WARNING("No advisors found in student data."))
            return

        # 2. Ids already assigned, placeholders, and names (one per cleaned spelling)
        existing_int_ids: list[int] = []
        placeholders: list[str] = []
        raw_by_name: dict[str, list[str]] = defaultdict(list)
        for val in all_advisor_values:
            if _is_integer_id(val):
                existing_int_ids.append(int(val))
            elif clean_advisor_name(val):
                raw_by_name[clean_advisor_name(val)].append(val)
            else:
                placeholders.append(val)

        if existing_int_ids:
            self.stdout.write(
                f"Found {len(existing_int_ids)} advisors already using integer IDs (skipped)."
            )
        if placeholders:
            on_students = Student.objects.filter(advisor_id__in=placeholders).count()
            self.stdout.write(
                self.style.WARNING(
                    f"Skipped placeholder value(s) {sorted(placeholders)!r} on {on_students} "
                    "student(s): not a name, so no advisor or account is made "
                    "(the next scrape clears them)."
                )
            )

        # 3. Reuse the id of the one advisor row that already carries a name
        ids_by_name: dict[str, set[str]] = defaultdict(set)
        for adv_id, full_name in AcademicAdvisor.objects.values_list("advisor_id", "full_name"):
            name = clean_advisor_name(full_name)
            if name and _is_integer_id(adv_id):
                ids_by_name[name].add(str(adv_id))
        ambiguous = sorted(name for name in raw_by_name if len(ids_by_name.get(name, ())) > 1)
        for name in ambiguous:
            self.stdout.write(
                self.style.WARNING(
                    f"Skipped {name}: advisor rows {sorted(ids_by_name[name])} share this name; "
                    "merge them first."
                )
            )
        arabic_names = sorted(name for name in raw_by_name if name not in ambiguous)

        if not arabic_names:
            self.stdout.write(
                self.style.SUCCESS("All advisors already have integer IDs. Nothing to do.")
            )
            return

        self.stdout.write(f"Found {len(arabic_names)} advisor names to process.\n")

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
        id_map: dict[str, str] = {}
        reused: set[str] = set()
        for name in arabic_names:
            if ids_by_name.get(name):
                id_map[name] = next(iter(ids_by_name[name]))
                reused.add(name)
            else:
                id_map[name] = str(next_id)
                next_id += 1

        if reused:
            self.stdout.write(
                f"  Reusing {len(reused)} existing advisor IDs, "
                f"assigning {len(arabic_names) - len(reused)} new IDs."
            )

        # 5. One sign-in per advisor: an id that already has an account keeps it
        accounts = {name: _advisor_accounts(id_map[name]) for name in arabic_names}
        needs_account = [name for name in arabic_names if not accounts[name]]
        username_map = _build_username_map(needs_account)

        # 6. Departments (every programme the advisor's students study) and counts
        dept_map: dict[str, str] = {}
        student_counts: dict[str, int] = {}
        for name in arabic_names:
            programs = (
                Student.objects.filter(advisor_id__in=[*raw_by_name[name], id_map[name]])
                .exclude(program="")
                .values_list("program", flat=True)
                .distinct()
            )
            dept_map[name] = ";".join(sorted(p for p in programs if p is not None))
            student_counts[name] = Student.objects.filter(advisor_id__in=raw_by_name[name]).count()

        # 7. Preview table
        self.stdout.write(
            f"\n{'#':>3}  {'ID':<6} {'Status':<8} {'Username':<30} {'Dept':<15} "
            f"{'Students':>8}  {'Full Name'}"
        )
        self.stdout.write("-" * 115)

        for idx, name in enumerate(arabic_names, 1):
            status = "reuse" if name in reused else "NEW"
            account = username_map.get(name) or "keeps " + ", ".join(
                username for _user_id, username in accounts[name]
            )
            self.stdout.write(
                f"{idx:>3}  {id_map[name]:<6} {status:<8} {account:<30} "
                f"{dept_map[name]:<15} {student_counts[name]:>8}  {name}"
            )

        total_students = sum(student_counts.values())
        self.stdout.write(
            f"\nTotal: {len(arabic_names)} advisors to process "
            f"({len(needs_account)} new account(s)), {total_students} students\n"
        )

        if dry_run:
            self.stdout.write(self.style.WARNING("Dry run -- no changes made."))
            return

        # 8. Resolve the shared first password: CLI flag > env var > random
        password = opts.get("password") or os.getenv("SEED_ADVISOR_PASSWORD") or None
        if needs_account and not password:
            password = secrets.token_urlsafe(9)  # 12-char URL-safe random string
            self.stdout.write(
                self.style.WARNING(f"No password provided. Generated random password: {password}")
            )
            self.stdout.write(
                self.style.WARNING("Save this password now -- it will not be shown again.")
            )

        # 9. Execute everything in a single transaction
        ensure_role_groups()
        advisor_group = Group.objects.get(name=ROLE_ADVISOR)
        created = 0
        kept = 0

        with transaction.atomic():
            # 9a. Delete old AcademicAdvisor records whose PK is a name
            #     (they are recreated with integer IDs below).
            name_keys = {raw for name in arabic_names for raw in (name, *raw_by_name[name])}
            legacy = AcademicAdvisor.objects.filter(advisor_id__in=name_keys)
            if legacy.exists():
                removed = legacy.count()
                legacy.delete()
                self.stdout.write(f"  Removed {removed} old name-key advisor records.")

            for name in arabic_names:
                adv_id = id_map[name]
                dept = dept_map[name]

                # 9b. Create/update AcademicAdvisor with integer ID as primary key;
                #     an existing row keeps the e-mail an administrator gave it.
                email = (
                    AcademicAdvisor.objects.filter(advisor_id=adv_id)
                    .values_list("email", flat=True)
                    .first()
                )
                upsert_academic_advisor(
                    advisor_id=adv_id,
                    full_name=name,
                    email=email or f"advisor{adv_id}@placeholder.local",
                    department=dept,
                )

                # 9c. Replace the name with the integer ID on every student
                replaced = Student.objects.filter(advisor_id__in=raw_by_name[name]).update(
                    advisor_id=adv_id
                )
                if replaced:
                    self.stdout.write(f"  {name[:40]:<40} -> ID {adv_id} ({replaced} students)")

                # 9d. An advisor that already has an account keeps it
                if accounts[name]:
                    for user_id, _username in accounts[name]:
                        set_user_scope(user_id, advisor_id=adv_id, departments=dept)
                    kept += 1
                    continue

                user = User.objects.create_user(
                    username=username_map[name],
                    password=password,
                )
                user.groups.add(advisor_group)
                set_user_scope(user.id, advisor_id=adv_id, departments=dept)
                UserScope.objects.filter(user_id=user.id).update(password_change_required=True)
                created += 1

        self.stdout.write(
            self.style.SUCCESS(
                f"\nDone: {created} advisor account(s) created (each must set its own "
                f"password at first sign-in), {kept} advisor(s) kept their existing account. "
                "All advisor names on students replaced with integer IDs."
            )
        )
