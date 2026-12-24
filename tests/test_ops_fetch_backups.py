"""The owner's computer fetches the server's backups (ops/fetch_backups.py).

`ssh` is played by a small program that reads and writes a folder of this test.
"""

import hashlib
import json
import subprocess
import sys
from datetime import UTC, datetime, timedelta

import pytest

from ops import fetch_backups

SSH = """
import pathlib, re, sys
box = pathlib.Path(sys.argv[1]); command = sys.argv[-1]
with (box / "asked.txt").open("a") as asked: asked.write(command + chr(10))
if (box / "away").exists(): sys.exit("ssh: connect to host server port 22: timed out")
command = command.replace("/home/ubuntu/ovh-migration/private/nightly", str(box / "server"))
if command.startswith("python3 /opt/advisor-caretaker/caretaker.py copied "): sys.exit(0)
program, path = command.split(" ", 1)
assert program == "cat"
folder, pattern = re.fullmatch(r"(.*)[\\\\/]([^\\\\/]+)", path).groups()
found = sorted(pathlib.Path(folder).glob(pattern))
if not found: sys.exit("cat: no such file")
for one in found: sys.stdout.buffer.write(one.read_bytes())
"""


@pytest.fixture
def box(tmp_path, monkeypatch):
    (tmp_path / "server").mkdir()
    (tmp_path / "ssh.py").write_text(SSH)
    real = subprocess.run

    def run(words, **how):
        assert words[:3] == ["ssh", "-i", "key"] and "BatchMode=yes" in words
        return real([sys.executable, str(tmp_path / "ssh.py"), str(tmp_path), *words], **how)

    monkeypatch.setattr(fetch_backups.subprocess, "run", run)
    return tmp_path


def on_server(box, day):
    """One proven backup of so many days ago."""
    name = f"advisor-{datetime.now(UTC) - timedelta(days=day):%Y%m%dT%H%M%SZ}"
    dump, setup = f"dump {day}\n\r\n\0".encode(), f"setup {day}".encode()
    (box / f"server/{name}.pgdump").write_bytes(dump)
    (box / f"server/{name}-setup.tar.gz").write_bytes(setup)
    sums = {"sha256": hashlib.sha256(dump), "setup_sha256": hashlib.sha256(setup)}
    one = {"name": name, **{key: value.hexdigest() for key, value in sums.items()}}
    (box / f"server/{name}.json").write_text(json.dumps(one) + "\n")
    return name


def fetch(box):
    return fetch_backups.main(["ubuntu@server", "key", str(box / "here")])


def names(box):
    return sorted(path.name for path in (box / "here").iterdir() if path.name != "fetch.log")


def asked(box):
    path = box / "asked.txt"
    lines = path.read_text().splitlines() if path.exists() else []
    path.unlink(missing_ok=True)
    return lines


def test_every_night_the_new_backup_comes_here_and_the_server_hears_of_it(box, capsys):
    old, new = on_server(box, 1), on_server(box, 0)
    assert fetch(box) == 0
    assert names(box) == sorted(
        f"{name}{ending}" for name in (old, new) for ending in (".pgdump", "-setup.tar.gz", ".json")
    )
    for path in (box / "server").iterdir():
        if path.suffix != ".json":
            assert (box / "here" / path.name).read_bytes() == path.read_bytes()
    said = f"python3 /opt/advisor-caretaker/caretaker.py copied {new}"
    commands = asked(box)
    assert commands.count(said) == 1
    assert commands.index(said) < next(i for i, one in enumerate(commands) if old in one)
    assert f"4 new files, the newest backup here is {new}" in capsys.readouterr().out
    assert fetch(box) == 0  # the second time nothing travels, but the server hears of it again
    assert len(asked(box)) == 2


def test_a_file_that_changed_on_the_way_or_here_is_not_taken(box, capsys):
    name = on_server(box, 0)
    dump = box / f"server/{name}.pgdump"
    good = dump.read_bytes()
    dump.write_bytes(good[:-1])
    assert fetch(box) == 1
    assert f"FAILED: {name}.pgdump did not arrive whole" in capsys.readouterr().out
    assert not [one for one in names(box) if not one.endswith(".part")]
    assert not [one for one in asked(box) if "copied" in one]  # so the server's caretaker writes
    dump.write_bytes(good)
    assert fetch(box) == 0
    (box / f"here/{name}.pgdump").write_bytes(b"damaged on this disk")
    assert fetch(box) == 0
    assert (box / f"here/{name}.pgdump").read_bytes() == good


def test_an_old_damaged_backup_does_not_stand_in_the_way_of_the_new_one(box):
    old, new = on_server(box, 1), on_server(box, 0)
    (box / f"server/{old}.pgdump").write_bytes(b"damaged")
    assert fetch(box) == 1
    assert (box / f"here/{new}.pgdump").exists() and (box / f"here/{new}.json").exists()
    assert [one for one in asked(box) if "copied" in one]


@pytest.mark.parametrize(
    ("days", "stay"),
    [
        ([0, 1, 2, 3, 4, 5, 6, 29, 31, 40], [0, 1, 2, 3, 4, 5, 6, 29]),
        ([31, 32, 33, 34, 35, 36, 37, 38, 39], [31, 32, 33, 34, 35, 36, 37]),
    ],
    ids=["thirty days", "never the last seven"],
)
def test_what_the_server_deleted_goes_later_here(box, days, stay):
    made = {day: on_server(box, day) for day in days}
    assert fetch(box) == 0
    assert len(names(box)) == 3 * len(days)  # nothing goes while the server still has it
    for day in days[1:]:
        for path in (box / "server").glob(f"{made[day]}*"):
            path.unlink()
    (box / "here/notes.txt").write_text("mine")
    assert fetch(box) == 0
    assert [day for day in days if f"{made[day]}.json" in names(box)] == stay
    assert len(names(box)) == 3 * len(stay) + 1 and "notes.txt" in names(box)


def test_a_server_that_empties_its_folder_empties_nothing_here(box, capsys):
    name = on_server(box, 40)
    assert fetch(box) == 0
    for path in (box / "server").iterdir():
        path.unlink()
    assert fetch(box) == 1
    assert f"{name}.pgdump" in names(box)
    (box / "away").touch()
    assert fetch(box) == 1
    out = capsys.readouterr().out
    assert "the server refused (1): cat: no such file" in out
    assert "the server refused (1): ssh: connect to host server port 22: timed out" in out
    log = (box / "here/fetch.log").read_text(encoding="utf-8").splitlines()
    assert ["FAILED" in line for line in log] == [False, True, True]


def test_a_name_from_the_server_cannot_leave_the_folder(box, capsys):
    name = on_server(box, 0)
    path = box / f"server/{name}.json"
    path.write_text(path.read_text().replace(name, "../../evil"))
    assert fetch(box) == 1
    assert "FAILED: the server shows no backup" in capsys.readouterr().out
    assert names(box) == [] and len(asked(box)) == 1


def test_it_says_how_it_is_used(capsys):
    assert fetch_backups.main([]) == 2
    assert "python fetch_backups.py <user@server> <key file> <folder>" in capsys.readouterr().err
