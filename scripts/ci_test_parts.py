"""Run the tests on GitHub in parts that run at the same time.

One process needed 95 to 145 minutes for some 19,000 tests.  Several machines side by
side need a fraction of that.

Which tests run is decided before (``scripts/ci_select_tests.py``): all of them, or those
that a change needs.  Of these nothing gets lost.  Every part lists the WHOLE suite as
pytest finds it, keeps its own share of the chosen tests and writes down what it ran.  The
job ``test (pytest)`` then compares the lists (``check``): a chosen test that no part ran,
or that two parts ran, turns the build red, just like a failed one.

As a pytest plugin, for one part::

    python -m pytest -p scripts.ci_test_parts --ci-part=3/10 --ci-selection="$SELECTION"
        --ci-record=ci-parts

As a command::

    python scripts/ci_test_parts.py check ci-parts --selection "$SELECTION"
    python scripts/ci_test_parts.py learn run-1 [run-2 ...]

SELECTION is what the choice wrote, for example
``{"everything": false, "files": ["tests/test_a.py"], "rules": ["tests/test_b.py::test_x"]}``.

``ci_test_seconds.json`` beside this script holds measured seconds.  They decide how many
machines a change gets and how EVEN the parts are, never whether a test runs: a test that
was never measured gets an assumed time.  When ``check`` says that one part takes much
longer than the others, fetch the records of a few runs of the whole suite, each into its
own folder, and ``learn``::

    gh run download <run id> --pattern "tests-part-*" --dir run-1
"""

from __future__ import annotations

import argparse
import json
import statistics
import sys
from collections import Counter, defaultdict
from collections.abc import Iterable, Sequence
from pathlib import Path
from typing import Any

import pytest

SECONDS_FILE = Path(__file__).with_name("ci_test_seconds.json")

# A test file stays in one part.  Only a file that takes longer than this is shared
# between parts, in runs of neighbouring tests of about this many seconds.
SLICE_SECONDS = 90.0
# Tests at least this slow are remembered one by one, the others as their file's sum.
SLOW_TEST_SECONDS = 3.0
# Assumed for a test that was never measured (the suite's average is 0.3).
UNKNOWN_TEST_SECONDS = 0.5
# No test is free: otherwise all the quick ones would pile up in one part.
LEAST_TEST_SECONDS = 0.01
# ``check`` asks for a new measurement when the slowest part is this much over the average.
UNEVEN = 1.5


# ── Who runs what ────────────────────────────────────────────────────────────


def file_of(nodeid: str) -> str:
    return nodeid.split("::", 1)[0]


class Selection:
    """The tests that this run needs."""

    def __init__(self, text: str) -> None:
        told = json.loads(text)
        self.everything = told["everything"] is True
        self.files = frozenset(told["files"])
        self.rules = frozenset(told["rules"])

    def __contains__(self, nodeid: str) -> bool:
        if self.everything:
            return True
        file = file_of(nodeid)
        # tests/test_a.py::AClass::test_it[one::1] is the rule tests/test_a.py::test_it.
        name = nodeid.split("[", 1)[0].rsplit("::", 1)[-1]
        return file in self.files or bool({f"{file}::{name}", f"{file}::*"} & self.rules)


def expected_seconds(nodeids: Sequence[str], known: dict[str, dict[str, float]]) -> list[float]:
    """How long each test should take, from the last measurement."""
    slow, files = known.get("tests", {}), known.get("files", {})
    quick_ones = Counter(file_of(nodeid) for nodeid in nodeids if nodeid not in slow)
    seconds = []
    for nodeid in nodeids:
        name = file_of(nodeid)
        if nodeid in slow:
            guess = slow[nodeid]
        elif name in files:
            guess = files[name] / quick_ones[name]
        else:
            guess = UNKNOWN_TEST_SECONDS
        seconds.append(max(guess, LEAST_TEST_SECONDS))
    return seconds


def plan(nodeids: Sequence[str], parts: int, known: dict[str, dict[str, float]]) -> list[int]:
    """The part, 1 to ``parts``, of every test, in the order the tests are given.

    Longest piece first, each into the part that has the least to do so far.
    """
    seconds = expected_seconds(nodeids, known)
    pieces: list[list[int]] = []
    length: list[float] = []
    open_piece: dict[str, int] = {}
    for index, nodeid in enumerate(nodeids):
        name = file_of(nodeid)
        piece = open_piece.get(name)
        if piece is None or length[piece] >= SLICE_SECONDS:
            piece = open_piece[name] = len(pieces)
            pieces.append([])
            length.append(0.0)
        pieces[piece].append(index)
        length[piece] += seconds[index]

    load = [0.0] * parts
    part_of = [0] * len(nodeids)
    for piece in sorted(range(len(pieces)), key=lambda one: (-length[one], one)):
        lightest = min(range(parts), key=lambda part: (load[part], part))
        load[lightest] += length[piece]
        for index in pieces[piece]:
            part_of[index] = lightest + 1
    return part_of


