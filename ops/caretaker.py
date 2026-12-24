#!/usr/bin/env python3
"""The caretaker of the server: a proven backup every night, a message when something is wrong.

It runs on the server itself, next to the site's containers, and needs nothing but Python:

    caretaker.py backup          copy the database, restore the copy, compare every table
    caretaker.py watch           look at everything; write to the owner what is new or solved
    caretaker.py status          the same look, printed: nothing is sent, nothing is remembered
    caretaker.py message TEXT    send one message, to see that messages arrive
    caretaker.py copied NAME     said by the owner's computer: it holds this backup now

"Backups and messages" in RELEASE_RUNBOOK.md tells how to install it and how to go back to a
backup. Each setting below can be set as CARETAKER_<NAME>; only the address for the messages
(CARETAKER_MAIL_TO) has to be, in /etc/advisor-caretaker.env.
"""

from __future__ import annotations

import contextlib
import hashlib
import http.client
import io
import json
import os
import re
import shlex
import shutil
import signal
import socket
import ssl
import subprocess
import sys
import tarfile
import threading
import time
from collections.abc import Callable, Collection, Iterator
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path
from typing import Any

try:
    import fcntl
except ImportError:  # Windows, where only the tests run
    fcntl = None  # type: ignore[assignment]


def setting(name: str, default: str) -> str:
    return os.environ.get(f"CARETAKER_{name}", default)


SERVER = Path(setting("SERVER", "/home/ubuntu/ovh-migration"))
HOME = Path(setting("HOME", str(SERVER / "private/nightly")))
#: What was told already. It lies in the server's memory: a full disk must not stop a message.
STATE = Path(setting("STATE", "/run/advisor-caretaker/state.json"))
DOCKER = shlex.split(setting("DOCKER", "sudo -n docker"))
WEB = setting("WEB", "ovh-migration-advisor-web-1")
DB = setting("DB", "ovh-migration-advisor-db-1")
DATABASE = setting("DATABASE", "advisor_ovh")
SITE = setting("SITE", "smartacademicadviser.online")
SITE_AT = setting("SITE_AT", "127.0.0.1")
MAIL_TO = setting("MAIL_TO", "")
MAIL_FILE = Path(setting("MAIL_FILE", str(SERVER / "private/advisor-otp-brevo-first.env")))

#: The containers that must run, in the words of the messages. The committee site is not ours.
CONTAINERS = {
    WEB: "The program of the website",
    DB: "The database",
    "ovh-migration-caddy-1": "The web server",
    "ovh-migration-advisor-retention-1": "The nightly clean-up",
}
#: The server's own files, which are in no repository and hold no secret.
SETUP = [
    "compose.yaml",
    "advisor.production.yaml",
    "caddy.production.yaml",
    "edge/Caddyfile",
    "advisor",
    "scripts",
]
SETTINGS_FILES = ["private/advisor-runtime.env", "private/advisor-otp-brevo-first.env"]

CHECK = "advisor-backup-check"  # the empty database that a copy is restored into
NAME = len("advisor-20261224T230000Z")  # every file of a backup starts with its name
KEEP_DAYS, KEEP_AT_LEAST = 30, 7
BACKUP_HOURS = 26  # one night, and two hours for it to run
COPY_DAYS = 3  # the owner's computer may be off over a weekend
CERTIFICATE_DAYS = 14
DISK_PERCENT = 85
MAILS_A_DAY = 300  # what the site's mail service sends, sign-in codes and all
#: Of those, these messages take few: five in a day leave at once, then one after each pause,
#: with everything that came up in between.
AT_ONCE, PAUSE = 5, timedelta(minutes=90)
#: A problem is over when it was not seen for half an hour. One that comes back within a day
#: is of the kind that comes and goes: it is over after a whole day without it.
QUIET, QUIET_AGAIN = timedelta(minutes=30), timedelta(days=1)
RESTART_DAYS = 45
MADINAH = timezone(timedelta(hours=3))


class Trouble(Exception):
    """What went wrong, in words for the owner. It never holds anything out of the database."""


def now() -> datetime:
    return datetime.now(UTC)


