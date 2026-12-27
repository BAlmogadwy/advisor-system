# mypy: disable-error-code="no-untyped-def,index"

"""PostgreSQL-only coverage for timetable-delta row locking.

SQLite erases ``select_for_update()``, so it cannot detect either PostgreSQL's
``FOR UPDATE``/``DISTINCT`` incompatibility, a lock over a joined table, or a missing
touched-student lock. The narrow PostgreSQL CI job runs this file with
``REQUIRE_POSTGRES_TESTS=1``.
"""

from __future__ import annotations

import os
import threading
from collections.abc import Callable
from io import StringIO

import pytest
from django.core.management import call_command
from django.db import DatabaseError, connection, connections, transaction
from django.test.utils import CaptureQueriesContext

from core.management.commands import export_timetable_baseline
from core.models import Student, StudentTermSection, TermSection
from core.services import timetable_delta_import as importer
from core.services.real_sections import Term
from core.services.timetable_baseline import build_timetable_baseline, load_timetable_baseline
from tests.section_terms import offer_again
from tests.timetable_sites import (
    FIRST,
    SECOND,
    file_for,
    for_programmes,
    in_state,
    leave,
    register,
    rows_of,
    section,
    student,
)

pytestmark = pytest.mark.django_db(transaction=True)


def _require_postgresql() -> None:
    if connection.vendor == "postgresql":
        return
    if os.environ.get("REQUIRE_POSTGRES_TESTS") == "1":
        pytest.fail(
            "PostgreSQL timetable-delta tests were required, but Django is using "
            f"{connection.vendor!r}."
        )
    pytest.skip("Requires PostgreSQL row-lock semantics.")


@pytest.fixture(autouse=True)
def _postgresql_only():
    _require_postgresql()


def _meanwhile(work: Callable[[], object]) -> BaseException | None:
    """What another connection gets that does this now: an error, or None if it may."""
    outcome: list[BaseException | None] = []

    def run() -> None:
        try:
            with transaction.atomic():
                with connection.cursor() as cursor:
                    cursor.execute("SELECT set_config('lock_timeout', %s, true)", ["1s"])
                work()
        except BaseException as exc:  # noqa: BLE001 - the database outcome is asserted by the test
            outcome.append(exc)
        else:
            outcome.append(None)
        finally:
            connections["default"].close()

    worker = threading.Thread(target=run, daemon=True)
    worker.start()
    worker.join(timeout=15)
    assert not worker.is_alive(), "the contention probe did not finish"
    return outcome[0]


def _wants(rows) -> Callable[[], object]:
    return lambda: list(rows.select_for_update(nowait=True))


def test_lock_path_dedupes_linked_students_and_locks_zero_base_touched_student():
    """State B: the rows of the file's term are locked, those of the other one are not."""
    in_state("B")
    linked_student, zero_base_student, elsewhere = student(9901), student(9999), student(9902)
    here = section(SECOND, "AI 901", "M1"), section(SECOND, "AI 902", "M2")
    register(linked_student, *here)
    there = section(FIRST, "AI 901", "M1")
    register(elsewhere, there)

    with transaction.atomic():
        importer._take_database_import_lock()
        # This call itself regresses the former SELECT DISTINCT ... FOR UPDATE
        # syntax failure caused by trying to deduplicate linked student IDs in SQL.
        with CaptureQueriesContext(connection) as captured:
            importer._lock_current_timetable_state(SECOND, [zero_base_student.student_id])
        locked = _wants(Student.objects.filter(pk=zero_base_student.pk))
        assert isinstance(_meanwhile(locked), DatabaseError)
        for rows in (
            Student.objects.filter(pk=linked_student.pk),
            TermSection.objects.filter(pk=here[0].pk),
            StudentTermSection.objects.filter(term_section=here[1]),
        ):
            assert isinstance(_meanwhile(_wants(rows)), DatabaseError)
        for rows in (
            Student.objects.filter(pk=elsewhere.pk),
            TermSection.objects.filter(pk=there.pk),
            StudentTermSection.objects.filter(term_section=there),
        ):
            assert _meanwhile(_wants(rows)) is None
        phantom = _meanwhile(lambda: student(9998))
        assert isinstance(phantom, DatabaseError)

    # The link is asked for with its section beside it, and the lock is on the link alone.
    links = [one["sql"] for one in captured if 'FROM "student_term_sections"' in one["sql"]]
    assert [one.partition(" FOR UPDATE")[2] for one in links] == [' OF "student_term_sections"']


@pytest.mark.parametrize(("state", "term"), [("A", FIRST), ("B", SECOND), ("C", SECOND)])
def test_a_term_goes_online_and_the_other_one_is_left_alone(tmp_path, state, term):
    in_state(state)
    new, less, stays = student(700001, "IS"), student(700002), student(700003, "DS")
    known = section(term, "AI 101", "M1", "SUN 09:00 10:00")
    old = section(term, "AI 199", "M1", "WED 09:00 10:00")
    for_programmes(known, "observed", "AI", "DS")
    register(less, known, old)
    register(stays, known)
    if state != "A":
        offer_again(*(FIRST if term == SECOND else SECOND))
    other = rows_of(FIRST if term == SECOND else SECOND)

    def local_copy() -> None:
        known.meetings.update(room="R1")
        known.program_links.all().delete()
        for_programmes(known, "import", "AI", "CS")
        unknown = section(term, "AI 102", "M1", "MON 09:00 10:00 R2")
        for_programmes(unknown, "import", "AI")
        leave(less, known, old)
        register(new, known, unknown)

    file = file_for(tmp_path, term, local_copy)
    applied = file.apply()

    assert applied["mode"] == "applied"
    operations = applied["operations"]
    assert operations["students_replaced"] == 2
    assert operations["students_left_with_none"] == 1
    assert (operations["programs_added"], operations["programs_updated"]) == (2, 1)
    assert file.dry_run()["mode"] == "already_applied"
    assert dict(known.program_links.values_list("program", "assignment_source")) == {
        "AI": "import",
        "CS": "import",
        "DS": "observed",
        "IS": "observed",
    }
    assert rows_of(FIRST if term == SECOND else SECOND) == other


def test_a_baseline_is_one_view_in_which_nothing_is_written(tmp_path, monkeypatch):
    """State B. The site goes on working while the baseline is read."""
    in_state("B")
    register(student(700001), section(SECOND, "AI 101", "M1"))

    def build(term: Term, *, exported_at_utc: str) -> dict:
        first = build_timetable_baseline(term, exported_at_utc=exported_at_utc)
        assert _meanwhile(lambda: section(SECOND, "AI 102", "M1")) is None
        assert build_timetable_baseline(term, exported_at_utc=exported_at_utc) == first
        with pytest.raises(DatabaseError, match="read-only transaction"):
            student(700002)
        return first

    monkeypatch.setattr(export_timetable_baseline, "build_timetable_baseline", build)
    output = tmp_path / "baseline.json"
    call_command(
        "export_timetable_baseline", year="1448", term="2", output=str(output), stdout=StringIO()
    )
    assert len(load_timetable_baseline(output).state["sections"]) == 1
    assert TermSection.objects.count() == 2
