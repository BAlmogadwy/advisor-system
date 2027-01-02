"""Two people name the teachers of one course at the same moment, on PostgreSQL.

They are in two processes of the server, which do not share the lock that orders the audit log
inside one. The second save waits for the first and is refused: otherwise the course would have
the teachers of both. That holds as well when nobody teaches the course yet, so that there is no
row for either of them to hold on to.
"""

from __future__ import annotations

import os
import threading
import time
from concurrent.futures import Future, ThreadPoolExecutor

import pytest
from django.db import connection, connections

from core.models import Instructor
from core.services import audit
from core.services.course_teachers import (
    ListKey,
    TeacherList,
    TeacherListsChanged,
    list_version,
    save_teacher_lists,
)
from tests.teachers_support import name_teachers, teachers_now

pytestmark = pytest.mark.django_db(transaction=True)


@pytest.fixture(autouse=True)
def postgres():
    if connection.vendor != "postgresql":
        if os.environ.get("REQUIRE_POSTGRES_TESTS") == "1":
            pytest.fail("PostgreSQL tests of two saves at once were required")
        pytest.skip("Requires PostgreSQL locking semantics")


class LockOfItsOwn(threading.local):
    """The audit log's lock as two processes have it: each its own."""

    def __init__(self) -> None:
        self.lock = threading.RLock()

    def __enter__(self) -> bool:
        return self.lock.__enter__()

    def __exit__(self, *how) -> None:
        self.lock.__exit__(*how)


def _somebody_waits() -> bool:
    with connection.cursor() as cursor:
        cursor.execute("SELECT count(*) FROM pg_locks WHERE locktype = 'advisory' AND NOT granted")
        return bool(cursor.fetchone()[0])


@pytest.mark.parametrize("before", [[], ["A"]], ids=["nobody yet", "somebody"])
def test_the_second_save_waits_for_the_first_and_is_refused(monkeypatch, before) -> None:
    a, b, c = (
        Instructor.objects.create(full_name=f"Dr {one}", normalised_name=f"dr {one}").pk
        for one in "ABC"
    )
    name_teachers("AI", "AI301", "M", [a] if before else [])
    monkeypatch.setattr(audit, "_AUDIT_WRITE_LOCK", LockOfItsOwn())
    seen = list_version(teachers_now("AI", "AI301"))
    later: list[Future[None]] = []

    def second() -> None:
        try:
            wanted = TeacherList(ListKey("AI301"), ((c, None),), seen)
            save_teacher_lists("M", [wanted], record=lambda *_: None)
        finally:
            connections.close_all()

    def meanwhile(*_changed: object) -> None:
        """The first has written its rows, and has not ended yet."""
        later.append(pool.submit(second))
        for _ in range(200):
            if _somebody_waits():
                return
            time.sleep(0.05)
        pytest.fail("the second save did not wait for the first")

    with ThreadPoolExecutor(max_workers=1) as pool:
        wanted = TeacherList(ListKey("AI301"), ((b, None),), seen)
        save_teacher_lists("M", [wanted], record=meanwhile)
        with pytest.raises(TeacherListsChanged) as refused:
            later[0].result(timeout=10)

    assert teachers_now("AI", "AI301") == ((b, None),)
    (theirs,) = refused.value.lists
    assert [one["id"] for one in theirs["instructors"]] == [b]
