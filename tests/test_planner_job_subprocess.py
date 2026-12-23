"""Every timetable job runs in a child process; the web process only waits for it.

The child is replaced here by a fake that each test controls. A real one, against
PostgreSQL, is in ``test_planner_job_subprocess_postgres.py``.
"""

from __future__ import annotations

import logging
import os
import subprocess
import sys
from contextlib import nullcontext
from datetime import timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest
from django.conf import settings as django_settings
from django.core.management import CommandError, call_command
from django.utils import timezone

from core.models import DeliveryBoard, PlannerJob, TimetableScenario
from core.services import planner_job_runner as runner
from core.services.job_runtime import SolverBusy, solver_slot

pytestmark = pytest.mark.django_db(transaction=True)

MODE = PlannerJob.MODE_OPTIMISE_V2_CURRENT
MANAGE = str(Path(django_settings.BASE_DIR) / "manage.py")


class FakeChild:
    """Stands in for ``subprocess.Popen``. ``during`` is what the child does."""

    def __init__(self) -> None:
        self.started: list[tuple[list[str], dict]] = []
        self.events: list[str] = []
        self.during = lambda: None
        self.exit_code = 0
        self.start_error: OSError | None = None

    def __call__(self, command, **options):
        self.events.append("start")
        self.started.append((command, options))
        if self.start_error:
            raise self.start_error
        return self

    def wait(self) -> int:
        self.events.append("wait")
        self.during()
        return self.exit_code


@pytest.fixture
def child(monkeypatch):
    fake = FakeChild()
    monkeypatch.setattr(
        runner, "subprocess", SimpleNamespace(Popen=fake, DEVNULL=subprocess.DEVNULL)
    )
    return fake


@pytest.fixture
def engine_calls(monkeypatch):
    """Records every solve made in this process."""
    calls: list[int] = []

    def solve(job, progress=None):
        calls.append(job.scenario_id)
        return {"placed": 0}

    monkeypatch.setattr(runner, "_execute_engine", solve)
    return calls


@pytest.fixture
def scenario():
    scenario = TimetableScenario.objects.create(academic_year="1448", term="1", name="child")
    DeliveryBoard.objects.create(scenario=scenario, label="T1", nominal_term=1)
    return scenario


def _outside_pytest(monkeypatch) -> None:
    # pytest sets it again for each phase, so this must run in the test body.
    monkeypatch.delenv("PYTEST_CURRENT_TEST")


def _submit(scenario, mode=MODE):
    return runner.submit_planner_job(scenario_id=scenario.pk, mode=mode)


def _job(job_id) -> PlannerJob:
    return PlannerJob.objects.get(pk=job_id)


def _claim(job_id) -> None:
    PlannerJob.objects.filter(pk=job_id).update(
        status=PlannerJob.STATUS_RUNNING, started_at=timezone.now()
    )


def _assert_released(job_id) -> None:
    with solver_slot(holder="test", wait=False):
        pass
    assert str(job_id) not in runner._EXECUTING_JOBS


def _expected_command(job_id):
    return (
        [sys.executable, MANAGE, "run_planner_job", str(job_id)],
        {
            "cwd": str(django_settings.BASE_DIR),
            # The web process's own, except that a child may not start a child.
            "env": dict(os.environ) | {"TIMETABLE_PLANNER_JOB_SUBPROCESS": "false"},
            "stdin": subprocess.DEVNULL,
            # Out of reach of a Ctrl-C meant for the server.
            "start_new_session": True,
            "creationflags": 512 if sys.platform == "win32" else 0,
        },
    )


def test_a_background_job_solves_in_a_child_and_not_in_the_web_process(
    child, engine_calls, scenario, monkeypatch
):
    job_id = _submit(scenario)
    monkeypatch.setattr(runner.connection, "close", lambda: child.events.append("close"))
    _outside_pytest(monkeypatch)

    runner.run_planner_job(job_id, wait=True)

    assert Path(MANAGE).is_file()
    assert child.started == [_expected_command(job_id)]
    assert child.events == ["close", "start", "wait"]  # No connection held while waiting.
    assert engine_calls == []


