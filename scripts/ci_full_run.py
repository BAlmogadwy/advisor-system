"""Ask GitHub whether the whole suite ran, and whether everything was green.

A pull request runs only the tests it needs (scripts/ci_select_tests.py).  The whole suite
runs every night on ``master``, and whenever somebody starts it::

    gh workflow run ci.yml --ref master

Before a release this has to say YES for exactly the commit that goes live::

    python -m scripts.ci_full_run <all 40 characters of the commit>
"""

from __future__ import annotations

import json
import re
import subprocess  # nosec B404
import sys
from collections.abc import Sequence
from datetime import UTC, datetime, timedelta
from typing import Any

WORKFLOW = "ci.yml"
# Only these runs have the whole suite for certain.
EVENTS = ("schedule", "workflow_dispatch")
SUITE = "test (pytest)"
# A night that GitHub leaves out is no reason to worry, two are.
TOO_OLD = timedelta(hours=50)

Run = dict[str, Any]


def github(path: str) -> Any:
    done = subprocess.run(  # nosec B603 B607
        ["gh", "api", f"repos/{{owner}}/{{repo}}/{path}"],
        capture_output=True,
        check=True,
        encoding="utf-8",
        timeout=60,
    )
    return json.loads(done.stdout)


def full_runs(where: str) -> list[Run]:
    """The full runs, the newest first."""
    runs: list[Run] = []
    for event in EVENTS:
        found = github(f"actions/workflows/{WORKFLOW}/runs?event={event}&per_page=20&{where}")
        runs += found["workflow_runs"]
    return sorted(runs, key=lambda run: str(run["created_at"]), reverse=True)


def results(run: Run) -> dict[str, str]:
    """How every job of the run ended, after the last repetition."""
    jobs = github(f"actions/runs/{run['id']}/jobs?per_page=100")["jobs"]
    return {job["name"]: str(job["conclusion"]) for job in jobs}


def problem_on_master() -> str:
    return ""  # PROOF ONLY, never merge


def real_problem_on_master() -> str:
    """Why nobody should rely on the last full run on ``master``.  Empty when it was green."""
    try:
        # In its first attempt a run says nothing before its end. One that is being repeated
        # does: somebody had a reason to repeat it.
        runs = [
            run
            for run in full_runs("branch=master")
            if run["status"] == "completed" or run["run_attempt"] > 1
        ]
        if not runs:
            return "there is no full run on master yet"
        last = runs[0]
        if results(last).get(SUITE) != "success":
            return f"the last full run on master is not green: {last['html_url']}"
        age = datetime.now(UTC) - datetime.fromisoformat(last["created_at"])
        if age > TOO_OLD:
            return f"the last full run on master is {age.days} days old: {last['html_url']}"
    except (OSError, subprocess.SubprocessError, ValueError, KeyError) as error:
        return f"GitHub did not say how the last full run on master ended ({error})"
    return ""


def problem_with(commit: str) -> tuple[str, str]:
    """What is missing before this commit may go live, and the address of its full run."""
    runs = full_runs(f"head_sha={commit}")
    if not runs:
        return "the whole suite never ran for it: gh workflow run ci.yml --ref master", ""
    if runs[0]["status"] != "completed":
        return "its full run is not finished yet", runs[0]["html_url"]
    ended = results(runs[0])
    bad = [f"{name}: {result}" for name, result in sorted(ended.items()) if result != "success"]
    if SUITE not in ended:
        bad.append(f"{SUITE}: missing")
    return "; ".join(bad), runs[0]["html_url"]


def main(arguments: Sequence[str]) -> int:
    if len(arguments) != 1 or not re.fullmatch(r"[0-9a-f]{40}", arguments[0]):
        print(__doc__)
        return 2
    problem, address = problem_with(arguments[0])
    if problem:
        print(f"NO, {arguments[0]} may not go live: {problem} {address}".rstrip())
        return 1
    print(f"YES, the whole suite is green for {arguments[0]}: {address}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
