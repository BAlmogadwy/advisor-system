"""The type check: a change may not add type errors to the program."""

from __future__ import annotations

import subprocess

import pytest

from scripts import ci_type_errors as check
from scripts.ci_type_errors import Found

NO_TYPES = "Function is missing a type annotation  [no-untyped-def]"
OLD = Found("core/old.py", 1, NO_TYPES)


@pytest.fixture
def project(tmp_path):
    """A small project with one old error, committed; returns how to write into it."""

    def git(*words: str) -> None:
        subprocess.run(["git", "-C", str(tmp_path), *words], check=True, capture_output=True)

    def write(name: str, text: str) -> None:
        path = tmp_path / name
        path.parent.mkdir(exist_ok=True)
        path.write_text(text, encoding="utf-8")

    write("pyproject.toml", "[tool.mypy]\ndisallow_untyped_defs = true\n")
    write("core/old.py", "def f(x):\n    return x\n")
    git("init", "-q")
    git("add", ".")
    git("-c", "user.name=t", "-c", "user.email=t@example.invalid", "commit", "-qm", "start")
    write.root = tmp_path
    return write


def test_a_new_error_is_named_and_turns_the_check_red(project, capsys) -> None:
    # The old error moves to another line, and a test without annotations does not count.
    project("core/old.py", "A = 1\n\n\ndef f(x):\n    return x\n")
    project("core/new.py", "def g(x):\n    return x\n")
    project("tests/test_new.py", "def test_g(x):\n    return x\n")

    assert check.main(["--base", "HEAD"], root=project.root) == 1

    said = capsys.readouterr().out
    assert "1 before this change, 2 after" in said
    assert "New: 1. Gone: 0." in said
    assert f"  core/new.py:1: {NO_TYPES}" in said
    assert "core/old.py" not in said and "test_new" not in said


def test_a_program_that_cannot_be_read_turns_the_check_red(project, capsys) -> None:
    # mypy stops at such a file and reports this one error only: fewer than before.
    project("core/old.py", "def f(x:\n")

    assert check.main(["--base", "HEAD"], root=project.root) == 2
    assert "core" in capsys.readouterr().out


@pytest.mark.parametrize(
    ("before", "after", "red"),
    [
        ([OLD], [OLD], False),
        ([OLD], [], False),
        ([OLD, OLD], [OLD, OLD, OLD], True),
        # Moved to another file, or one corrected for another one: as many as before.
        ([OLD], [Found("core/new.py", 7, NO_TYPES)], False),
        ([], [OLD], True),
    ],
)
def test_only_the_number_of_errors_decides(before, after, red, capsys) -> None:
    assert check.report(before, after) == int(red)
    assert ("may not add type errors" in capsys.readouterr().out) is red


def test_the_same_error_on_another_line_is_not_new(capsys) -> None:
    before = Found("core/a.py", 9, 'Name "x" already defined on line 3  [no-redef]')
    after = Found("core/a.py", 12, 'Name "x" already defined on line 6  [no-redef]')

    check.report([before], [after])

    assert "New" not in capsys.readouterr().out


def test_without_a_base_it_only_counts(monkeypatch, capsys) -> None:
    monkeypatch.setattr(check, "type_errors", lambda folder, settings: [OLD] * 3)

    assert check.main(["--base", ""]) == 0
    assert "Type errors in the program: 3." in capsys.readouterr().out
