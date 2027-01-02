"""PostgreSQL only: two people at once, and what the database does by itself.

SQLite has one writer at a time and no row locks, so nothing here can be shown on it.
The ``planner (PostgreSQL 16)`` CI job runs this file with ``REQUIRE_POSTGRES_TESTS=1``,
where a skip is a failure. Each interleaving is forced with events, not hoped for.
"""

from __future__ import annotations

import contextlib
import io
import json
import os
import threading
import time
from collections.abc import Callable

import pytest
from django.contrib.auth.models import User
from django.core.management import call_command
from django.db import connection, connections, transaction
from django.test import Client
from django.urls import reverse

from core.models import (
    AcademicAdvisor,
    CourseInstructor,
    ExamRunArea,
    Instructor,
    Person,
    ProgrammeRequirement,
    RoleArea,
    RoleAssignment,
    Student,
)
from core.services import audit, people_names, people_repair
from core.services.access import writer
from core.services.access.structure import ensure_structure
from core.services.access.write_guard import WriteGuard
from core.services.access.writer import RoleChangeRefused
from tests.access_kit import ACTOR, department, exam_run, person, role, student
from tests.teachers_support import edited_list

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


# ── One name from two screens ────────────────────────────────────


def test_two_savers_of_one_new_name_make_one_person(monkeypatch):
    # Each is held after it has read the list until the other is as far, or has waited its
    # time: without one lock for the list, both would read that nobody has the name.
    met, check = threading.Barrier(2), people_names.check

    def after_both_read(*args, **options):
        found = check(*args, **options)
        with contextlib.suppress(threading.BrokenBarrierError):
            met.wait(1.0)
        return found

    monkeypatch.setattr(people_names, "check", after_both_read)
    new = [people_names.Incoming("A New Name")]
    outcomes = at_once(
        page=lambda: people_names.settle(new, people_names.TEACHER, source="tests").made,
        seed=lambda: people_names.settle(new, people_names.ADVISOR, source="tests").made,
    )
    assert (set(outcomes.values()), Person.objects.count()) == ({0, 1}, 1), outcomes


# ── The seed of the advisors beside other work ───────────────────


@pytest.mark.parametrize("beside", ["an audit row", "a new account"])
def test_the_seed_and_work_beside_it_never_wait_for_each_other(monkeypatch, beside):
    """Until it commits the seed keeps the last audit row and the list of people, and every
    account needs the audit lock of the program. Whoever held that lock and waited for one of
    the two would never get it, and the seed would never go on."""
    boss = person("boss", role("superuser"))
    for number, name in enumerate(("First Advisor", "Second Advisor"), 1):
        student(number, advisor_id=name)
    client, url = Client(), reverse("person_create")
    client.force_login(boss)
    client.get(url)  # loads the site now: the other must be there within the second below
    one_made, create = threading.Event(), writer.create_account_with
    lock = audit._AUDIT_WRITE_LOCK

    def then_let_the_other_ask(*args):
        made = create(*args)
        if threading.current_thread().name == "seed" and not one_made.is_set():
            one_made.set()
            until = time.monotonic() + 1
            while time.monotonic() < until and lock.acquire(blocking=False):
                lock.release()  # nobody else has it yet
                time.sleep(0.02)
        return made

    monkeypatch.setattr(writer, "create_account_with", then_let_the_other_ask)

    def other() -> None:
        assert one_made.wait(WAIT)
        with connection.cursor() as cursor:
            cursor.execute("SET lock_timeout = '5s'")  # a fault is an error then, not a hang
        if beside == "an audit row":
            audit.record_audit_event(
                actor_username="", actor_role="", action="t", endpoint="t", method="T", status="ok"
            )
            return
        body = {"name": "Third Name", "username": "third", "first_password": "SharedFirst!48213"}
        answer = client.post(url, json.dumps(body), content_type="application/json")
        assert answer.json().get("ok") is True, answer.content

    seed = {"password": "SharedFirst!48213", "stdout": io.StringIO()}
    outcomes = at_once(seed=lambda: call_command("seed_advisors", **seed), other=other)
    assert outcomes == {"seed": None, "other": None}
    assert AcademicAdvisor.objects.count() == 2


