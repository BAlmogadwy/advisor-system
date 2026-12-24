"""Nothing goes live, and no pull request gets a short test, on a full run that is not green."""

from __future__ import annotations

import subprocess
from datetime import UTC, datetime, timedelta

import pytest

from scripts import ci_full_run

COMMIT = "0123456789abcdef0123456789abcdef01234567"
GREEN = {"test (pytest)": "success", "lint (ruff)": "success", "planner": "success"}


class GitHub:
    """Answers like GitHub, from a list of runs with the results of their jobs."""

    def __init__(self) -> None:
        self.runs: list[dict] = []
        self.jobs: dict[str, dict[str, str]] = {}
        self.asked: list[str] = []

    def add(self, hours_ago: float, jobs: dict[str, str], event: str = "schedule", **other) -> None:
        number = len(self.runs) + 1
        created = datetime.now(UTC) - timedelta(hours=hours_ago)
        self.runs.append(
            {
                "id": number,
                "event": event,
                "status": "completed",
                "run_attempt": 1,
                "created_at": created.strftime("%Y-%m-%dT%H:%M:%SZ"),
                "html_url": f"https://github.example/runs/{number}",
            }
            | other
        )
        self.jobs[str(number)] = jobs

    def __call__(self, path: str) -> dict:
        self.asked.append(path)
        if path.startswith("actions/workflows/ci.yml/runs?"):
            return {"workflow_runs": [r for r in self.runs if f"event={r['event']}&" in path]}
        number = path.removeprefix("actions/runs/").split("/")[0]
        jobs = self.jobs[number].items()
        return {"jobs": [{"name": name, "conclusion": result} for name, result in jobs]}


@pytest.fixture
def github(monkeypatch) -> GitHub:
    answers = GitHub()
    monkeypatch.setattr(ci_full_run, "github", answers)
    return answers


# ── Pull requests ask about `master` ─────────────────────────────────────────


def test_a_green_run_of_last_night_is_good_enough(github) -> None:
    github.add(20, GREEN)

    assert ci_full_run.problem_on_master() == ""
    assert all("branch=master" in path for path in github.asked if "workflows" in path)


def test_only_the_tests_count_and_not_the_other_jobs(github) -> None:
    # A new weakness in an outside package is no reason to test every change in full.
    github.add(20, GREEN | {"security (bandit + pip-audit)": "failure"})
    assert ci_full_run.problem_on_master() == ""


NOT_GREEN = "the last full run on master is not green: https://github.example/runs/1"


@pytest.mark.parametrize("result", ["failure", "cancelled", "skipped"])
def test_a_red_night_is_a_problem_whatever_was_before(github, result) -> None:
    github.add(20, GREEN | {"test (pytest)": result})
    github.add(44, GREEN)
    assert ci_full_run.problem_on_master() == NOT_GREEN


def test_a_red_night_stays_a_problem_while_somebody_repeats_it(github) -> None:
    github.add(20, GREEN | {"test (pytest)": None}, status="in_progress", run_attempt=2)
    github.add(44, GREEN)
    assert ci_full_run.problem_on_master() == NOT_GREEN

    # Only the security check is repeated: GitHub still lists the other jobs.
    github.jobs["1"] = GREEN | {"security (bandit + pip-audit)": None}
    assert ci_full_run.problem_on_master() == ""


def test_a_green_run_by_hand_ends_the_problem(github) -> None:
    github.add(20, GREEN | {"test (pytest)": "failure"})
    github.add(1, GREEN, event="workflow_dispatch")
    assert ci_full_run.problem_on_master() == ""


def test_an_unfinished_run_says_nothing_yet(github) -> None:
    github.add(1, {}, status="in_progress")
    github.add(2, {}, status="queued", event="workflow_dispatch")
    assert ci_full_run.problem_on_master() == "there is no full run on master yet"

    github.add(20, GREEN)
    assert ci_full_run.problem_on_master() == ""


def test_one_night_may_be_missing_but_not_two(github) -> None:
    github.add(49, GREEN)
    assert ci_full_run.problem_on_master() == ""

    github.runs.clear()
    github.add(73, GREEN)
    assert "is 3 days old" in ci_full_run.problem_on_master()


@pytest.mark.parametrize(
    "error",
    [
        FileNotFoundError("gh"),
        subprocess.CalledProcessError(1, ["gh"]),
        subprocess.TimeoutExpired(["gh"], 60),
        KeyError("workflow_runs"),
        ValueError("no JSON"),
    ],
)
def test_no_answer_is_a_problem_and_not_an_error(monkeypatch, error) -> None:
    def silent(path: str) -> None:
        raise error

    monkeypatch.setattr(ci_full_run, "github", silent)
    assert ci_full_run.problem_on_master().startswith("GitHub did not say how")


# ── A release asks about its commit ──────────────────────────────────────────


def test_a_commit_may_go_live_when_everything_is_green(github, capsys) -> None:
    github.add(2, GREEN, event="workflow_dispatch")

    assert ci_full_run.main([COMMIT]) == 0
    assert capsys.readouterr().out.startswith(f"YES, the whole suite is green for {COMMIT}")
    assert all(f"head_sha={COMMIT}" in path for path in github.asked if "workflows" in path)


@pytest.mark.parametrize(
    ("jobs", "other", "words"),
    [
        (None, {}, "never ran for it: gh workflow run ci.yml --ref master"),
        ({}, {"status": "in_progress"}, "is not finished yet"),
        (GREEN | {"planner": "failure"}, {}, "planner: failure"),
        (GREEN | {"test (pytest)": "failure"}, {}, "test (pytest): failure"),
        (GREEN | {"lint (ruff)": "skipped"}, {}, "lint (ruff): skipped"),
        ({"lint (ruff)": "success"}, {}, "test (pytest): missing"),
        ({}, {}, "test (pytest): missing"),
        (GREEN | {"planner": "cancelled"}, {}, "planner: cancelled"),
    ],
)
def test_a_commit_may_not_go_live_otherwise(github, capsys, jobs, other, words) -> None:
    if jobs is not None:
        github.add(2, jobs, **other)

    assert ci_full_run.main([COMMIT]) == 1
    printed = capsys.readouterr().out
    assert printed.startswith(f"NO, {COMMIT} may not go live: ")
    assert words in printed


def test_the_last_run_of_a_commit_counts(github) -> None:
    github.add(9, GREEN | {"planner": "failure"})
    github.add(3, GREEN, event="workflow_dispatch")
    assert ci_full_run.main([COMMIT]) == 0
    github.add(1, GREEN | {"planner": "cancelled"})
    assert ci_full_run.main([COMMIT]) == 1


@pytest.mark.parametrize("wrong", [[], [COMMIT[:12]], ["master"], [COMMIT, COMMIT]])
def test_a_commit_has_to_be_named_in_full(github, capsys, wrong) -> None:
    assert ci_full_run.main(wrong) == 2
    assert github.asked == []
    assert "python -m scripts.ci_full_run" in capsys.readouterr().out