def read_seconds(path: Path = SECONDS_FILE) -> dict[str, dict[str, float]]:
    known: dict[str, dict[str, float]] = json.loads(path.read_text(encoding="utf-8"))
    return known


# ── The pytest plugin ────────────────────────────────────────────────────────


def parse_part(text: str) -> tuple[int, int]:
    number, _, parts = text.partition("/")
    if not (number.isdecimal() and parts.isdecimal() and 1 <= int(number) <= int(parts)):
        raise pytest.UsageError(f"--ci-part takes N/OF with N from 1 to OF, not {text!r}")
    return int(number), int(parts)


def pytest_addoption(parser: pytest.Parser) -> None:
    group = parser.getgroup("ci-parts", "one part of the suite (scripts/ci_test_parts.py)")
    group.addoption("--ci-part", metavar="N/OF", help="run only this part, e.g. 3/10")
    group.addoption("--ci-selection", metavar="JSON", help="the tests to share between the parts")
    group.addoption("--ci-record", metavar="FOLDER", help="write down there what this part ran")


def pytest_configure(config: pytest.Config) -> None:
    options = [config.getoption(f"--ci-{name}") for name in ("part", "selection", "record")]
    if options == [None, None, None]:
        return
    if not all(options):
        raise pytest.UsageError("--ci-part, --ci-selection and --ci-record belong together")
    text, selection, folder = options
    here = config.invocation_params.dir
    if config.inipath is None or not config.inipath.parent.samefile(here):
        # Seen on GitHub: `--ci-record FOLDER` in two words. pytest looks for the settings before
        # it knows this option, and took the folder for the place of the suite.
        raise pytest.UsageError(
            f"the pytest settings of {here} are not in force (found: {config.inipath}): "
            "write --ci-record=FOLDER in one word"
        )
    try:
        chosen = Selection(selection)
    except (ValueError, TypeError, KeyError) as error:
        raise pytest.UsageError(f"--ci-selection cannot be read: {error!r}") from error
    part = OnePart(*parse_part(text), chosen, Path(folder))
    config.pluginmanager.register(part, "ci-one-part")


class OnePart:
    """Keeps this part's tests and records what became of each."""

    def __init__(self, number: int, parts: int, selection: Selection, folder: Path) -> None:
        self.number, self.parts, self.selection, self.folder = number, parts, selection, folder
        self.collected: list[str] = []
        self.ran: dict[str, dict[str, Any]] = {}

    # Last, after every other plugin has put the tests into their final order.
    @pytest.hookimpl(trylast=True)
    def pytest_collection_modifyitems(
        self, config: pytest.Config, items: list[pytest.Item]
    ) -> None:
        self.collected = [item.nodeid for item in items]
        chosen = [item for item in items if item.nodeid in self.selection]
        part_of = plan([item.nodeid for item in chosen], self.parts, read_seconds())
        mine = [item for item, part in zip(chosen, part_of, strict=True) if part == self.number]
        kept = {id(item) for item in mine}
        config.hook.pytest_deselected(items=[item for item in items if id(item) not in kept])
        items[:] = mine

    def pytest_runtest_logreport(self, report: pytest.TestReport) -> None:
        test = self.ran.setdefault(report.nodeid, {"outcome": "passed", "seconds": 0.0})
        test["seconds"] = round(test["seconds"] + report.duration, 3)
        if report.failed or (report.skipped and test["outcome"] == "passed"):
            test["outcome"] = report.outcome

    def pytest_sessionfinish(self) -> None:
        self.folder.mkdir(parents=True, exist_ok=True)
        record = {
            "part": self.number,
            "parts": self.parts,
            "collected": self.collected,
            "ran": self.ran,
        }
        path = self.folder / f"part-{self.number}.json"
        path.write_text(json.dumps(record), encoding="utf-8")


# ── After all the parts ──────────────────────────────────────────────────────


def read_records(folder: Path) -> list[dict[str, Any]]:
    # Also from folders below it: `gh run download` makes one for each part.
    paths = sorted(folder.rglob("part-*.json"))
    records = [json.loads(path.read_text(encoding="utf-8")) for path in paths]
    return sorted(records, key=lambda record: record["part"])


def complete(records: Sequence[dict[str, Any]]) -> bool:
    """Whether these are the parts 1 to N of one run, once each."""
    numbers = [(record["part"], record["parts"]) for record in records]
    return numbers == [(part + 1, len(records)) for part in range(len(records))]