def test_a_refused_rename_and_the_seed_never_wait_for_each_other(monkeypatch):
    """The refusal is an audit row. Whoever has the audit lock and then asks for the list of
    people, as the seed does, must not meet somebody who has the list and asks for that lock."""
    head = person("head.is", role("head", department("IS")))
    row = Instructor.objects.create(full_name="Dr C", normalised_name="dr c", department="CS")
    client, url = Client(), reverse("instructors_update")
    client.force_login(head)
    client.get(url)  # loads the site now
    has_audit, has_list, hold = threading.Event(), threading.Event(), people_names.hold_the_list

    def held() -> None:
        hold()
        if threading.current_thread().name == "rename":
            has_list.set()

    monkeypatch.setattr(people_names, "hold_the_list", held)

    def as_the_seed() -> None:
        with audit.audited_transaction():
            has_audit.set()
            has_list.wait(1.0)  # it never comes when the rename asks for the audit lock first
            with connection.cursor() as cursor:
                cursor.execute("SET LOCAL lock_timeout = '5s'")  # a fault is an error, not a hang
            people_names.hold_the_list()

    def rename() -> int:
        assert has_audit.wait(WAIT)
        body = json.dumps({"id": row.pk, "full_name": "Dr D"})
        return client.post(url, body, content_type="application/json").status_code

    assert at_once(seed=as_the_seed, rename=rename) == {"seed": None, "rename": 403}


# ── A repair of the list of people beside a save ─────────────────


@pytest.fixture
def two_entries() -> tuple[int, int]:
    """Two entries of one advisor, the second with a student."""
    ensure_structure()
    ids = []
    for number in ("7", "9"):
        entry = people_names.new_person(f"Advisor {number}", source="tests")
        AcademicAdvisor.objects.create(
            advisor_id=number, full_name=entry.name, email=f"{number}@x.test", person=entry
        )
        ids.append(entry.pk)
    student(1, advisor_id="9")
    return ids[0], ids[1]


def test_a_repair_lets_go_when_a_save_holds_what_it_needs(monkeypatch, two_entries):
    """The save holds a student and then waits for the audit trail. The repair holds that and
    waits for the student: if neither gave up, both would wait for ever."""
    seen = people_repair.same(ACTOR, *two_entries).seen
    holds, needs, join = threading.Event(), threading.Event(), people_repair._one_advisor

    def announce(*args):
        needs.set()
        return join(*args)

    monkeypatch.setattr(people_repair, "_one_advisor", announce)

    def save():
        with transaction.atomic():
            Student.objects.filter(pk=1).update(name="Saved")
            holds.set()
            assert needs.wait(WAIT)
            audit.record_audit_event(
                actor_username="other",
                actor_role="",
                action="tests.save",
                endpoint="",
                method="",
                status="ok",
            )

    def repair():
        assert holds.wait(WAIT)
        people_repair.same(ACTOR, *two_entries, seen=seen)

    assert at_once(save=save, repair=repair) == {"save": None, "repair": None}
    row = Student.objects.get(pk=1)
    assert (row.name, row.advisor_id) == ("Saved", "7")
    assert Person.objects.count() == 1


def test_a_repair_that_waited_long_enough_says_so_and_changed_nothing(monkeypatch, two_entries):
    monkeypatch.setattr(writer, "_PATIENCE_S", 0)
    seen = people_repair.same(ACTOR, *two_entries).seen
    holds, answered = threading.Event(), threading.Event()

    def save():
        with transaction.atomic():
            Student.objects.filter(pk=1).update(name="Saved")
            holds.set()
            assert answered.wait(WAIT)

    def repair():
        assert holds.wait(WAIT)
        try:
            people_repair.same(ACTOR, *two_entries, seen=seen)
        except RoleChangeRefused as refused:
            return refused.code
        finally:
            answered.set()

    assert at_once(save=save, repair=repair) == {"save": None, "repair": "BUSY"}
    assert (Person.objects.count(), Student.objects.get(pk=1).advisor_id) == (2, "9")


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
    teacher = [{"id": Instructor.objects.get().pk}]
    body = {"section": "M", "lists": [edited_list("IS", "IS201", teacher)]}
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
    Person.objects.create(name="A Name", user=head, created_from="tests")
    with transaction.atomic(), connection.cursor() as cursor:
        cursor.execute("DELETE FROM exam_timetable_runs WHERE id = %s", [run.pk])
        for user in (head, boss):
            for table in ("core_user_scope", "auth_user_groups"):
                cursor.execute(f"DELETE FROM {table} WHERE user_id = %s", [user.pk])  # noqa: S608
            cursor.execute("DELETE FROM auth_user WHERE id = %s", [user.pk])
    assert not ExamRunArea.objects.exists()
    assert list(RoleAssignment.objects.values_list("user_id", "granted_by_id")) == [(kept.pk, None)]
    assert RoleArea.objects.count() == 1
    assert Person.objects.get().user_id is None