def test_a_request_that_waits_for_its_result_solves_in_a_child_too(
    child, engine_calls, scenario, monkeypatch
):
    def finish():
        PlannerJob.objects.filter(scenario=scenario).update(
            status=PlannerJob.STATUS_SUCCEEDED, result_json={"from": "child"}
        )

    child.during = finish
    _outside_pytest(monkeypatch)

    result = runner.run_planner_job_synchronously(scenario_id=scenario.pk, mode=MODE)

    assert result == {"from": "child"}
    assert child.started == [_expected_command(PlannerJob.objects.get().pk)]
    assert engine_calls == []


def test_the_web_process_keeps_the_solver_slot_and_the_job_while_the_child_runs(
    child, scenario, monkeypatch
):
    job_id = _submit(scenario)
    seen = []

    def during():
        with pytest.raises(SolverBusy), solver_slot(holder="test", wait=False):
            pass
        _claim(job_id)
        PlannerJob.objects.filter(pk=job_id).update(
            started_at=timezone.now() - timedelta(hours=2),
            submitted_at=timezone.now() - timedelta(hours=2),
        )
        seen.append((runner.reconcile_stale_planner_jobs(), _job(job_id).status))

    child.during = during
    _outside_pytest(monkeypatch)

    runner.run_planner_job(job_id)

    assert seen == [(0, PlannerJob.STATUS_RUNNING)]
    _assert_released(job_id)


def test_a_child_that_never_claims_its_job_fails_it_at_once(child, scenario, monkeypatch, caplog):
    job_id = _submit(scenario)
    child.exit_code = 3
    _outside_pytest(monkeypatch)

    with caplog.at_level(logging.ERROR, logger=runner.logger.name):
        runner.run_planner_job(job_id)

    job = _job(job_id)
    assert job.status == PlannerJob.STATUS_FAILED
    assert job.error_message == (
        "the planner process failed before the job could start; nothing was changed"
    )
    assert job.started_at is None and job.finished_at is not None
    assert f"job {job_id}: its process ended with exit code 3" in caplog.text
    _assert_released(job_id)


def test_a_shutdown_is_named_when_it_stops_the_child_before_the_claim(child, scenario, monkeypatch):
    job_id = _submit(scenario)
    child.during = lambda: monkeypatch.setattr(runner, "shutting_down", lambda: True)
    _outside_pytest(monkeypatch)

    runner.run_planner_job(job_id)

    assert _job(job_id).error_message == (
        "the server restarted before the job could start; nothing was changed"
    )


@pytest.mark.parametrize(
    "private_tables, ending",
    [(True, "nothing was changed"), (False, "check the timetable before running it again")],
)
def test_a_child_that_dies_mid_run_fails_the_job_and_says_what_it_may_have_changed(
    child, scenario, monkeypatch, private_tables, ending
):
    monkeypatch.setattr(runner, "_WORKSPACE_MODES", (MODE,) if private_tables else ())
    job_id = _submit(scenario)
    child.during = lambda: _claim(job_id)
    child.exit_code = -9
    _outside_pytest(monkeypatch)

    runner.run_planner_job(job_id)

    job = _job(job_id)
    assert job.status == PlannerJob.STATUS_FAILED
    assert job.error_message == (
        f"the planner process stopped unexpectedly before the job finished; {ending}"
    )
    assert job.finished_at is not None
    _assert_released(job_id)


def test_a_child_that_cannot_start_leaves_a_failed_job_and_a_free_slot(
    child, engine_calls, scenario, monkeypatch
):
    child.start_error = OSError("no more processes")
    job_id = _submit(scenario)
    _outside_pytest(monkeypatch)

    runner.run_planner_job(job_id, wait=True)

    assert _job(job_id).status == PlannerJob.STATUS_FAILED
    assert _job(job_id).error_message.endswith("before the job could start; nothing was changed")
    assert engine_calls == []
    _assert_released(job_id)

    result = runner.run_planner_job_synchronously(scenario_id=scenario.pk, mode=MODE)
    assert result["error"].endswith("before the job could start; nothing was changed")


