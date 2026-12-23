"""A real planner child process against PostgreSQL.

The test holds a lock on the rooms table, which stops the child in the middle of
its solve until the test lets it go.
"""

from __future__ import annotations

import os
import subprocess
import sys
import threading
import time
from types import SimpleNamespace
from urllib.parse import quote

import pytest
from django.db import connection, connections, transaction

from core.models import PlannerJob, SectionPlacement, TermSectionMeeting
from core.services import planner_job_runner as runner
from tests.test_timetable_seeded_classic import _symmetric_scenario

pytestmark = pytest.mark.django_db(transaction=True)

# A hang guard, not a speed bound.
_GIVE_UP_SECONDS = 180


@pytest.fixture
def web(monkeypatch):
    """This process as the web process: it starts real children and never solves."""
    if connection.vendor != "postgresql":
        if os.environ.get("REQUIRE_POSTGRES_TESTS") == "1":
            pytest.fail("PostgreSQL was required")
        pytest.skip("Requires separate PostgreSQL sessions")
    db = connection.settings_dict
    # The child reads DATABASE_URL, so point it at the test database.
    monkeypatch.setenv(
        "DATABASE_URL",
        f"postgresql://{quote(db['USER'], safe='')}:{quote(db['PASSWORD'], safe='')}"
        f"@{db['HOST']}:{db['PORT'] or 5432}/{db['NAME']}",
    )
    state = SimpleNamespace(children=[], refused=[], solved_here=[], threads=[])

    def start(*args, **kwargs):
        # A job gets one process. This sees only what this process starts: a child is
        # kept from starting another by the environment it is given.
        if state.children:
            state.refused.append(args)
            raise AssertionError("a second child was started")
        state.children.append(subprocess.Popen(*args, **kwargs))
        return state.children[-1]

    def never(*args, **kwargs):
        state.solved_here.append(args)
        raise AssertionError("the web process must not solve")

    monkeypatch.setattr(
        runner, "subprocess", SimpleNamespace(Popen=start, DEVNULL=subprocess.DEVNULL)
    )
    monkeypatch.setattr(runner, "_execute_engine", never)
    monkeypatch.setattr(runner, "_worker_lease", never)
    yield state
    for child in state.children:
        _kill(child)
    for thread in state.threads:
        thread.join(_GIVE_UP_SECONDS)
        assert not thread.is_alive()
    assert state.solved_here == []
    assert state.refused == []


def _kill(child) -> None:
    if child.poll() is None:
        if sys.platform == "win32":
            # The venv's python.exe only launches the real interpreter.
            subprocess.run(
                ["taskkill", "/F", "/T", "/PID", str(child.pid)], check=True, capture_output=True
            )
        else:
            child.kill()
    child.wait(_GIVE_UP_SECONDS)


def _submit():
    scenario = _symmetric_scenario()
    job_id = runner.submit_planner_job(
        scenario_id=scenario.pk, mode=PlannerJob.MODE_FULL_REBUILD, params={"seed": 0}
    )
    return scenario, job_id


def _start(web, job_id, monkeypatch) -> threading.Thread:
    # pytest sets it again for each phase, so this must run during the test itself.
    monkeypatch.delenv("PYTEST_CURRENT_TEST", raising=False)

    def work():
        try:
            runner._worker(str(job_id))
        finally:
            connections.close_all()

    thread = threading.Thread(target=work, daemon=True)
    web.threads.append(thread)
    thread.start()
    return thread


def _wait_until_child_is_blocked(thread) -> None:
    deadline = time.monotonic() + _GIVE_UP_SECONDS
    with connection.cursor() as cursor:
        while True:
            cursor.execute(
                "SELECT count(*) FROM pg_locks WHERE NOT granted AND relation = 'rooms'::regclass"
            )
            if cursor.fetchone()[0]:
                return
            assert thread.is_alive(), "the child ended before reaching the lock"
            assert time.monotonic() < deadline, "the child never reached the lock"
            time.sleep(0.05)  # Between looks; the lock is what holds the child.


def _lock_rooms() -> None:
    with connection.cursor() as cursor:
        cursor.execute("LOCK TABLE rooms IN ACCESS EXCLUSIVE MODE")


def _join(thread) -> None:
    thread.join(_GIVE_UP_SECONDS)
    assert not thread.is_alive()


def _board(scenario):
    return (
        list(SectionPlacement.objects.filter(board__scenario=scenario).order_by("pk").values()),
        list(
            TermSectionMeeting.objects.filter(term_section__scenario=scenario)
            .order_by("pk")
            .values()
        ),
    )


def _lease_is_free(job_id) -> bool:
    with transaction.atomic(), connection.cursor() as cursor:
        return runner._try_worker_lock(cursor, job_id)


def test_a_real_child_runs_the_job_and_publishes_its_board(web, monkeypatch):
    scenario, job_id = _submit()
    assert _board(scenario) == ([], [])

    _join(_start(web, job_id, monkeypatch))

    job = PlannerJob.objects.get(pk=job_id)
    assert job.status == PlannerJob.STATUS_SUCCEEDED, job.error_message
    assert [child.returncode for child in web.children] == [0]
    placements, meetings = _board(scenario)
    assert placements and meetings
    assert job.result_json["total_placed"] > 0


def test_a_cancel_from_the_web_process_reaches_the_child(web, monkeypatch):
    scenario, job_id = _submit()
    with transaction.atomic():
        _lock_rooms()
        thread = _start(web, job_id, monkeypatch)
        _wait_until_child_is_blocked(thread)
        # The child, not this process, owns the job for the whole of the run.
        assert not _lease_is_free(job_id)
        # Committed with the release of the rooms lock, before the child can finish.
        assert runner.cancel_planner_job(job_id)
    _join(thread)

    job = PlannerJob.objects.get(pk=job_id)
    assert job.status == PlannerJob.STATUS_CANCELLED, job.error_message
    assert job.result_json is None
    assert [child.returncode for child in web.children] == [0]
    assert _board(scenario) == ([], [])


def test_a_child_killed_mid_run_fails_the_job_at_once(web, monkeypatch):
    scenario, job_id = _submit()
    with transaction.atomic():
        _lock_rooms()
        thread = _start(web, job_id, monkeypatch)
        _wait_until_child_is_blocked(thread)
        _kill(web.children[0])
        _join(thread)  # No sweep and no grace period: the waiting thread fails it.

        job = PlannerJob.objects.get(pk=job_id)
        assert job.status == PlannerJob.STATUS_FAILED
        assert job.error_message == (
            "the planner process stopped unexpectedly before the job finished; nothing was changed"
        )
    assert _board(scenario) == ([], [])