def written(moment: datetime) -> str:
    return moment.strftime("%Y-%m-%dT%H:%M:%SZ")


def read(moment: str) -> datetime:
    return datetime.strptime(moment, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=UTC)


def said(moment: datetime) -> str:
    return moment.astimezone(MADINAH).strftime("%d %B at %H:%M")


def load(path: Path) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (FileNotFoundError, ValueError):
        return None


def save(path: Path, value: Any) -> None:
    """All or nothing: a crash halfway must not leave half a file."""
    part = path.with_name(path.name + ".part")
    part.write_text(json.dumps(value) + "\n", encoding="utf-8")
    part.replace(path)


def run(
    what: str, command: list[str], *, feed: Any = None, into: Any = None, wait: int = 60
) -> str:
    """The output of a command.

    The complaint of a database program can quote a row, so it stays in a file on the server
    and only the program's name goes into the message.
    """
    try:
        result = subprocess.run(
            command,
            stdin=feed or subprocess.DEVNULL,
            stdout=into or subprocess.PIPE,
            stderr=subprocess.PIPE,
            timeout=wait,
        )
    except subprocess.TimeoutExpired:
        raise Trouble(f"{what} took longer than {wait} seconds") from None
    except OSError as error:
        raise Trouble(f"{what} could not be started ({type(error).__name__})") from None
    if result.returncode:
        with contextlib.suppress(OSError):
            (HOME / "last-error.txt").write_bytes(result.stderr[-20_000:])
        raise Trouble(f"{what} ended with error {result.returncode}")
    return (result.stdout or b"").decode()


# ---------------------------------------------------------------- the database


def in_db(container: str, program: str, *words: str) -> list[str]:
    """A database program inside its container, which knows its own password."""
    script = (
        'PGPASSWORD="$POSTGRES_PASSWORD" '
        'exec "$0" -w -h 127.0.0.1 -U "${POSTGRES_USER:-postgres}" "$@"'
    )
    return [*DOCKER, "exec", "-i", container, "sh", "-c", script, program, *words]


class Conversation:
    """One open session: what is asked in it, and a copy made for it, see the same moment."""

    END = "--the-end--"

    def __init__(self, container: str, database: str, wait: int = 900) -> None:
        self.process = subprocess.Popen(
            in_db(container, "psql", "-XqAt", "-F", "\t", "-v", "ON_ERROR_STOP=1", "-d", database),
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
            encoding="utf-8",
        )
        # A database that hangs would keep us for ever, and then no message leaves.
        self.late = False
        self.limit = threading.Timer(wait, self.give_up)
        self.limit.daemon = True
        self.limit.start()
        # The server may lose us: it must not keep an open session for ever.
        self.ask("SET statement_timeout = '10min'; SET lock_timeout = '1min';")
        self.ask("SET idle_in_transaction_session_timeout = '20min';")

    def give_up(self) -> None:
        self.late = True
        self.process.kill()

    def ask(self, sql: str) -> list[list[str]]:
        talk, answer = self.process.stdin, self.process.stdout
        assert talk is not None and answer is not None
        rows: list[list[str]] = []
        try:
            # Without the ";" psql would wait for more, and the answer would look empty.
            talk.write(f"{sql}\n;\n\\echo {self.END}\n")
            talk.flush()
            for line in answer:
                if line.strip() == self.END:
                    return rows
                rows.append(line.rstrip("\r\n").split("\t"))
        except OSError:
            pass
        raise Trouble(f"the database {'did not answer' if self.late else 'refused a question'}")

    def __enter__(self) -> Conversation:
        return self

    def __exit__(self, *_: object) -> None:
        self.limit.cancel()
        with contextlib.suppress(OSError, subprocess.TimeoutExpired):
            self.process.communicate(timeout=10)
        self.process.kill()
        self.process.wait()


