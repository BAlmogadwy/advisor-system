"""The type check: a change may not add type errors to the program.

mypy finds about 2,000 errors in the program, most of them missing annotations, so the
check cannot ask for none.  It counts them before and after the change and is red when
there are more than before.  The tests do not count: most of them carry no annotations.

    python -m scripts.ci_type_errors --base origin/master

Without ``--base`` it only says how many there are.  Only files that git knows count, so
``git add`` a new one first.
"""

from __future__ import annotations

import argparse
import io
import os
import re
import subprocess
import sys
import tarfile
import tempfile
from collections import Counter
from collections.abc import Sequence
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import NamedTuple

ROOT = Path(__file__).resolve().parents[1]
TESTS = r"(^|/)tests/"
ERROR = re.compile(r"(?P<file>\S+\.pyi?):(?P<line>\d+)(:\d+)*: error: (?P<text>.*)")
SUM = re.compile(r"^Found (\d+) errors? in ", re.MULTILINE)
SHOWN = 60


class Found(NamedTuple):
    file: str
    line: int
    text: str

    @property
    def same(self) -> tuple[str, str]:
        """An error stays the same when only the lines around it move."""
        return self.file, re.sub(r"\bline \d+", "line", self.text)


class CannotCheck(Exception):
    """mypy ended without having looked at everything, so its number means nothing."""


def type_errors(folder: Path, settings: Path) -> list[Found]:
    """What mypy finds in the program of ``folder`` by the rules in ``settings``."""
    done = subprocess.run(
        [sys.executable, "-m", "mypy", "--config-file", str(settings), "--exclude", TESTS]
        # Always the same platform, and never an old cache: the two numbers are compared.
        + ["--platform", "linux", "--cache-dir", os.devnull, "--no-pretty", "."],
        cwd=folder,
        env={"DJANGO_SECRET_KEY": "type-check", "DJANGO_DEBUG": "true"} | os.environ,
        capture_output=True,
        encoding="utf-8",
        check=False,
    )
    lines = (ERROR.fullmatch(line.strip()) for line in done.stdout.splitlines())
    errors = [
        Found(line["file"].replace("\\", "/"), int(line["line"]), line["text"])
        for line in lines
        if line
    ]
    # Without mypy, or with lines in another form, the list would be empty and look fine.
    said = SUM.search(done.stdout)
    if done.returncode != bool(errors) or len(errors) != int(said[1] if said else 0):
        raise CannotCheck(done.stdout + done.stderr)
    return errors


def write_files(root: Path, commit: str, folder: Path) -> Path:
    """The files of ``commit`` in ``folder``, with nothing that lies around them in ``root``."""
    files = subprocess.run(
        ["git", "-C", str(root), "archive", commit], capture_output=True, check=True
    ).stdout
    with tarfile.open(fileobj=io.BytesIO(files)) as archive:
        archive.extractall(folder, filter="data")
    return folder


def ask_git(root: Path, *words: str) -> str:
    return subprocess.run(
        ["git", "-C", str(root), *words], capture_output=True, encoding="utf-8", check=True
    ).stdout.strip()


def report(before: Sequence[Found], after: Sequence[Found]) -> int:
    print(f"Type errors in the program: {len(before)} before this change, {len(after)} after.")
    old = Counter(error.same for error in before)
    new = []
    for error in after:
        if old[error.same]:
            old[error.same] -= 1
        else:
            new.append(error)
    if new:
        print(f"\nNew: {len(new)}. Gone: {len(before) - len(after) + len(new)}.")
        for error in new[:SHOWN]:
            print(f"  {error.file}:{error.line}: {error.text}")
        if len(new) > SHOWN:
            print(f"  ... and {len(new) - SHOWN} more")
    if len(after) > len(before):
        print(
            f"\nThis change may not add type errors. Correct at least {len(after) - len(before)}."
        )
        return 1
    return 0


def main(argv: Sequence[str] | None = None, root: Path = ROOT) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    parser.add_argument("--base", default="", help="compare with where this branch left it")
    base = parser.parse_args(argv).base
    settings = root / "pyproject.toml"
    # The work folder as a commit, if something in it is not committed yet. This stores
    # nothing in the list of stashes and changes no file.
    now = ask_git(root, "stash", "create") or "HEAD"
    try:
        with tempfile.TemporaryDirectory() as folder, ThreadPoolExecutor(2) as both:
            new = write_files(root, now, Path(folder, "after"))
            after = both.submit(type_errors, new, settings)
            if not base:
                print(f"Type errors in the program: {len(after.result())}.")
                return 0
            old = write_files(
                root, ask_git(root, "merge-base", base, "HEAD"), Path(folder, "before")
            )
            before = both.submit(type_errors, old, settings)
            return report(before.result(), after.result())
    except CannotCheck as problem:
        print(f"mypy could not check the program:\n{problem}")
        return 2


if __name__ == "__main__":
    sys.exit(main())
