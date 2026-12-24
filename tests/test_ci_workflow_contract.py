from __future__ import annotations

from pathlib import Path

import yaml

PROJECT_ROOT = Path(__file__).resolve().parents[1]
WORKFLOW_PATH = PROJECT_ROOT / ".github" / "workflows" / "ci.yml"
PROCFILE_PATH = PROJECT_ROOT / "Procfile"


def _workflow() -> dict:
    # BaseLoader preserves GitHub's literal ``on`` key instead of applying the
    # YAML 1.1 boolean coercion used by PyYAML's SafeLoader.
    document = yaml.load(WORKFLOW_PATH.read_text(encoding="utf-8"), Loader=yaml.BaseLoader)
    assert isinstance(document, dict)
    return document


def test_ci_runs_once_for_feature_prs_and_again_on_master() -> None:
    triggers = _workflow()["on"]

    assert triggers == {
        "push": {"branches": ["master"]},
        "pull_request": {"branches": ["master"]},
    }


def test_a_newer_push_stops_only_the_older_run_of_the_same_pull_request() -> None:
    # A merge has no pull request number: on `master` every run is a group of its own.
    assert _workflow()["concurrency"] == {
        "group": "ci-${{ github.event.pull_request.number || github.run_id }}",
        "cancel-in-progress": "true",
    }


def test_a_slow_font_server_holds_up_no_part_and_makes_none_fail() -> None:
    steps = _workflow()["jobs"]["test-parts"]["steps"]
    run = next(step["run"] for step in steps if "playwright install" in step.get("run", ""))
    install, second_try = run.split("if ! fonts timeout --kill-after=10 120; then")

    # "$@" takes the limit, and it stands behind sudo: only root can stop root's apt-get.
    assert install.strip() == (
        'fonts() { sudo env "LD_LIBRARY_PATH=$LD_LIBRARY_PATH" "$@" "$(which python)" '
        "-m playwright install-deps chromium; }"
    )
    # The second try asks other servers and has no limit: slow is still better than red.
    assert "\n  sudo sed -i '/azure/d' /etc/apt/apt-mirrors.txt\n" in second_try
    assert "\n  sudo dpkg --configure -a\n  fonts\nfi\n" in second_try
    assert "timeout" not in second_try
    assert second_try.rstrip().endswith("\npython -m playwright install chromium")


def test_mypy_is_advisory_without_making_the_job_or_its_dependencies_fail() -> None:
    typecheck = _workflow()["jobs"]["typecheck"]
    mypy_step = next(step for step in typecheck["steps"] if step.get("run") == "mypy .")

    assert "continue-on-error" not in typecheck
    assert mypy_step["continue-on-error"] == "true"


def test_the_suite_runs_in_parts_that_together_are_all_of_it() -> None:
    parts = _workflow()["jobs"]["test-parts"]
    numbers = [int(part) for part in parts["strategy"]["matrix"]["part"]]
    run = next(step for step in parts["steps"] if "coverage run -m pytest" in step.get("run", ""))
    hand_over = parts["steps"][-1]

    assert list(parts["strategy"]["matrix"]) == ["part"]
    assert numbers == list(range(1, len(numbers) + 1))
    # One red part stops neither the others nor its own later tests.
    assert parts["strategy"]["fail-fast"] == "false"
    assert "--maxfail=0" in run["run"]
    # The number of parts is written down once: in the matrix.
    assert run["env"]["PART"] == "${{ matrix.part }}/${{ strategy.job-total }}"
    assert '-p scripts.ci_test_parts --ci-part="$PART" --ci-record="$RESULTS"' in run["run"]
    assert hand_over["if"] == "always()"
    assert hand_over["with"]["path"].rstrip("/") == run["env"]["RESULTS"]
    assert hand_over["with"]["if-no-files-found"] == "error"
    assert hand_over["with"]["overwrite"] == "true"
    for job_or_step in (parts, *parts["steps"]):
        assert "continue-on-error" not in job_or_step


def test_the_required_check_is_red_unless_every_part_passed() -> None:
    required = _workflow()["jobs"]["test"]
    steps = required["steps"]
    commands = [step.get("run", "") for step in steps]
    every_part = next(step for step in steps if step.get("run") == 'test "$PARTS" = success')

    # `master` requires a check of exactly this name.
    assert required["name"] == "test (pytest)"
    assert required["needs"] == ["test-parts"]
    # GitHub counts a SKIPPED required check as passed: this job always has to run.
    assert required["if"] == "always()"
    assert every_part["if"] == "always()"
    assert every_part["env"] == {"PARTS": "${{ needs.test-parts.result }}"}
    # On its own line: behind a pipe its exit code would be lost.
    assert 'python scripts/ci_test_parts.py check "$RUNNER_TEMP/ci-parts"' in commands
    assert "coverage report --fail-under=35" in commands[-1].splitlines()
    assert 'coverage combine "$RUNNER_TEMP"/ci-parts/coverage-*' in commands[-1].splitlines()
    for job_or_step in (required, *steps):
        assert "continue-on-error" not in job_or_step


def test_the_security_check_accepts_a_known_problem_only_through_the_dated_list() -> None:
    security = _workflow()["jobs"]["security"]

    assert security["steps"][-1]["run"] == "python scripts/ci_dependency_audit.py"
    assert "--ignore-vuln" not in WORKFLOW_PATH.read_text(encoding="utf-8")
    for job_or_step in (security, *security["steps"]):
        assert "continue-on-error" not in job_or_step


def test_production_preflight_uses_isolated_sendgrid_contract() -> None:
    jobs = _workflow()["jobs"]
    preflight_env = jobs["production-preflight"]["env"]

    assert jobs["test-parts"]["env"]["ALLOW_NO_SMTP_PROCESS"] == "true"
    assert preflight_env["ALLOW_NO_SMTP_PROCESS"] == "false"
    assert preflight_env["STUDENT_OTP_SENDGRID_ENABLED"] == "true"
    assert preflight_env["SENDGRID_API_KEY"] == "ci-only-invalid-sendgrid-api-key-do-not-deploy"
    assert preflight_env["SENDGRID_FROM_EMAIL"] == "ci-sender@example.invalid"


def test_production_health_probe_cannot_hang_the_release_gate() -> None:
    preflight = _workflow()["jobs"]["production-preflight"]
    health_step = next(
        step
        for step in preflight["steps"]
        if step.get("name")
        == "Boot the production web command and probe post-replacement database health"
    )
    command = health_step["run"]

    assert "curl --connect-timeout 2 --max-time 3" in command
    assert "for attempt in $(seq 1 30)" in command
    assert "gunicorn config.wsgi" in command
    assert "--no-control-socket" in command


def test_procfile_disables_the_gunicorn_control_socket() -> None:
    web_command = next(
        line
        for line in PROCFILE_PATH.read_text(encoding="utf-8").splitlines()
        if line.startswith("web:")
    )

    assert "--workers 1 --worker-class gthread --threads 16" in web_command
    assert "--no-control-socket" in web_command