#: Every table with its number of rows and one number made from all of their contents. The
#: settings make the same row the same text in both databases, and the names are sorted as
#: text: a table's own number, which `regclass` sorts by, is another one after a restore.
CONTENTS = """
SET TimeZone = 'UTC'; SET DateStyle = 'ISO, YMD'; SET IntervalStyle = 'postgres';
SET extra_float_digits = 1; SET bytea_output = 'hex';
SELECT c.oid::regclass::text COLLATE "C", (xpath('/row/n/text()', x))[1], (xpath('/row/h/text()', x))[1]
  FROM pg_class c
  JOIN pg_namespace s ON s.oid = c.relnamespace
 CROSS JOIN LATERAL query_to_xml(format(
         'SELECT count(*) AS n, coalesce(sum(hashtextextended(one_row::text, 0)::numeric), 0) AS h'
         ' FROM %s AS one_row', c.oid::regclass), false, true, '') AS x
 WHERE c.relkind = 'r' AND s.nspname NOT IN ('pg_catalog', 'information_schema')
 ORDER BY 1;
"""
ROLES = """
SELECT quote_ident(rolname) FROM pg_roles WHERE rolname !~ '^pg_' AND rolname <> 'postgres';
"""


# ---------------------------------------------------------------- the backup


@contextlib.contextmanager
def only_one() -> Iterator[None]:
    with (HOME / "backup.lock").open("w") as lock:
        if fcntl:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except OSError:
                raise Trouble("another backup is running") from None
        yield


def restored(dump: Path, roles: list[str]) -> list[list[str]]:
    """What the copy holds once it is in an empty database of the same version."""
    image = run("docker inspect", [*DOCKER, "inspect", "--format", "{{.Image}}", DB]).strip()
    remove = [*DOCKER, "rm", "-f", "-v", CHECK]
    subprocess.run(remove, capture_output=True, timeout=60)
    start = "run -d --rm --pull never --network none --memory 1500m --cpu-shares 256".split()
    # If the server ran out of memory, the kernel would end this database and not the live one.
    start += ["--oom-score-adj", "500", "--name", CHECK]
    start += ["-e", "POSTGRES_HOST_AUTH_METHOD=trust", "-e", "POSTGRES_DB=copy", image]
    start += ["-c", "fsync=off", "-c", "full_page_writes=off", "-c", "max_wal_size=512MB"]
    try:
        run("the empty database", [*DOCKER, *start])
        ready = [*DOCKER, "exec", CHECK, "pg_isready", "-q", "-h", "127.0.0.1", "-d", "copy"]
        for _ in range(60):
            if subprocess.run(ready, capture_output=True, timeout=60).returncode == 0:
                break
            time.sleep(1)
        else:
            raise Trouble("the empty database did not start")
        with Conversation(CHECK, "copy") as empty:
            for role in roles:
                empty.ask(f"CREATE ROLE {role};")
        with dump.open("rb") as file:
            restore = in_db(CHECK, "pg_restore", "--exit-on-error", "-d", "copy")
            run("pg_restore", restore, feed=file, wait=900)
        with Conversation(CHECK, "copy") as filled:
            return filled.ask(CONTENTS)
    finally:
        subprocess.run(remove, capture_output=True, timeout=60)


def compare(live: list[list[str]], copy: list[list[str]]) -> None:
    if not live:  # two empty lists would be equal, and prove nothing
        raise Trouble("the live database shows no tables")
    if live != copy:
        wrong = {row[0] for row in live if row not in copy}
        wrong |= {row[0] for row in copy if row not in live}
        names = ", ".join(sorted(wrong)[:5])
        raise Trouble(f"the restored copy is not the same as the database ({len(wrong)}: {names})")


def pack_setup(target: Path) -> None:
    """The files that a new server needs, with the names of the settings but not their values."""
    names = []
    for name in SETTINGS_FILES:
        path = SERVER / name
        if path.is_file():
            lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
            names += [f"{name}: {line.split('=')[0]}" for line in lines if re.match(r"\w+=", line)]
    listed = ("\n".join(names) + "\n").encode()
    with tarfile.open(target, "w:gz") as pack:
        entry = tarfile.TarInfo("settings-names.txt")
        entry.size = len(listed)
        pack.addfile(entry, io.BytesIO(listed))
        for name in SETUP:
            with contextlib.suppress(FileNotFoundError):
                pack.add(SERVER / name, name)