def problems(records: Sequence[dict[str, Any]], selection: Selection) -> list[str]:
    """Everything that is wrong with the parts together; empty when nothing is."""
    if not records:
        return ["no part left a record"]
    found = []
    if not complete(records):
        found.append(
            f"expected the parts 1 to {records[0]['parts']} once each, got "
            + ", ".join(f"{record['part']}/{record['parts']}" for record in records)
        )
    suite = records[0]["collected"]
    chosen = [nodeid for nodeid in suite if nodeid in selection]
    if not chosen:
        found.append("not one test of the suite is chosen")
    for record in records[1:]:
        if record["collected"] != suite:
            found.append(
                f"part {record['part']} found other tests, or another order, than part "
                f"{records[0]['part']}: "
                + some(set(record["collected"]) ^ set(suite), "the same tests in another order")
            )
    times = Counter(nodeid for record in records for nodeid in record["ran"])
    for text, tests in (
        ("no part ran", [nodeid for nodeid in chosen if not times[nodeid]]),
        ("more than one part ran", [nodeid for nodeid, count in times.items() if count > 1]),
        ("ran without being chosen", set(times) - set(chosen)),
        ("failed", [n for r in records for n, t in r["ran"].items() if t["outcome"] == "failed"]),
    ):
        if tests:
            found.append(f"{len(tests)} tests {text}: {some(tests)}")
    return found


def some(names: Iterable[str], nothing: str = "") -> str:
    ordered = sorted(names)
    more = f" and {len(ordered) - 10} more" if len(ordered) > 10 else ""
    return ", ".join(ordered[:10]) + more if ordered else nothing


def check(folder: Path, selection: Selection) -> int:
    records = read_records(folder)
    found = problems(records, selection)
    outcomes = Counter(test["outcome"] for record in records for test in record["ran"].values())
    suite = records[0]["collected"] if records else []
    chosen = sum(nodeid in selection for nodeid in suite)
    print(
        f"{len(records)} parts, {'the whole suite' if selection.everything else 'a short test'}, "
        f"{chosen} of {len(suite)} tests: "
        + ", ".join(f"{outcomes[name]} {name}" for name in ("passed", "skipped", "failed"))
    )
    minutes = {
        record["part"]: sum(test["seconds"] for test in record["ran"].values()) / 60
        for record in records
    }
    print("minutes of tests per part: " + ", ".join(f"{m:.1f}" for m in minutes.values()))
    uneven = minutes and max(minutes.values()) > UNEVEN * statistics.mean(minutes.values())
    if uneven and selection.everything:
        print(
            "note: the slowest part takes much longer than the average. If that is so in several"
            " runs, measure again: see `learn` in scripts/ci_test_parts.py"
        )
    for problem in found:
        print(f"PROBLEM: {problem}")
    print("every chosen test ran exactly once and none failed" if not found else "NOT ALL GOOD")
    return 1 if found else 0


def learn(folders: Sequence[Path], path: Path = SECONDS_FILE) -> int:
    """The middle value of every test's seconds: GitHub's machines are not equally fast."""
    measured: dict[str, list[float]] = defaultdict(list)
    for folder in folders:
        records = read_records(folder)
        ran = {nodeid for record in records for nodeid in record["ran"]}
        # The new times replace the old ones, so what is missing here would lose its time.
        if not records or not complete(records) or ran != set(records[0]["collected"]):
            print(f"{folder} does not hold a run of the whole suite; the old times stay")
            return 1
        for record in records:
            for nodeid, test in record["ran"].items():
                measured[nodeid].append(test["seconds"])
    middle = {nodeid: statistics.median(values) for nodeid, values in measured.items()}
    slow = {nodeid: round(s, 1) for nodeid, s in middle.items() if s >= SLOW_TEST_SECONDS}
    files: dict[str, float] = defaultdict(float)
    for nodeid, seconds in middle.items():
        files[file_of(nodeid)] += 0.0 if nodeid in slow else seconds
    known = {
        "files": {name: round(files[name], 1) for name in sorted(files)},
        "tests": {nodeid: slow[nodeid] for nodeid in sorted(slow)},
    }
    path.write_text(json.dumps(known, indent=1, ensure_ascii=True) + "\n", encoding="utf-8")
    print(f"{len(files)} files and {len(slow)} slow tests written to {path.name}")
    return 0


def main(arguments: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="See the text at the top of this script.")
    commands = parser.add_subparsers(dest="command", required=True)
    checking = commands.add_parser("check")
    checking.add_argument("folder", type=Path)
    checking.add_argument("--selection", type=Selection, required=True)
    commands.add_parser("learn").add_argument("folder", type=Path, nargs="+")
    options = parser.parse_args(arguments)
    if options.command == "check":
        return check(options.folder, options.selection)
    return learn(options.folder)


if __name__ == "__main__":
    sys.exit(main())
