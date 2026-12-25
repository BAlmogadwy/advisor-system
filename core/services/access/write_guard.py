"""Removal wins over running work: a change is decided again where it is saved.

A request can wait on a lock, and a job can run for minutes, while the person's role
is taken away. So before the first write of every transaction the account's row is
locked, its roles are read again, and the thing's present contents are checked again.
A role change takes the same lock first (``writer``), so either it waits for the save
or the save sees it.

Lock order: the timetable or run the page works on, then the account and the
department structure (shared), then the audit log. ``writer`` takes the account's lock
exclusively and never a timetable's.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from typing import Any

from django.contrib.auth import get_user_model
from django.db import connections, transaction

from core.models import AccessLock, UserScope
from core.services.access.resolver import NOBODY, Access, resolve
from core.services.access.targets import Place

#: ``INSERT INTO "table"``, ``UPDATE "table"``, ``DELETE FROM "table"`` and the rest.
_CHANGE = re.compile(
    r"^\s*(?:/\*.*?\*/\s*)?(?:"
    r"INSERT\s+(?:OR\s+\w+\s+)?INTO|UPDATE|DELETE\s+FROM|TRUNCATE(?:\s+TABLE)?|MERGE\s+INTO|COPY"
    r"|(WITH)\b)\s*\"?([A-Za-z0-9_.]*)",
    re.IGNORECASE | re.DOTALL,
)
_CHANGE_INSIDE = re.compile(r"\b(?:INSERT\s+INTO|UPDATE|DELETE\s+FROM)\b", re.IGNORECASE)
#: Written by the sign-in, the audit log and the start-up of the role groups: never a
#: department's work, and the audit log is locked after the account (see above).
_FREE_TABLES = frozenset({"core_audit_log", "django_session", "auth_group", "django_admin_log"})


#: Kept with a job whose result was thrown away.
REVOKED = (
    "The person who started this no longer has a role for it, so nothing was changed. "
    "لم يعد لدى من بدأ هذه العملية دور يسمح بها، فلم يتغير شيء."
)


class AccessRevoked(Exception):
    """The person may not make this change any more; its transaction rolls back."""


def lock_account(user_id: int, *, using: str = "default") -> None:
    """Hold the account's roles and the department structure as they are, until commit."""
    connection = connections[using]
    share = " FOR SHARE" if connection.vendor == "postgresql" else ""
    # Both table names are ours; the values are parameters.
    scope, locks = UserScope._meta.db_table, AccessLock._meta.db_table
    with connection.cursor() as cursor:
        cursor.execute(f"SELECT 1 FROM {scope} WHERE user_id = %s{share}", [user_id])  # noqa: S608  # nosec B608
        cursor.fetchall()
        cursor.execute(f"SELECT 1 FROM {locks} WHERE key = %s{share}", [AccessLock.STRUCTURE])  # noqa: S608  # nosec B608
        cursor.fetchall()


def access_now(user_id: int | None) -> Access:
    """The account's roles as they are saved now, never an earlier answer."""
    if user_id is None:
        return NOBODY
    user = get_user_model().objects.filter(pk=user_id).first()
    return resolve(user) if user is not None else NOBODY


def confirm(user_id: int | None, ability: str, find: Callable[[], Place]) -> None:
    """For a job, inside the transaction that saves its result: may the person who
    started it still make this change? Raises ``AccessRevoked``."""
    if user_id is not None:
        lock_account(user_id)
    if not access_now(user_id).covers(ability, find().pairs):
        raise AccessRevoked


Check = Callable[[Access], bool]


class WriteGuard:
    """The database wrapper of one changing request."""

    def __init__(self) -> None:
        self.user_id: int | None = None
        #: Off for a request that needs no ability (sign-in, own profile).
        self.active = False
        self.checks: list[Check] = []
        self.refused = False
        self._checking = False
        self._checked: Any = None
        #: Left with the transaction that was checked; the database forgets it when that
        #: ends, and when the part that took the locks is rolled back.
        self._mark: Callable[[], None] = lambda: None

    def __call__(
        self, execute: Callable[..., Any], sql: Any, params: Any, many: bool, context: dict
    ) -> Any:
        if not self.active or self._checking or not self._is_change(str(sql)):
            return execute(sql, params, many, context)
        connection = context["connection"]
        outer = next(
            (block for block in connection.atomic_blocks if not block._from_testcase), None
        )
        if outer is None:
            if connection.vendor == "sqlite":
                # One writer at a time and no row locks. A transaction opened here could
                # not be closed before the caller has read an INSERT's returned row.
                self._decide(connection.alias)
                return execute(sql, params, many, context)
            with transaction.atomic(using=connection.alias):
                self._decide(connection.alias)
                return execute(sql, params, many, context)
        if not self._is_checked(connection, outer):
            self._decide(connection.alias)
            self._remember(connection, outer)
        return execute(sql, params, many, context)

    # Which transaction this is. Not the ``Atomic`` object: ``@transaction.atomic`` on a
    # function uses one object again for every call.

    def _is_checked(self, connection: Any, outer: Any) -> bool:
        if outer is connection.atomic_blocks[0]:
            return any(hook is self._mark for _, hook, _ in connection.run_on_commit)
        return bool(self._savepoint(connection, outer) == self._checked)

    def _remember(self, connection: Any, outer: Any) -> None:
        if outer is connection.atomic_blocks[0]:
            transaction.on_commit(self._mark, using=connection.alias, robust=True)
        else:
            self._checked = self._savepoint(connection, outer)

    @staticmethod
    def _savepoint(connection: Any, outer: Any) -> Any:
        """Inside a test's own transaction the page's one is a savepoint, with a name of
        its own each time."""
        place = next(i for i, block in enumerate(connection.atomic_blocks) if block is outer)
        return connection.savepoint_ids[place - 1] or outer

    @staticmethod
    def _is_change(sql: str) -> bool:
        found = _CHANGE.match(sql)
        if found is None:
            return False
        if found.group(1):
            return bool(_CHANGE_INSIDE.search(sql))
        return found.group(2).lower() not in _FREE_TABLES

    def _decide(self, using: str) -> None:
        self._checking = True
        try:
            allowed = False
            if self.user_id is not None and self.checks:
                lock_account(self.user_id, using=using)
                access = access_now(self.user_id)
                allowed = all(check(access) for check in self.checks)
        finally:
            self._checking = False
        if not allowed:
            self.refused = True
            raise AccessRevoked