def backups() -> list[dict[str, Any]]:
    """The proven backups, oldest first."""
    found = [load(path) for path in sorted(HOME.glob("advisor-*.json"))]
    return [one for one in found if one and (HOME / one["file"]).is_file()]


def clean_up() -> None:
    for old in backups()[:-KEEP_AT_LEAST]:
        if now() - read(old["made"]) > timedelta(days=KEEP_DAYS):
            for path in HOME.glob(f"{old['name']}*"):
                path.unlink()


def make_backup() -> dict[str, Any]:
    """Copy, restore, compare. Only a copy that came back whole gets its .json and its name."""
    started = now()
    for leftover in HOME.glob("advisor-*"):  # of a night that was killed: it has no .json
        if not (HOME / f"{leftover.name[:NAME]}.json").exists():
            leftover.unlink()
    if shutil.disk_usage(HOME).free < 3 * 1024**3:
        raise Trouble("less than 3 GB are free on the disk")
    name = f"advisor-{started:%Y%m%dT%H%M%SZ}"
    dump, setup = HOME / f"{name}.pgdump", HOME / f"{name}-setup.tar.gz"
    part = HOME / f"{dump.name}.part"
    with Conversation(DB, DATABASE, wait=1800) as live:
        live.ask("BEGIN ISOLATION LEVEL REPEATABLE READ, READ ONLY;")
        moment = live.ask("SELECT pg_export_snapshot();")[0][0]
        words = ["-Fc", "--lock-wait-timeout=60s", f"--snapshot={moment}", "-d", DATABASE]
        with part.open("wb") as file:
            run("pg_dump", in_db(DB, "pg_dump", *words), into=file, wait=900)
        contents = live.ask(CONTENTS)
        roles = [row[0] for row in live.ask(ROLES)]
    compare(contents, restored(part, roles))
    pack_setup(setup)
    made = {
        "name": name,
        "made": written(started),
        "file": dump.name,
        "bytes": part.stat().st_size,
        "sha256": hashlib.sha256(part.read_bytes()).hexdigest(),
        "setup": setup.name,
        "setup_sha256": hashlib.sha256(setup.read_bytes()).hexdigest(),
        "tables": len(contents),
        "rows": sum(int(row[1]) for row in contents),
        "seconds": round((now() - started).total_seconds()),
    }
    part.replace(dump)
    save(HOME / f"{name}.json", made)
    clean_up()
    return made


def backup(tries: int = 2, pause: int = 600) -> dict[str, Any]:
    """One more try after ten minutes: a mail in the night should mean that something is wrong."""
    HOME.mkdir(mode=0o700, parents=True, exist_ok=True)
    failure = HOME / "failure.json"
    with only_one():
        while True:
            try:
                made = make_backup()
                failure.unlink(missing_ok=True)
                return made
            except Exception as error:  # whatever it was, the owner hears of it
                text = str(error) if isinstance(error, Trouble) else type(error).__name__
                tries -= 1
                print(f"The backup failed: {text}", flush=True)
                if not tries:
                    save(failure, {"at": written(now()), "text": text})
                    raise Trouble(f"the backup failed: {text}") from None
                time.sleep(pause)


# ---------------------------------------------------------------- the looks


@dataclass(frozen=True)
class Finding:
    key: str
    text: str
    once: bool = False  # something that happened: it is told once and never "solved"
    remind: int = 1  # days until a problem that lasts is told again


class Door(http.client.HTTPSConnection):
    """The site's address, answered by this machine: what happens outside, GitHub sees."""

    def connect(self) -> None:
        raw = socket.create_connection((SITE_AT, 443), self.timeout)
        self.sock = ssl.create_default_context().wrap_socket(raw, server_hostname=self.host)


