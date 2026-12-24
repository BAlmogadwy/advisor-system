"""The tests run on GitHub in parts: none may lose a test, and a lost one must be seen."""

from __future__ import annotations

import json
import os
import random
import subprocess
import sys
from collections import Counter
from pathlib import Path

import pytest

from scripts import ci_test_parts

PROJECT_ROOT = Path(__file__).resolve().parents[1]
NOTHING_KNOWN: dict[str, dict[str, float]] = {"files": {}, "tests": {}}
EVERYTHING = '{"everything": true, "files": [], "rules": []}'


def _only(files: tuple[str, ...] = (), rules: tuple[str, ...] = ()) -> str:
    return json.dumps({"everything": False, "files": files, "rules": rules})


def _check(folder: Path, selection: str = EVERYTHING) -> int:
    return ci_test_parts.main(["check", str(folder), "--selection", selection])


# ── Who runs what ────────────────────────────────────────────────────────────


@pytest.mark.parametrize("parts", [1, 2, 7, 10])
def test_every_test_gets_exactly_one_part_whatever_was_measured(parts) -> None:
    chance = random.Random(parts)
    nodeids = [f"tests/test_{n % 60}.py::test_{n}" for n in range(1500)]
    chance.shuffle(nodeids)
    known = {
        # Half of the files were never measured, and one that was is gone.
        "files": {f"tests/test_{n}.py": chance.random() * 400 for n in range(30)}
        | {"tests/test_gone.py": 50.0},
        "tests": {nodeid: chance.random() * 200 for nodeid in nodeids[:40]},
    }

    part_of = ci_test_parts.plan(nodeids, parts, known)

    assert len(part_of) == len(nodeids)
    assert set(part_of) == set(range(1, parts + 1))
    assert ci_test_parts.plan(nodeids, parts, known) == part_of


def test_a_file_stays_whole_unless_it_is_slow() -> None:
    quick = [f"tests/test_quick.py::test_{n}" for n in range(30)]
    slow = [f"tests/test_slow.py::test_{n}" for n in range(40)]
    fill = [f"tests/test_fill_{n}.py::test_it" for n in range(200)]
    known = {
        "files": {"tests/test_quick.py": 80.0, "tests/test_slow.py": 400.0}
        | {f"tests/test_fill_{n}.py": 5.0 for n in range(200)},
        "tests": {},
    }
    nodeids = quick + slow + fill

    part_of = dict(zip(nodeids, ci_test_parts.plan(nodeids, 5, known), strict=True))

    assert len({part_of[nodeid] for nodeid in quick}) == 1
    # 400 s in pieces of 90 s, each of neighbours: ten seconds a test, so nine in a piece.
    pieces = [part_of[nodeid] for nodeid in slow]
    assert len(set(pieces)) > 1
    for start in range(0, 40, 9):
        assert len(set(pieces[start : start + 9])) == 1


def test_the_parts_are_even_when_the_times_are_right() -> None:
    chance = random.Random(3)
    files = {f"tests/test_{n}.py": chance.expovariate(1 / 10) for n in range(600)}
    files["tests/test_0.py"] = 700.0
    nodeids = [f"{name}::test_{n}" for name in files for n in range(20)]
    known = {"files": files, "tests": {}}

    load: Counter[int] = Counter()
    for part, seconds in zip(
        ci_test_parts.plan(nodeids, 10, known),
        ci_test_parts.expected_seconds(nodeids, known),
        strict=True,
    ):
        load[part] += seconds

    assert max(load.values()) < 1.02 * sum(load.values()) / 10


def test_a_slow_test_counts_with_its_own_time_and_not_twice() -> None:
    nodeids = ["tests/test_a.py::test_slow", "tests/test_a.py::test_1", "tests/test_a.py::test_2"]
    known = {"files": {"tests/test_a.py": 1.0}, "tests": {"tests/test_a.py::test_slow": 30.0}}

    assert ci_test_parts.expected_seconds(nodeids, known) == [30.0, 0.5, 0.5]


@pytest.mark.parametrize("text", ["0/3", "4/3", "3", "a/3", "3/", "/3", "-1/3", "1/3/3", ""])
def test_a_wrong_part_is_refused(text) -> None:
    with pytest.raises(pytest.UsageError):
        ci_test_parts.parse_part(text)


# ── Real runs ────────────────────────────────────────────────────────────────


