"""Two people save the same limit at the same moment, on PostgreSQL.

Each has read what the other is about to change, and they are in two processes of the server,
which do not share the lock that orders the audit log inside one. The second save waits for the
first and is refused: it would write over a limit that its owner never saw. That holds as well
when there is no limit yet, so that neither of them has a row to hold on to.
"""

from __future__ import annotations

import os
import time
from concurrent.futures import ThreadPoolExecutor

import pytest
from django.db import connection, connections, transaction

from core.models import AuditLog, ProgrammeRequirement
from core.services.section_limits import (
    AUDIT_ACTION,
    SOURCE_SECTION_PLANNING,
    LimitSaveContext,
    _write,
    save_limits,
)
from tests.section_limits_support import limits_on_file, of_men, save_limit

pytestmark = pytest.mark.django_db(transaction=True)

SECOND = LimitSaveContext(
    actor_username="second",
    actor_role="GENERAL_ADVISOR",
    endpoint="/ops/section-planning/limits/",
    method="POST",
    source=SOURCE_SECTION_PLANNING,
)


@pytest.fixture(autouse=True)
def postgres():
    if connection.vendor != "postgresql":
        if os.environ.get("REQUIRE_POSTGRES_TESTS") == "1":
            pytest.fail("PostgreSQL tests of two saves at once were required")
        pytest.skip("Requires PostgreSQL locking semantics")


def _save(limit: int | None, **more):
    try:
        body = {"programs": ["AI"], "changes": [of_men("CS211", limit)], **more}
        return save_limits(body, SECOND)
    finally:
        connections.close_all()


def _somebody_waits_for_us() -> bool:
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT count(*) FROM pg_locks"
            " WHERE NOT granted AND transactionid = pg_current_xact_id()::xid"
        )
        return bool(cursor.fetchone()[0])


@pytest.mark.parametrize(
    ("saved", "first", "second"),
    [(None, 28, 35), (30, 28, 35), (30, None, 35), (30, 28, None)],
    ids=["a first limit", "another number", "one that is taken away", "a removal"],
)
def test_the_second_save_waits_for_the_first_and_is_refused(saved, first, second) -> None:
    ProgrammeRequirement.objects.create(program="AI", course_code="CS211", credit_hours=3)
    save_limit("AI", "CS211", saved)
    women = {("AI", "CS211", "F"): saved} if saved else {}
    with ThreadPoolExecutor(max_workers=1) as pool:
        seen = pool.submit(_save, second, dry_run=True).result(timeout=10)
        assert [(c["old"], c["new"]) for c in seen.body["changes"]] == [(saved, second)]
        with transaction.atomic():
            assert _write("AI", "CS211", "M", saved, first)
            later = pool.submit(
                _save, second, dry_run=False, preview_token=seen.body["preview_token"]
            )
            for _ in range(200):
                if waits := _somebody_waits_for_us():
                    break
                time.sleep(0.05)
            assert waits, "the second save did not wait for the first"
        answer = later.result(timeout=10)

    assert (answer.status, answer.body["code"]) == (409, "limit_changed")
    assert limits_on_file() == women | ({("AI", "CS211", "M"): first} if first else {})
    assert not AuditLog.objects.filter(action=AUDIT_ACTION).exists(), "nothing was saved"
