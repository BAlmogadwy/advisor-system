from __future__ import annotations

import os
import subprocess
import tomllib
from pathlib import Path

import pytest
import yaml

from scripts import ci_full_run

PROJECT_ROOT = Path(__file__).resolve().parents[1]
WORKFLOW_PATH = PROJECT_ROOT / ".github" / "workflows" / "ci.yml"
PROCFILE_PATH = PROJECT_ROOT / "Procfile"


def _workflow() -> dict:
    # BaseLoader preserves GitHub's literal ``on`` key instead of applying the
    # YAML 1.1 boolean coercion used by PyYAML's SafeLoader.
    document = yaml.load(WORKFLOW_PATH.read_text(encoding="utf-8"), Loader=yaml.BaseLoader)
    assert isinstance(document, dict)
    return document


def test_ci_runs_for_a_pull_request_every_night_and_on_request() -> None:
    # A pull request runs what it needs, the other two the whole suite. A merge starts no
    # run of its own: scripts/ci_full_run.py would not count it.
    assert _workflow()["on"] == {
        "pull_request": {"branches": ["master"]},
        "schedule": [{"cron": "41 23 * * *"}],
        "workflow_dispatch": "",
    }
    assert set(ci_full_run.EVENTS) == {"schedule", "workflow_dispatch"}
    assert ci_full_run.WORKFLOW == WORKFLOW_PATH.name
    assert ci_full_run.SUITE == _workflow()["jobs"]["test"]["name"]


def test_a_newer_push_stops_only_the_older_run_of_the_same_pull_request() -> None:
    # The run of a night has no pull request number: it is a group of its own.
    assert _workflow()["concurrency"] == {
        "group": "ci-${{ github.event.pull_request.number || github.run_id }}",
        "cancel-in-progress": "true",
    }


def _browser_step() -> str:
    steps = _workflow()["jobs"]["test-parts"]["steps"]
    return next(step["run"] for step in steps if "playwright install" in step.get("run", ""))


def test_a_slow_font_server_holds_up_no_part_and_makes_none_fail() -> None:
    install, second_try = _browser_step().split("if ! fonts timeout --kill-after=10 120; then")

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


def _bash() -> str:
    if os.name != "nt":
        return "bash"
    # The `bash` of Windows' path can be WSL's, so take the one that comes with Git.
    git = subprocess.run(["git", "--exec-path"], capture_output=True, text=True, check=True).stdout
    return str(Path(git.strip()).parents[2] / "bin" / "bash.exe")


# All that the step calls. LEFT is still at work after the first try, for BUSY seconds.
STAND_INS = r"""
exec 3>&1
says() { echo "$*" >&3; }
sudo() { "$@"; }
env() { shift; "$@"; }
which() { echo "$1"; }
timeout() { says "$@"; return "$ENDS_WITH"; }
python() { says python "$@"; }
sed() { says sed "$@"; }
pgrep() { [ "$1" = -x ] && [ "$BUSY" -gt 0 ] && [[ $LEFT =~ ^($2)$ ]]; }
sleep() { says "$1 s later"; BUSY=$((BUSY - $1)); }
dpkg() { says dpkg "$@"; [ "$BUSY" -le 0 ] || return 2; }
"""
FIRST_TRY = "--kill-after=10 120 python -m playwright install-deps chromium"
SECOND_TRY = "python -m playwright install-deps chromium"
BROWSER = "python -m playwright install chromium"


def _play_browser_step(*, first_try: int, left: str = "", busy: int = 0) -> tuple[int, list[str]]:
    done = subprocess.run(
        [_bash(), "-e", "-s"],
        input=(STAND_INS + _browser_step()).encode(),
        capture_output=True,
        env={**os.environ, "ENDS_WITH": str(first_try), "LEFT": left, "BUSY": str(busy)},
        timeout=60,
    )
    lines = done.stdout.decode().splitlines()
    return done.returncode, [line for line in lines if not line.startswith("::notice::")]


def test_fonts_that_come_in_time_need_no_second_try() -> None:
    assert _play_browser_step(first_try=0) == (0, [FIRST_TRY, BROWSER])


@pytest.mark.parametrize("left", ["apt-get", "dpkg"])
def test_the_second_try_waits_for_what_the_first_one_left_at_work(left: str) -> None:
    # Without the wait dpkg finds its lock taken and the part is red before its first test.
    code, done = _play_browser_step(first_try=124, left=left, busy=3)

    assert done == [
        FIRST_TRY,
        *["1 s later"] * 3,
        "sed -i /azure/d /etc/apt/apt-mirrors.txt",
        "dpkg --configure -a",
        SECOND_TRY,
        BROWSER,
    ]
    assert code == 0