def visit(host: str, path: str) -> tuple[int, int]:
    """(status of the page, days that the certificate is still good)"""
    door = Door(host, timeout=15)
    try:
        door.connect()
        certificate: Any = door.sock.getpeercert()
        ends = ssl.cert_time_to_seconds(certificate["notAfter"])
        door.request("GET", path, headers={"User-Agent": "advisor-caretaker"})
        return door.getresponse().status, int((ends - time.time()) // 86400)
    finally:
        door.close()


def look_at_site() -> list[Finding]:
    old = {}
    for host, path, good in (
        (SITE, "/health/", 200),
        (SITE, "/login/", 200),
        (f"www.{SITE}", "/", 301),
    ):
        try:
            status, days = visit(host, path)
            wrong = "" if status == good else f"it answers with error {status}"
        except (OSError, http.client.HTTPException) as error:
            wrong = str(getattr(error, "verify_message", "")) or type(error).__name__
        if wrong:
            return [Finding("site", f"The website does not work: {host}{path}, {wrong}.")]
        if days < CERTIFICATE_DAYS:
            text = f"The certificate of {host} ends in {days} days and was not renewed."
            old[host] = Finding(f"certificate {host}", text)
    return list(old.values())


def look_at_containers() -> list[Finding]:
    asked = [*DOCKER, "inspect", "--type", "container", *CONTAINERS]
    answer = subprocess.run(asked, capture_output=True, timeout=20).stdout
    here = {one["Name"].strip("/"): one for one in json.loads(answer or b"[]")}
    if not here:
        raise Trouble("docker does not answer")
    found = []
    for name, who in CONTAINERS.items():
        state = here[name]["State"] if name in here else {}
        if not state.get("Running") or state.get("Restarting"):
            found.append(Finding(f"container {name}", f"{who} is not running."))
        elif state.get("Health", {}).get("Status") == "unhealthy":
            found.append(Finding(f"container {name}", f"{who} runs but does not work."))
        times = here.get(name, {}).get("RestartCount", 0)
        started = f"{state.get('StartedAt', '')[:19]}Z"  # Docker writes nine digits more
        if times and now() - read(started) < timedelta(days=1):
            text = f"{who} stopped by itself and was started again (restart number {times})."
            # One that falls over again and again is one piece of news a day.
            found.append(Finding(f"restart {name} {started[:10]}", text, once=True))
    return found


def look_at_disk() -> list[Finding]:
    disk = shutil.disk_usage("/")
    percent = round(100 * disk.used / (disk.used + disk.free))
    if percent < DISK_PERCENT:
        return []
    left = disk.free // 1024**3
    return [Finding("disk", f"The disk of the server is {percent}% full, {left} GB are left.")]


def look_at_backups() -> list[Finding]:
    found = []
    all_of_them = backups()
    last = read(all_of_them[-1]["made"]) if all_of_them else None
    good = f"The last good one is from {said(last)}." if last else "There is no good one yet."
    if failure := load(HOME / "failure.json"):
        text = f"The backup of {said(read(failure['at']))} failed: {failure['text']}. {good}"
        found.append(Finding("backup", text))
    elif not last or now() - last > timedelta(hours=BACKUP_HOURS):
        found.append(Finding("backup", f"The backup of last night is missing. {good}"))
    copied = load(HOME / "copied.json")
    if not copied or now() - read(copied["at"]) > timedelta(days=COPY_DAYS):
        since = f"since {said(read(copied['at']))}" if copied else "yet"
        text = f"Your computer has not fetched a backup {since}. Is it switched on?"
        found.append(Finding("copy", text))
    return found


DATABASE_LOOK = """
SELECT 'mails', count(*)::text, '', '' FROM rate_limit_buckets
 WHERE key LIKE 'brevo_submission:attempt:%' AND window_start > now() - interval '1 day'
UNION ALL
SELECT 'refused', count(*)::text, '', '' FROM core_student_login_otp
 WHERE delivery_status = 'failed' AND created_at > now() - interval '30 minutes'
UNION ALL
SELECT status, kind, id, to_char(coalesce(ended, began) AT TIME ZONE 'UTC',
                                 'YYYY-MM-DD"T"HH24:MI:SS"Z"')
  FROM (SELECT 'A timetable' AS kind, id::text, status, started_at AS began, finished_at AS ended
          FROM planner_jobs
        UNION ALL
        SELECT 'An exam timetable', id::text, status, started_at, finished_at FROM exam_timetable_jobs
        UNION ALL
        SELECT 'A repair', id::text, status, started_at, finished_at FROM timetable_repair_jobs) jobs
 WHERE (status = 'failed' AND ended > now() - interval '1 day')
    OR (status = 'running' AND began < now() - interval '3 hours');
"""


def look_at_database() -> list[Finding]:
    with Conversation(DB, DATABASE, wait=20) as live:
        rows = live.ask(f"BEGIN READ ONLY; {DATABASE_LOOK} COMMIT;")
    found = []
    for what, kind, number, when in rows:
        if what == "mails":
            if int(kind) >= MAILS_A_DAY * 0.8:
                text = (
                    f"{kind} of the {MAILS_A_DAY} emails of a day are used. After the last one "
                    "no student gets a sign-in code until the next day."
                )
                found.append(Finding("mails", text))
        elif what == "refused":
            if int(kind) >= 2:  # one can be a hiccup, and the student presses again
                text = f"Students cannot sign in: {kind} emails with a code could not be sent."
                found.append(Finding("codes", text))
        elif what == "failed":
            text = f"{kind} job failed (number {number[:8]}, {said(read(when))})."
            found.append(Finding(f"job {kind} {number}", text, once=True))
        else:
            text = f"{kind} job is still running after more than 3 hours (number {number[:8]})."
            found.append(Finding(f"job {kind} {number} runs", text))
    return found


#: A line of the site ("[time] ERROR module words"), or of the program that serves it
#: ("[time] [number] [ERROR] words").
ERROR_LINE = re.compile(
    r"^\[[^]]+\] (?:(?:ERROR|CRITICAL) (?P<module>\S+) (?:Internal Server Error: (?P<page>\S+))?"
    r"|\[\d+\] \[(?:ERROR|CRITICAL)\] (?P<words>.*))",
    re.MULTILINE,
)


def look_at_errors() -> list[Finding]:
    """The error lines of the last ten minutes. A long number can be a student's: it stays here."""
    asked = [*DOCKER, "logs", "--since", "10m", WEB]
    log = subprocess.run(asked, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=20)
    found = {}
    for line in ERROR_LINE.finditer(log.stdout.decode(errors="replace")):
        if line["module"] == "core.services.student_otp":
            continue  # the look at the database says this one better
        what = line["page"] or line["module"] or line["words"]
        what = re.sub(r"\d{3,}", "...", what.split("?")[0])[:80]
        text = f"The page {what} ended with an error." if line["page"] else f"An error: {what}."
        found[what] = Finding(f"error {what}", text, once=True)
    return list(found.values())


def look_at_updates(
    waiting: Path = Path("/var/run/reboot-required"), clock: Path = Path("/proc/uptime")
) -> list[Finding]:
    if not (waiting.exists() and clock.exists()):
        return []
    days = int(float(clock.read_text().split()[0]) // 86400)
    if days < RESTART_DAYS:
        return []
    text = f"Security updates of the server wait for a restart; the last one was {days} days ago."
    return [Finding("updates", text, remind=7)]


LOOKS: dict[str, Callable[[], list[Finding]]] = {
    "website": look_at_site,
    "programs": look_at_containers,
    "disk": look_at_disk,
    "backups": look_at_backups,
    "database": look_at_database,
    "error lines": look_at_errors,
    "updates": look_at_updates,
}


def look_around(
    known: Collection[str] = (), pauses: tuple[int, ...] = (0, 30, 30, 30)
) -> tuple[dict[str, list[Finding]], set[str]]:
    """(what each look found, the looks that could not be done)

    A release restarts things, and anything can hiccup: a problem that is not `known` yet
    counts only when it is still there after a minute and a half.
    """
    found: dict[str, list[Finding]] = {}
    blind: set[str] = set()
    again = list(LOOKS)
    for pause in pauses:
        time.sleep(pause)
        for name in again:
            blind.discard(name)
            try:
                found[name] = LOOKS[name]()
            except Exception as error:  # one broken look must not end the others
                why = str(error) if isinstance(error, Trouble) else type(error).__name__
                text = f"The {name} could not be checked: {why}."
                found[name] = [Finding(f"blind {name}", text)]
                blind.add(name)
        again = [
            name
            for name in again
            if any(not one.once and one.key not in known for one in found[name])
        ]
        if not again:
            break
    if any(one.key == "site" for one in found.get("website", [])):
        blind.add("website")  # nobody sees its certificates now: a warning about them stays
    return found, blind


# ---------------------------------------------------------------- the messages


@dataclass
class News:
    fresh: list[str]
    lasting: list[str]
    solved: list[str]
    state: dict[str, Any]  # as it is once the message has left

    def __bool__(self) -> bool:
        return bool(self.fresh or self.solved)


def compare_with_before(
    found: dict[str, list[Finding]], blind: set[str], state: dict[str, Any], at: datetime
) -> News:
    """What to tell: new problems, those that last another day, and those that are over.

    `state` learns at once when a problem starts or was last seen, and everything that
    happened: a message that could not be sent still says all of it later. Everything else
    changes in `News.state` only.
    """
    problems, events = state.setdefault("problems", {}), state.setdefault("events", {})
    untold, over = state.setdefault("untold", {}), state.setdefault("over", {})
    over = {key: when for key, when in over.items() if at - read(when) < timedelta(days=1)}
    news = News([], [], [], {"problems": {}, "events": {}, "over": over})
    for look, findings in found.items():
        for one in findings:
            if one.once:
                news.state["events"][one.key] = written(at)
                if one.key not in events:
                    untold[one.key] = one.text
                continue
            new = {"look": look, "since": written(at), "told": "", "again": one.key in over}
            before = problems.setdefault(one.key, new)
            before["text"] = one.text
            before["gone"] = ""
            due = not before["told"] or at - read(before["told"]) >= timedelta(days=one.remind)
            since = (
                "" if before["since"] == written(at) else f" (since {said(read(before['since']))})"
            )
            (news.fresh if due else news.lasting).append(one.text + since)
            told = written(at) if due else before["told"]
            news.state["problems"][one.key] = {**before, "told": told}
    for key, before in problems.items():
        if key in news.state["problems"]:
            continue
        if before["look"] not in blind:  # nobody could look, so nobody knows
            before["gone"] = before["gone"] or written(at)
            if at - read(before["gone"]) >= (QUIET_AGAIN if before["again"] else QUIET):
                lasted = f"from {said(read(before['since']))} to {said(read(before['gone']))}"
                news.solved.append(f"{before['text']} ({lasted})")
                over[key] = written(at)
                continue
        news.state["problems"][key] = before
    news.fresh += untold.values()
    news.state["events"].update(dict.fromkeys(untold, written(at)))
    for key, seen in events.items():  # an error that comes every few hours is one piece of news
        if key not in news.state["events"] and at - read(seen) < timedelta(days=2):
            news.state["events"][key] = seen
    return news


def letter(news: News, at: datetime) -> tuple[str, str]:
    if news.fresh:
        more = f" (and {len(news.fresh) - 1} more)" if len(news.fresh) > 1 else ""
        about = f"{news.fresh[0]}{more}"
    elif news.lasting:
        about = f"{len(news.solved)} solved, {len(news.lasting)} still open"
    else:
        about = "everything is fine again"
    subject = f"Smart Academic Adviser: {about}"
    parts = [f"The server of the Smart Academic Adviser, {said(at)}."]
    for title, lines in (
        ("NEEDS ATTENTION", news.fresh),
        ("STILL OPEN", news.lasting),
        ("OVER, this is no longer so", news.solved),
    ):
        if lines:
            parts.append("\n".join([title, *(f"- {line}" for line in lines)]))
    if news.fresh or news.lasting:
        parts.append("If you do not know what to do, copy this message into Claude Code.")
    return subject[:150], "\n\n".join(parts) + "\n"


def mail(subject: str, text: str) -> None:
    """Straight to the mail service: the site's own program may be what does not work."""
    lines = MAIL_FILE.read_text(encoding="utf-8").splitlines() if MAIL_FILE.is_file() else []
    values = dict(line.split("=", 1) for line in lines if "=" in line)
    if not (MAIL_TO and values.get("BREVO_API_KEY") and values.get("BREVO_FROM_EMAIL")):
        raise Trouble("the address or the mail service's settings are missing")
    message = {
        "sender": {"email": values["BREVO_FROM_EMAIL"], "name": "Smart Academic Adviser"},
        "to": [{"email": MAIL_TO}],
        "subject": subject,
        "textContent": text,
    }
    service = http.client.HTTPSConnection("api.brevo.com", timeout=20)
    try:
        headers = {"api-key": values["BREVO_API_KEY"], "Content-Type": "application/json"}
        service.request("POST", "/v3/smtp/email", json.dumps(message).encode(), headers)
        status = service.getresponse().status
    except (OSError, http.client.HTTPException) as error:
        raise Trouble(f"the mail service does not answer ({type(error).__name__})") from None
    finally:
        service.close()
    if status != 201:
        raise Trouble(f"the mail service refused the message ({status})")


def marks_sql(marks: dict[str, str]) -> str:
    rows = ", ".join(f"('caretaker:{name}', '{when}', 0, 0)" for name, when in marks.items())
    return (
        "INSERT INTO rate_limit_buckets (key, window_start, count, previous_count) "  # nosec B608 - our own names and times
        f"VALUES {rows} ON CONFLICT (key) DO UPDATE SET window_start = excluded.window_start;"
    )


def leave_marks() -> None:
    """Two times in the site's small table of times: the last look, and the last good backup.

    The site refuses to delete data without a fresh backup, and its health page tells GitHub
    when these looks have stopped.
    """
    marks = {"watch": written(now())}
    if all_of_them := backups():
        marks["backup"] = all_of_them[-1]["made"]
    with Conversation(DB, DATABASE, wait=20) as live:
        live.ask(marks_sql(marks))


def watch() -> None:
    state = load(STATE) or {}
    found, blind = look_around(known=state.get("problems", {}))
    at = now()
    news = compare_with_before(found, blind, state, at)
    sent = [when for when in state.get("sent", []) if at - read(when) < timedelta(days=1)]
    waits = len(sent) >= AT_ONCE and at - read(sent[-1]) < PAUSE
    if news and not waits:
        subject, text = letter(news, at)
        if len(sent) == AT_ONCE - 1:
            text += (
                "\nThis is a busy day. From now on the news is gathered for an hour and a half.\n"
            )
        # Remembered before it leaves: what nobody remembers would leave every five minutes.
        save(STATE, {**state, "sent": [*sent, written(at)]})
        try:
            mail(subject, text)
        except BaseException:  # it did not leave, so it does not count
            save(STATE, {**state, "sent": sent})
            raise
        sent.append(written(at))
        state = news.state
    elif not news:
        state = news.state
    save(STATE, {**state, "sent": sent})
    leave_marks()  # only now: a caretaker that cannot send its messages counts as silent


def status() -> None:
    found, _ = look_around(pauses=(0,))
    for name, findings in found.items():
        print(f"{name}: " + (" ".join(one.text for one in findings) or "fine"))
    for one in backups()[-3:]:
        print(f"backup {one['made']}: {one['bytes']} bytes, {one['tables']} tables, whole")


def copied(name: str) -> None:
    if name not in {one["name"] for one in backups()}:
        raise Trouble("there is no such backup")
    save(HOME / "copied.json", {"name": name, "at": written(now())})


def main(words: list[str]) -> int:
    os.umask(0o077)
    # Told to stop, it still takes the empty database away.
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(1))
    try:
        match words:
            case ["backup"]:
                print(json.dumps(backup()))
            case ["watch"]:
                watch()
            case ["status"]:
                status()
            case ["message", text]:
                mail("Smart Academic Adviser: a test message", text + "\n")
            case ["copied", name]:
                copied(name)
            case _:
                print(__doc__, file=sys.stderr)
                return 2
    except Trouble as trouble:
        print(f"TROUBLE: {trouble}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
