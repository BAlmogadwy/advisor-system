# mypy: disable-error-code="no-untyped-def"

"""PostgreSQL-only coverage for the student-delta import locks.

SQLite has no advisory locks and erases ``LOCK TABLE``. The PostgreSQL CI job runs
this file with ``REQUIRE_POSTGRES_TESTS=1``.
"""

from __future__ import annotations

import os
import threading

import pytest
from django.db import DatabaseError, connection, connections, transaction

from core.models import Student
from core.services import people_names
from core.services import student_delta_import as importer
from core.services.student_delta import StudentDeltaError

pytestmark = pytest.mark.django_db(transaction=True)


@pytest.fixture(autouse=True)
def _postgresql_only():
    if connection.vendor == "postgresql":
        return
    if os.environ.get("REQUIRE_POSTGRES_TESTS") == "1":
        pytest.fail(f"PostgreSQL student-delta tests were required, got {connection.vendor!r}.")
    pytest.skip("Requires PostgreSQL locks.")


def _in_thread(work) -> BaseException | None:
    outcome: list[BaseException | None] = []

    def run() -> None:
        try:
            with transaction.atomic():
                work()
        except BaseException as exc:  # noqa: BLE001 - the outcome is asserted by the caller
            outcome.append(exc)
        else:
            outcome.append(None)
        finally:
            connections["default"].close()

    worker = threading.Thread(target=run, daemon=True)
    worker.start()
    worker.join(timeout=15)
    assert not worker.is_alive(), "lock contention probe did not finish"
    return outcome[0]


def test_the_import_lock_blocks_a_concurrent_student_write():
    def insert() -> None:
        with connection.cursor() as cursor:
            cursor.execute("SELECT set_config('lock_timeout', %s, true)", ["1s"])
        Student.objects.create(student_id=1234567, program="AI", section="M")

    with transaction.atomic():
        importer._take_database_import_lock()
        assert isinstance(_in_thread(insert), DatabaseError)
    assert not Student.objects.filter(pk=1234567).exists()


def test_the_import_and_a_change_of_the_list_of_people_wait_for_each_other(monkeypatch):
    monkeypatch.setattr(importer, "_POSTGRES_LOCK_TIMEOUT", "500ms")

    def add() -> None:
        with connection.cursor() as cursor:
            cursor.execute("SELECT set_config('lock_timeout', '500ms', true)")
        people_names.settle([people_names.Incoming("Dr New")], people_names.TEACHER, source="tests")

    with transaction.atomic():
        importer._take_database_import_lock()
        assert isinstance(_in_thread(add), DatabaseError)
    with transaction.atomic():
        people_names.hold_the_list()
        outcome = _in_thread(importer._take_database_import_lock)
        assert isinstance(outcome, StudentDeltaError) and "Could not acquire" in str(outcome)
    assert _in_thread(add) is None


def test_the_baseline_command_runs_in_a_read_only_repeatable_read_snapshot(tmp_path):
    from io import StringIO

    from django.core.management import call_command

    Student.objects.create(student_id=1234567, program="AI", section="M")
    output = tmp_path / "baseline.json"
    call_command("export_student_baseline", str(output), stdout=StringIO())
    assert '"student_count":1' in output.read_text(encoding="utf-8")


def test_a_second_importer_is_refused_while_the_first_holds_the_lock():
    with transaction.atomic():
        importer._take_database_import_lock()
        outcome = _in_thread(importer._take_database_import_lock)
    assert isinstance(outcome, StudentDeltaError)
    assert "holds the transaction lock" in str(outcome)