def test_the_second_try_waits_a_minute_and_not_for_ever() -> None:
    code, done = _play_browser_step(first_try=124, left="dpkg", busy=1000)

    assert done.count("1 s later") == 60
    assert (code, done[-1]) == (2, "dpkg --configure -a")


def test_a_pull_request_may_not_add_type_errors() -> None:
    typecheck = _workflow()["jobs"]["typecheck"]
    checkout, check = typecheck["steps"][0], typecheck["steps"][-1]

    # Two commits: the merge that is checked, and the one before it.
    assert checkout["with"]["fetch-depth"] == "2"
    assert check["run"] == 'python -m scripts.ci_type_errors --base "$BASE"'
    assert check["env"] == {"BASE": "${{ github.event_name == 'pull_request' && 'HEAD^1' || '' }}"}
    for job_or_step in (typecheck, *typecheck["steps"]):
        assert "continue-on-error" not in job_or_step
    # A new type error must not hide a new security problem.
    assert "typecheck" not in _workflow()["jobs"]["security"]["needs"]


def test_production_gets_only_packages_with_a_version() -> None:
    preflight = _workflow()["jobs"]["production-preflight"]
    install = next(
        step["run"].splitlines()
        for step in preflight["steps"]
        if "pip check" in step.get("run", "")
    )

    assert install[-3:] == [
        "pip install -r requirements.txt",
        "pip check",
        "python scripts/ci_pinned_packages.py",
    ]


CHOICE = "needs.select.outputs.selection"


def test_the_tests_are_chosen_from_what_the_pull_request_changes() -> None:
    select = _workflow()["jobs"]["select"]
    checkout, choose = select["steps"][0], select["steps"][-1]

    # The first parent of the merge commit that GitHub tests is there only from depth 2 on.
    assert checkout["with"]["fetch-depth"] == "2"
    assert choose["run"] == "python -m scripts.ci_select_tests --base HEAD^1"
    # To ask how the last full run on `master` ended, and for nothing else.
    assert select["permissions"] == {"contents": "read", "actions": "read"}
    assert choose["env"] == {
        "GH_TOKEN": "${{ github.token }}",
        "GH_REPO": "${{ github.repository }}",
    }
    assert select["outputs"] == {
        name: f"${{{{ steps.{choose['id']}.outputs.{name} }}}}" for name in ("selection", "parts")
    }
    for job_or_step in (select, *select["steps"]):
        assert not {"continue-on-error", "if"} & set(job_or_step)


def test_the_parts_together_run_all_that_was_chosen() -> None:
    parts = _workflow()["jobs"]["test-parts"]
    run = next(step for step in parts["steps"] if "-m pytest" in step.get("run", ""))
    hand_over = parts["steps"][-1]

    assert parts["needs"] == ["select"]
    assert parts["env"]["REQUIRE_DOCKER_TESTS"] == "1"
    assert parts["strategy"]["matrix"] == {"part": "${{ fromJSON(needs.select.outputs.parts) }}"}
    # One red part stops neither the others nor its own later tests.
    assert parts["strategy"]["fail-fast"] == "false"
    # The number of parts is written down once: in the matrix.
    assert run["env"]["PART"] == "${{ matrix.part }}/${{ strategy.job-total }}"
    assert run["env"]["SELECTION"] == f"${{{{ {CHOICE} }}}}"
    # The coverage of a few tests means nothing. Of the whole suite it is always measured.
    assert run["env"]["PYTHON"] == (
        f"${{{{ fromJSON({CHOICE}).everything && 'coverage run' || 'python' }}}}"
    )
    assert run["run"].splitlines()[-1] == (
        "$PYTHON -m pytest --maxfail=0 -p scripts.ci_test_parts "
        '--ci-part="$PART" --ci-selection="$SELECTION" --ci-record="$RESULTS"'
    )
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
    assert required["needs"] == ["select", "test-parts"]
    # GitHub counts a SKIPPED required check as passed: this job always has to run.
    assert required["if"] == "always()"
    assert every_part["if"] == "always()"
    assert every_part["env"] == {"PARTS": "${{ needs.test-parts.result }}"}
    # Alone in its step: behind a pipe its exit code would be lost.
    check = next(step for step in steps if "ci_test_parts.py check" in step.get("run", ""))
    assert check["run"] == (
        'python scripts/ci_test_parts.py check "$RUNNER_TEMP/ci-parts" --selection "$SELECTION"'
    )
    assert check["env"] == {"SELECTION": f"${{{{ {CHOICE} }}}}"}
    assert "if" not in check
    assert steps[-1]["if"] == f"fromJSON({CHOICE}).everything"
    # Without a number of its own: `fail_under` in pyproject.toml counts.
    assert commands[-1].splitlines()[-1] == "coverage report"
    report = tomllib.loads((PROJECT_ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    assert report["tool"]["coverage"]["report"]["fail_under"] >= 85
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
