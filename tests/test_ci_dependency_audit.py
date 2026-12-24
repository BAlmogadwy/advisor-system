"""GitHub's security check: a known problem is accepted for a time, never for good."""

from __future__ import annotations

import re
import runpy
import subprocess
import sys
from datetime import date, datetime, timedelta

import pytest

from scripts import ci_dependency_audit as audit

TODAY = date(2026, 12, 24)


def _entry(problem: str, days: int) -> audit.Accepted:
    return audit.Accepted(problem, TODAY + timedelta(days=days), "a reason")


@pytest.fixture
def run_audit(monkeypatch):
    """Run ``main`` on ``TODAY`` with these entries and an audit that ends with ``code``."""

    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return cls(TODAY.year, TODAY.month, TODAY.day, 23, 59, tzinfo=tz)

    def run(entries, code: int) -> tuple[int, list[str]]:
        started: list[list[str]] = []

        def pip_audit(command, check):
            started.append(command)
            return subprocess.CompletedProcess(command, code)

        monkeypatch.setattr(audit, "datetime", Clock)
        monkeypatch.setattr(audit, "ACCEPTED", tuple(entries))
        monkeypatch.setattr(audit.subprocess, "run", pip_audit)
        result = audit.main()
        assert len(started) == 1
        # --strict: a package that could not be looked up is an error, not a pass.
        assert started[0][:4] == [sys.executable, "-m", "pip_audit", "--strict"]
        return result, started[0][4:]

    return run


@pytest.mark.parametrize(
    ("days", "accepted"),
    [
        pytest.param(-1, False, id="the day after its last day"),
        pytest.param(0, True, id="its last day"),
        pytest.param(100, True, id="as long as allowed"),
        pytest.param(101, False, id="longer than allowed"),
        pytest.param(3650, False, id="for good"),
    ],
)
def test_an_entry_counts_until_its_last_day_and_never_for_years(run_audit, days, accepted) -> None:
    result, options = run_audit([_entry("GHSA-one", days)], 0)

    assert result == 0
    assert options == (["--ignore-vuln", "GHSA-one"] if accepted else [])


def test_an_entry_that_ended_leaves_the_others_alone(run_audit, capsys) -> None:
    entries = [_entry("GHSA-ended", -1), _entry("GHSA-one", 5), _entry("GHSA-two", 9)]

    _, options = run_audit(entries, 0)

    assert options == ["--ignore-vuln", "GHSA-one", "--ignore-vuln", "GHSA-two"]
    lines = capsys.readouterr().out.splitlines()
    assert [line.split(": ")[0] for line in lines] == ["GHSA-ended", "GHSA-one", "GHSA-two"]
    assert "NOT accepted" in lines[0]
    assert "accepted until 2026-12-29" in lines[1]


@pytest.mark.parametrize("code", [1, 2, -9])
def test_what_the_audit_says_is_what_the_check_says(run_audit, capsys, code) -> None:
    # 1 is a problem, and also a network that is down: neither may end green.
    assert run_audit([_entry("GHSA-one", 5)], code)[0] == code
    assert "::error title=Security check::" in capsys.readouterr().out

    assert run_audit([_entry("GHSA-one", 5)], 0)[0] == 0
    assert "::error" not in capsys.readouterr().out


@pytest.mark.parametrize("code", [0, 1])
def test_the_command_itself_ends_as_the_audit_did(monkeypatch, code) -> None:
    ended = subprocess.CompletedProcess([], code)
    monkeypatch.setattr(subprocess, "run", lambda command, check: ended)

    with pytest.raises(SystemExit) as exit_:
        runpy.run_path(audit.__file__, run_name="__main__")

    assert exit_.value.code == code


def test_every_entry_names_one_problem_and_a_reason() -> None:
    # Nothing here looks at today's date: the tests must not turn red on a certain day.
    problems = [entry.problem for entry in audit.ACCEPTED]

    assert len(set(problems)) == len(problems)
    for entry in audit.ACCEPTED:
        assert re.fullmatch(r"(GHSA(-[0-9a-z]{4}){3}|(CVE|PYSEC)-\d{4}-\d+)", entry.problem)
        assert type(entry.last_day) is date
        assert len(entry.why.split()) > 5
