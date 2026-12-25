"""PostgreSQL only: two people at once, and what the database does by itself.

SQLite has one writer at a time and no row locks, so nothing here can be shown on it.
The ``planner (PostgreSQL 16)`` CI job runs this file with ``REQUIRE_POSTGRES_TESTS=1``,
where a skip is a failure. Each interleaving is forced with events, not hoped for.
"""

from __future__ import annotations

import contextlib
import json
import os
import threading
from collections.abc import Callable

import pytest
from django.contrib.auth.models import User
from django.db import connection, connections, transaction
from django.test import Client
from django.urls import reverse

from core.models import (
    CourseInstructor,
    ExamRunArea,
    Instructor,
    ProgrammeRequirement,
    RoleArea,
    RoleAssignment,
)
from core.services.access import writer
from core.services.access.structure import ensure_structure
from core.services.access.write_guard import WriteGuard
from core.services.access.writer import RoleChangeRefused
from tests.access_kit import ACTOR, department, exam_run, person, role

pytestmark = pytest.mark.django_db(transaction=True)

WAIT = 15


@pytest.fixture(autouse=True)
def _postgresql_only(settings):
    settings.ACCESS_ROLES_ENABLED = True
    if connection.vendor == "postgresql":
        return
    if os.environ.get("REQUIRE_POSTGRES_TESTS") == "1":
        pytest.fail(f"PostgreSQL tests were required, but Django uses {connection.vendor!r}.")
    pytest.skip("Requires PostgreSQL row locks.")


def at_once(**work: Callable[[], object]) -> dict[str, object]:
    """Run each on a thread and a connection of its own; what each answered or raised."""
    outcomes: dict[str, object] = {}
    ready = threading.Barrier(len(work))

    def run(name: str, task: Callable[[], object]) -> None:
        try:
            connection.ensure_connection()
            ready.wait(WAIT)
            outcomes[name] = task()
        except BaseException as exc:  # noqa: BLE001 - the outcome is asserted by the test
            outcomes[name] = exc
        finally:
            connections["default"].close()

    threads = [
        threading.Thread(target=run, name=name, args=(name, task)) for name, task in work.items()
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(WAIT * 2)
        assert not thread.is_alive(), f"{thread.name} still waits"
    return outcomes


# ── Two superusers ───────────────────────────────────────────────


def test_two_superusers_removing_each_other_at_once_leave_one(monkeypatch):
    ensure_structure()
    first, second = (User.objects.create_user(name) for name in ("first", "second"))
    for one in (first, second):
        writer.set_roles(ACTOR, one.pk, [role("superuser")])
    assert User.objects.filter(is_superuser=True).count() == 0

    # Each is held between its change and the count of who is left until the other is as
    # far, or has waited its time: without one lock for both, both would count one.
    met, stays = threading.Barrier(2), writer._one_superuser_stays

    def after_both_changed(before):
        with contextlib.suppress(threading.BrokenBarrierError):
            met.wait(1.0)
        stays(before)

    monkeypatch.setattr(writer, "_one_superuser_stays", after_both_changed)
    # As from two programs, the site and a server command: in one program the audit
    # trail's own lock already lets only one through.
    monkeypatch.setattr(writer, "audited_transaction", transaction.atomic)
    outcomes = at_once(
        one=lambda: writer.set_roles(ACTOR, second.pk, []),
        two=lambda: writer.set_roles(ACTOR, first.pk, []),
    )
    refused = [found for found in outcomes.values() if isinstance(found, RoleChangeRefused)]
    assert len(refused) == 1, outcomes
    assert RoleAssignment.objects.filter(role="superuser", ended_at__isnull=True).count() == 1


# ── A save and the end of the role that allowed it ───────────────


@pytest.fixture
def head() -> User:
    ProgrammeRequirement.objects.create(
        program="IS", course_code="IS201", course_name="Data", programme_term=3, credit_hours=3
    )
    Instructor.objects.create(full_name="Dr Data", normalised_name="dr data", department="IS")
    return person("head.is", role("head", department("IS")))


def give_a_teacher(user: User) -> int:
    client = Client(raise_request_exception=False)
    client.force_login(user)
    body = {"program": "IS", "section": "M", "course_code": "IS201"}
    body["instructor_ids"] = [Instructor.objects.get().pk]
    return client.post(
        reverse("course_assignment_set"), json.dumps(body), content_type="application/json"
    ).status_code


def test_a_role_cannot_end_between_the_check_and_the_save(monkeypatch, head):
    """The save has asked and is about to write: the role change waits for it."""
    asked, order = threading.Event(), []
    decide = WriteGuard._decide

    def then_wait(self, using):
        decide(self, using)
        asked.set()
        order.append("asked")
        ended.wait(1.0)
        order.append("saved")

    ended = threading.Event()
    monkeypatch.setattr(WriteGuard, "_decide", then_wait)

    def end_the_role():
        assert asked.wait(WAIT)
        while True:
            try:
                writer.set_roles(ACTOR, head.pk, [])
                break
            except RoleChangeRefused as refused:
                assert refused.code == "BUSY"
        order.append("ended")
        ended.set()

    outcomes = at_once(save=lambda: give_a_teacher(head), end=end_the_role)
    assert outcomes == {"save": 200, "end": None}
    assert order == ["asked", "saved", "ended"]
    assert CourseInstructor.objects.count() == 1


def test_a_save_that_waited_for_the_end_of_the_role_saves_nothing(monkeypatch, head):
    """The role is being taken away, not yet for others to see: the save waits, then reads
    the roles as they are after it."""
    taken, waiting = threading.Event(), threading.Event()
    decide = WriteGuard._decide

    def announce(self, using):
        waiting.set()
        decide(self, using)

    monkeypatch.setattr(WriteGuard, "_decide", announce)

    def end_the_role():
        with transaction.atomic():
            writer.set_roles(ACTOR, head.pk, [])
            taken.set()
            assert waiting.wait(WAIT)
            # Long enough for the save to reach the lock this transaction holds.
            waiting.clear()
            waiting.wait(0.5)

    def save():
        assert taken.wait(WAIT)
        return give_a_teacher(head)

    assert at_once(end=end_the_role, save=save) == {"end": None, "save": 403}
    assert not CourseInstructor.objects.exists()


# ── An older version that does not know these tables ─────────────


def test_the_database_clears_what_an_older_version_does_not_know(head):
    """Its deletes name only its own tables; without a rule each would fail at commit."""
    run = exam_run("Final", ["IS"], ["M"])
    boss = person("boss", role("superuser"))
    given = writer.Actor(boss.pk, "boss", "SUPERUSER", "tests", "TEST")
    kept = person("kept")
    writer.set_roles(given, kept.pk, [role("head", department("CS"))])
    with transaction.atomic(), connection.cursor() as cursor:
        cursor.execute("DELETE FROM exam_timetable_runs WHERE id = %s", [run.pk])
        for user in (head, boss):
            for table in ("core_user_scope", "auth_user_groups"):
                cursor.execute(f"DELETE FROM {table} WHERE user_id = %s", [user.pk])  # noqa: S608
            cursor.execute("DELETE FROM auth_user WHERE id = %s", [user.pk])
    assert not ExamRunArea.objects.exists()
    assert list(RoleAssignment.objects.values_list("user_id", "granted_by_id")) == [(kept.pk, None)]
    assert RoleArea.objects.count() == 1