@pytest.mark.parametrize(
    "status, message",
    [
        (PlannerJob.STATUS_SUCCEEDED, None),
        (PlannerJob.STATUS_FAILED, "ValueError: the engine's own reason"),
        (PlannerJob.STATUS_CANCELLED, None),
    ],
)
@pytest.mark.parametrize("exit_code", [0, 1])
def test_what_a_finished_child_wrote_is_left_as_it_was(
    child, scenario, monkeypatch, caplog, status, message, exit_code
):
    job_id = _submit(scenario)
    written = []

    def finish():
        PlannerJob.objects.filter(pk=job_id).update(
            status=status,
            result_json={"placed": 7},
            error_message=message,
            finished_at=timezone.now() - timedelta(minutes=1),
        )
        written.append(PlannerJob.objects.filter(pk=job_id).values().get())

    child.during = finish
    child.exit_code = exit_code
    _outside_pytest(monkeypatch)

    with caplog.at_level(logging.ERROR, logger=runner.logger.name):
        runner.run_planner_job(job_id)

    assert PlannerJob.objects.filter(pk=job_id).values().get() == written[0]
    # A bad exit is reported; a job that went well leaves no error in the log.
    assert len(caplog.records) == exit_code


def test_a_job_that_another_process_has_is_left_to_it(child, scenario, monkeypatch, caplog):
    job_id = _submit(scenario)
    child.during = lambda: _claim(job_id)  # The other process, started by hand.
    child.exit_code = runner.JOB_TAKEN_EXIT_CODE
    _outside_pytest(monkeypatch)

    with caplog.at_level(logging.ERROR, logger=runner.logger.name):
        runner.run_planner_job(job_id)

    assert _job(job_id).status == PlannerJob.STATUS_RUNNING
    assert caplog.records == []
    _assert_released(job_id)


@pytest.mark.parametrize(("value", "expected"), [(None, "True"), ("false", "False")])
def test_the_environment_variable_is_the_switch(value, expected):
    """Switching it off, and a child that starts no other process, both rest on this."""
    name = "TIMETABLE_PLANNER_JOB_SUBPROCESS"
    env = {key: kept for key, kept in os.environ.items() if key != name}
    env |= {"DJANGO_DEBUG": "true", "DJANGO_SECRET_KEY": "ci-only-planner-switch"}
    if value is not None:
        env[name] = value

    shown = subprocess.run(  # noqa: S603 - fixed interpreter and fixed script.
        [sys.executable, "-c", f"from config import settings; print(settings.{name})"],
        cwd=django_settings.BASE_DIR,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )

    assert shown.stdout.strip() == expected, shown.stderr


def test_with_the_setting_off_the_job_runs_in_the_web_process(
    child, engine_calls, scenario, monkeypatch, settings
):
    settings.TIMETABLE_PLANNER_JOB_SUBPROCESS = False
    job_id = _submit(scenario)
    _outside_pytest(monkeypatch)

    runner.run_planner_job(job_id)

    assert child.started == []
    assert engine_calls == [scenario.pk]
    assert _job(job_id).status == PlannerJob.STATUS_SUCCEEDED


def test_under_pytest_the_job_stays_in_the_test_process(child, engine_calls, scenario):
    runner.run_planner_job(_submit(scenario))

    assert child.started == []
    assert engine_calls == [scenario.pk]


@pytest.fixture
def niceness(monkeypatch):
    asked: list[int] = []
    monkeypatch.setattr(os, "nice", asked.append, raising=False)
    return asked


def test_the_command_runs_the_job_here_at_low_priority(
    child, engine_calls, niceness, scenario, monkeypatch
):
    job_id = _submit(scenario)
    _outside_pytest(monkeypatch)  # As in the real child: it must not start another.

    call_command("run_planner_job", str(job_id))

    assert child.started == []
    assert engine_calls == [scenario.pk]
    assert niceness == [10]
    assert _job(job_id).status == PlannerJob.STATUS_SUCCEEDED


def test_the_command_leaves_a_job_that_another_process_has(
    engine_calls, niceness, scenario, monkeypatch
):
    job_id = _submit(scenario)
    monkeypatch.setattr(runner, "_worker_lease", lambda job_id: nullcontext(False))

    with pytest.raises(CommandError) as refused:
        call_command("run_planner_job", str(job_id))

    assert refused.value.returncode == runner.JOB_TAKEN_EXIT_CODE
    assert engine_calls == []
    assert _job(job_id).status == PlannerJob.STATUS_QUEUED


@pytest.mark.parametrize("job_id", ["00000000-0000-4000-8000-000000000000", "not-a-job"])
def test_the_command_refuses_a_job_it_does_not_have(engine_calls, niceness, scenario, job_id):
    other = _submit(scenario)

    with pytest.raises(CommandError):
        call_command("run_planner_job", job_id)

    assert engine_calls == []
    assert _job(other).status == PlannerJob.STATUS_QUEUED