def _run_parts(
    folder: Path, parts: int, extra: tuple[str, ...] = (), selection: str = EVERYTHING
) -> tuple[Path, list[int]]:
    """Run the little suite in ``folder`` in parts, all at once, as GitHub does."""
    (folder / "pytest.ini").write_text("[pytest]\naddopts = --maxfail=1\n", encoding="utf-8")
    # As there: a folder somewhere else, and it exists already.
    results = folder.parent / f"{folder.name}-results"
    results.mkdir()
    environment = os.environ | {"PYTHONPATH": str(PROJECT_ROOT)}
    command = [sys.executable, "-m", "pytest", "--maxfail=0", "-q", "-p", "no:django"]
    command += ["-p", "no:cacheprovider", "-p", "scripts.ci_test_parts", *extra]
    command += [f"--ci-selection={selection}"]
    running = [
        subprocess.Popen(  # noqa: S603
            [*command, f"--ci-part={part}/{parts}", f"--ci-record={results}"],
            cwd=folder,
            env=environment,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        for part in range(1, parts + 1)
    ]
    return results, [one.wait(timeout=120) for one in running]


@pytest.fixture
def little_suite(tmp_path) -> Path:
    for name in ("a", "b", "c", "d", "e", "f"):
        (tmp_path / f"test_{name}.py").write_text(
            "import pytest\n\n"
            "@pytest.mark.parametrize('value', ['x y', 'ä', '[1]::2'])\n"
            "def test_value(value):\n    assert value\n\n"
            "@pytest.mark.skip\n"
            "def test_not_here():\n    raise AssertionError\n",
            encoding="utf-8",
        )
    return tmp_path


def test_parts_together_run_the_whole_suite_once(little_suite, capsys) -> None:
    results, codes = _run_parts(little_suite, 3)

    assert codes == [0, 0, 0]
    records = ci_test_parts.read_records(results)
    assert [len(record["collected"]) for record in records] == [24, 24, 24]
    # Named from the folder of the suite, as `ci_test_seconds.json` names them.
    assert {nodeid.split("::")[0] for nodeid in records[0]["collected"]} == {
        f"test_{name}.py" for name in "abcdef"
    }
    # Every part had something to do, and nobody did it twice.
    assert sorted(len(record["ran"]) for record in records) == [8, 8, 8]
    assert _check(results) == 0
    printed = capsys.readouterr().out
    assert "3 parts, the whole suite, 24 of 24 tests: 18 passed, 6 skipped, 0 failed" in printed


def test_a_short_test_runs_what_is_chosen_and_nothing_else(little_suite, capsys) -> None:
    (little_suite / "test_g.py").write_text(
        "import pytest\n\n"
        "class TestPages:\n"
        "    @pytest.mark.parametrize('value', ['one', 'x::test_other[y]'])\n"
        "    def test_every_page(self, value):\n        pass\n\n"
        "    def test_other(self):\n        pass\n",
        encoding="utf-8",
    )
    selection = _only(
        ("test_a.py",), ("test_b.py::test_not_here", "test_c.py::*", "test_g.py::test_every_page")
    )

    results, codes = _run_parts(little_suite, 2, selection=selection)

    assert codes == [0, 0]
    records = ci_test_parts.read_records(results)
    # Both still listed all there is: a test file that cannot be loaded is seen in any run.
    assert [len(record["collected"]) for record in records] == [27, 27]
    ran = [nodeid.split("[")[0] for record in records for nodeid in record["ran"]]
    assert sorted(ran) == sorted(
        ["test_a.py::test_value"] * 3
        + ["test_a.py::test_not_here", "test_b.py::test_not_here"]
        + ["test_c.py::test_value"] * 3
        + ["test_c.py::test_not_here"]
        + ["test_g.py::TestPages::test_every_page"] * 2
    )
    assert _check(results, selection) == 0
    printed = capsys.readouterr().out
    assert "2 parts, a short test, 11 of 27 tests: 8 passed, 3 skipped, 0 failed" in printed
    # The same records are not good enough for the whole suite, or for another choice.
    assert _check(results) == 1
    assert "PROBLEM: 16 tests no part ran" in capsys.readouterr().out
    assert _check(results, _only(("test_a.py",))) == 1
    assert "PROBLEM: 7 tests ran without being chosen" in capsys.readouterr().out


def test_a_failure_does_not_hide_the_next_and_turns_the_check_red(little_suite, capsys) -> None:
    for name in ("one", "two"):
        (little_suite / f"test_red_{name}.py").write_text(
            "import pytest\n\n"
            "@pytest.fixture\ndef broken():\n    yield\n    raise RuntimeError\n\n"
            "def test_fails():\n    raise AssertionError\n\n"
            "def test_cleans_up_badly(broken):\n    pass\n",
            encoding="utf-8",
        )

    results, codes = _run_parts(little_suite, 2)

    assert 1 in codes
    assert _check(results) == 1
    printed = capsys.readouterr().out
    assert "18 passed, 6 skipped, 4 failed" in printed
    assert "PROBLEM: 4 tests failed" in printed


def test_a_run_that_stops_early_is_seen(little_suite, capsys) -> None:
    (little_suite / "test_0.py").write_text("def test_no():\n    assert False\n", encoding="utf-8")

    results, _codes = _run_parts(little_suite, 1, extra=("--maxfail=1",))

    assert _check(results) == 1
    assert "PROBLEM: 24 tests no part ran" in capsys.readouterr().out


def test_preparing_and_tidying_up_count_as_the_tests_time(tmp_path) -> None:
    (tmp_path / "test_slow.py").write_text(
        "import time\n\nimport pytest\n\n"
        "@pytest.fixture\ndef thing():\n    time.sleep(0.2)\n    yield\n    time.sleep(0.2)\n\n"
        "def test_it(thing):\n    time.sleep(0.2)\n",
        encoding="utf-8",
    )

    results, codes = _run_parts(tmp_path, 1)

    assert codes == [0]
    assert ci_test_parts.read_records(results)[0]["ran"]["test_slow.py::test_it"]["seconds"] > 0.55


@pytest.mark.parametrize(
    ("options", "words"),
    [
        (["--ci-part=1/2"], "belong together"),
        (["--ci-record=somewhere"], "belong together"),
        (["--ci-part=1/2", "--ci-record=somewhere"], "belong together"),
        (["--ci-part=1/2", "--ci-record=somewhere", "--ci-selection="], "belong together"),
        (["--ci-part=1/2", "--ci-record=somewhere", "--ci-selection={"], "cannot be read"),
        (["--ci-part=1/2", "--ci-record=somewhere", "--ci-selection={}"], "cannot be read"),
        # In two words pytest looks for the suite, and for its settings, in that folder.
        (
            ["--ci-part=1/2", f"--ci-selection={EVERYTHING}", "--ci-record", "RESULTS"],
            "are not in force",
        ),
    ],
)
def test_wrong_options_are_an_error_and_not_a_different_run(
    little_suite, tmp_path_factory, options, words
) -> None:
    (little_suite / "pytest.ini").write_text("[pytest]\n", encoding="utf-8")
    results = str(tmp_path_factory.mktemp("results"))
    options = [results if option == "RESULTS" else option for option in options]
    ended = subprocess.run(  # noqa: S603
        [sys.executable, "-m", "pytest", "-p", "no:django", "-p", "scripts.ci_test_parts"]
        + options,
        cwd=little_suite,
        env=os.environ | {"PYTHONPATH": str(PROJECT_ROOT)},
        capture_output=True,
        text=True,
        timeout=120,
    )

    assert ended.returncode == pytest.ExitCode.USAGE_ERROR
    assert words in ended.stderr


# ── The comparison at the end ────────────────────────────────────────────────


def _record(part: int, parts: int, ran: dict[str, str], suite: list[str]) -> dict:
    tests = {nodeid: {"outcome": outcome, "seconds": 1.0} for nodeid, outcome in ran.items()}
    return {"part": part, "parts": parts, "collected": suite, "ran": tests}


SUITE = ["t.py::a", "t.py::b", "t.py::c"]
GOOD = [
    _record(1, 2, {"t.py::a": "passed", "t.py::b": "skipped"}, SUITE),
    _record(2, 2, {"t.py::c": "passed"}, SUITE),
]


@pytest.mark.parametrize(
    ("records", "words"),
    [
        ([], "no part left a record"),
        (GOOD[:1], "expected the parts 1 to 2 once each, got 1/2"),
        (GOOD[1:], "expected the parts 1 to 2 once each, got 2/2"),
        ([GOOD[0], GOOD[0], GOOD[1]], "expected the parts 1 to 2 once each"),
        ([GOOD[0], _record(2, 3, {"t.py::c": "passed"}, SUITE)], "got 1/2, 2/3"),
        ([_record(1, 1, {}, [])], "not one test of the suite is chosen"),
        ([GOOD[0], _record(2, 2, {}, SUITE)], "1 tests no part ran: t.py::c"),
        (
            [GOOD[0], _record(2, 2, {"t.py::c": "passed", "t.py::a": "passed"}, SUITE)],
            "1 tests more than one part ran: t.py::a",
        ),
        (
            [GOOD[0], _record(2, 2, {"t.py::c": "passed", "t.py::x": "passed"}, SUITE)],
            "1 tests ran without being chosen: t.py::x",
        ),
        ([GOOD[0], _record(2, 2, {"t.py::c": "failed"}, SUITE)], "1 tests failed: t.py::c"),
        (
            [GOOD[0], _record(2, 2, {"t.py::c": "passed"}, [*SUITE, "t.py::new"])],
            "part 2 found other tests, or another order, than part 1: t.py::new",
        ),
        (
            [GOOD[0], _record(2, 2, {"t.py::c": "passed"}, SUITE[::-1])],
            "part 2 found other tests, or another order, than part 1: the same tests in",
        ),
    ],
)
def test_whatever_is_wrong_with_the_parts_is_named(records, words) -> None:
    whole_suite = ci_test_parts.Selection(EVERYTHING)
    assert ci_test_parts.problems(GOOD, whole_suite) == []
    found = ci_test_parts.problems(records, whole_suite)
    assert any(words in problem for problem in found), found


def test_a_choice_that_fits_no_test_is_red() -> None:
    records = [_record(1, 1, {}, SUITE)]
    for selection in (_only(), _only(("gone.py",)), _only((), ("t.py::gone",))):
        assert ci_test_parts.problems(records, ci_test_parts.Selection(selection)) == [
            "not one test of the suite is chosen"
        ]


def test_the_check_wants_to_know_what_was_chosen(tmp_path) -> None:
    for wrong in ([], ["--selection", ""], ["--selection", "nothing"]):
        with pytest.raises(SystemExit) as ended:
            ci_test_parts.main(["check", str(tmp_path), *wrong])
        assert ended.value.code == 2


def test_a_folder_without_records_is_red(tmp_path, capsys) -> None:
    assert _check(tmp_path) == 1
    assert "no part left a record" in capsys.readouterr().out


def test_an_uneven_run_asks_for_a_new_measurement(tmp_path, capsys) -> None:
    for record in GOOD:
        path = tmp_path / f"part-{record['part']}.json"
        path.write_text(json.dumps(record), encoding="utf-8")
    assert _check(tmp_path) == 0
    assert "measure again" not in capsys.readouterr().out

    slow = _record(1, 2, {"t.py::a": "passed", "t.py::b": "passed"}, SUITE)
    slow["ran"]["t.py::a"]["seconds"] = 300.0
    (tmp_path / "part-1.json").write_text(json.dumps(slow), encoding="utf-8")
    assert _check(tmp_path) == 0
    assert "measure again" in capsys.readouterr().out
    # Few tests are never even.
    assert _check(tmp_path, _only(("t.py",))) == 0
    assert "measure again" not in capsys.readouterr().out


# ── The measured times ───────────────────────────────────────────────────────


def test_learn_takes_the_middle_of_several_runs(tmp_path) -> None:
    for run, factor in (("one", 1.0), ("two", 10.0), ("three", 1.2)):
        record = _record(1, 1, dict.fromkeys(SUITE, "passed"), SUITE)
        for nodeid, seconds in zip(SUITE, (0.5, 1.0, 20.0), strict=True):
            record["ran"][nodeid]["seconds"] = seconds * factor
        (tmp_path / run).mkdir()
        (tmp_path / run / "part-1.json").write_text(json.dumps(record), encoding="utf-8")
    target = tmp_path / "seconds.json"

    folders = [tmp_path / run for run in ("one", "two", "three")]
    assert ci_test_parts.learn(folders, target) == 0

    assert ci_test_parts.read_seconds(target) == {
        "files": {"t.py": 1.8},
        "tests": {"t.py::c": 24.0},
    }


@pytest.mark.parametrize("parts", [(), (1,), (2,), (1, 1), (1, 1, 2)])
def test_learn_from_anything_but_one_whole_run_keeps_the_old_times(tmp_path, parts) -> None:
    for number, part in enumerate(parts):
        (tmp_path / f"run/{number}").mkdir(parents=True)
        record = json.dumps(GOOD[part - 1])
        (tmp_path / f"run/{number}/part-{part}.json").write_text(record, encoding="utf-8")
    target = tmp_path / "seconds.json"
    target.write_text("{}", encoding="utf-8")

    assert ci_test_parts.learn([tmp_path / "run"], target) == 1
    assert target.read_text(encoding="utf-8") == "{}"


def test_learn_from_a_short_test_keeps_the_old_times(tmp_path) -> None:
    record = _record(1, 1, {"t.py::a": "passed"}, SUITE)
    (tmp_path / "part-1.json").write_text(json.dumps(record), encoding="utf-8")
    target = tmp_path / "seconds.json"
    target.write_text("{}", encoding="utf-8")

    assert ci_test_parts.learn([tmp_path], target) == 1
    assert target.read_text(encoding="utf-8") == "{}"


def test_records_are_found_as_github_hands_them_out(tmp_path) -> None:
    """`gh run download` puts every part into a folder of its own."""
    for record in GOOD:
        folder = tmp_path / "run" / f"tests-part-{record['part']}"
        folder.mkdir(parents=True)
        (folder / f"part-{record['part']}.json").write_text(json.dumps(record), encoding="utf-8")

    assert _check(tmp_path / "run") == 0
    assert ci_test_parts.learn([tmp_path / "run"], tmp_path / "seconds.json") == 0


def test_the_committed_times_can_be_read() -> None:
    known = ci_test_parts.read_seconds()
    assert set(known) == {"files", "tests"}
    assert len(known["files"]) > 500
    assert all(seconds >= 0 for times in known.values() for seconds in times.values())
