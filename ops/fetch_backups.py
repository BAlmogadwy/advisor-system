"""Fetch the server's backups to this computer.

    python fetch_backups.py <user@server> <key file> <folder>

Windows' task scheduler starts it every night ("Backups and messages" in RELEASE_RUNBOOK.md).
Every file is compared with the SHA-256 that the server wrote down when it had proven the
backup. Then the server hears which one is here; when nothing was fetched for three days, it
writes to the owner.
"""

from __future__ import annotations

import hashlib
import json
import re
import subprocess
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import IO, Any

THERE = "/home/ubuntu/ovh-migration/private/nightly"
CARETAKER = "/opt/advisor-caretaker/caretaker.py"
NAME = re.compile(r"advisor-(\d{8}T\d{6})Z")
KEEP_DAYS, KEEP_AT_LEAST = 30, 7


def ask(server: str, key: str, command: str, into: IO[bytes] | None = None) -> bytes:
    words = ["ssh", "-i", key, "-o", "BatchMode=yes", "-o", "ConnectTimeout=20"]
    words += ["-o", "ServerAliveInterval=15", server, command]
    no_window = getattr(subprocess, "CREATE_NO_WINDOW", 0)  # Windows only
    done = subprocess.run(
        words,
        stdin=subprocess.DEVNULL,
        stdout=into or subprocess.PIPE,
        stderr=subprocess.PIPE,
        timeout=900,
        creationflags=no_window,
    )
    if done.returncode:
        why = done.stderr.decode(errors="replace").strip().splitlines()
        raise OSError(f"the server refused ({done.returncode}): {why[-1] if why else 'no reason'}")
    return done.stdout or b""


def files_of(one: dict[str, Any]) -> list[tuple[str, str]]:
    name = one["name"]
    return [(f"{name}.pgdump", one["sha256"]), (f"{name}-setup.tar.gz", one["setup_sha256"])]


def whole(path: Path, sha256: str) -> bool:
    return path.is_file() and hashlib.sha256(path.read_bytes()).hexdigest() == sha256


def clean_up(folder: Path, listed: set[str], at: datetime) -> None:
    """Drop what is older than 30 days, but never the newest seven, nor what the server still has."""
    here = sorted(path.stem for path in folder.glob("advisor-*.json") if NAME.fullmatch(path.stem))
    for name in here[:-KEEP_AT_LEAST]:
        made = datetime.strptime(name, "advisor-%Y%m%dT%H%M%SZ").replace(tzinfo=UTC)
        if name not in listed and at - made > timedelta(days=KEEP_DAYS):
            for path in folder.glob(f"{name}*"):
                path.unlink()


def fetch(server: str, key: str, folder: Path) -> str:
    folder.mkdir(parents=True, exist_ok=True)
    lines = ask(server, key, f"cat {THERE}/advisor-*.json").decode().splitlines()
    there = [one for one in map(json.loads, lines) if NAME.fullmatch(one["name"])]
    if not there:
        raise ValueError("the server shows no backup")
    there.sort(key=lambda one: one["name"], reverse=True)
    newest, fetched = there[0]["name"], 0
    for one in there:  # the newest first: an old one that is damaged must not stand in its way
        for file, sha256 in files_of(one):
            if whole(folder / file, sha256):
                continue
            part = folder / f"{file}.part"
            with part.open("wb") as into:
                ask(server, key, f"cat {THERE}/{file}", into)
            if not whole(part, sha256):
                raise ValueError(f"{file} did not arrive whole")
            part.replace(folder / file)
            fetched += 1
        (folder / f"{one['name']}.json").write_text(json.dumps(one), encoding="utf-8")
        if one["name"] == newest:
            ask(server, key, f"python3 {CARETAKER} copied {newest}")
    clean_up(folder, {one["name"] for one in there}, datetime.now(UTC))
    return f"{fetched} new files, the newest backup here is {newest}"


def main(words: list[str]) -> int:
    if len(words) != 3:
        print(__doc__, file=sys.stderr)
        return 2
    folder = Path(words[2])
    try:
        line, code = fetch(words[0], words[1], folder), 0
    except (OSError, ValueError, KeyError, subprocess.SubprocessError) as error:
        line, code = f"FAILED: {error}", 1
    print(line)
    if folder.is_dir():
        log = folder / "fetch.log"
        before = log.read_text(encoding="utf-8").splitlines() if log.is_file() else []
        entry = f"{datetime.now():%Y-%m-%d %H:%M} {line}"
        log.write_text("\n".join([*before[-400:], entry]) + "\n", encoding="utf-8")
    return code


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
