"""The caretaker of the server (ops/caretaker.py): what counts as a backup, and what it tells.

The real thing, with Docker and two databases, runs in test_ops_backup_docker.py; the
questions it asks the site's own tables run in test_ops_caretaker_postgres.py.
"""

import json
import re
import subprocess
import tarfile
import time
from collections import namedtuple
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from ops import caretaker
from ops.caretaker import Finding, Trouble

ROOT = Path(__file__).resolve().parents[1]
NIGHT = datetime(2026, 12, 24, 23, 0, 0, tzinfo=UTC)
TABLES = [["core_student", "3971", "12345"], ["rate_limit_buckets", "0", "0"]]


class Clock:
    def __init__(self, at):
        self.at, self.slept = at, []

    def now(self):
        return self.at

    def sleep(self, seconds):
        self.slept.append(seconds)
        self.at += timedelta(seconds=seconds)


@pytest.fixture
def clock(monkeypatch):
    clock = Clock(NIGHT)
    monkeypatch.setattr(caretaker, "now", clock.now)
    monkeypatch.setattr(caretaker.time, "sleep", clock.sleep)
    return clock


@pytest.fixture
def home(tmp_path, monkeypatch, clock):
    server = tmp_path / "server"
    (server / "private").mkdir(parents=True)
    (server / "advisor").mkdir()
    (server / "advisor/Dockerfile").write_text("FROM python\n")
    (server / "compose.yaml").write_text("services: {}\n")
    (server / "private/advisor-runtime.env").write_text("DJANGO_SECRET_KEY=never=tell\n# note\n")
    monkeypatch.setattr(caretaker, "SERVER", server)
    monkeypatch.setattr(caretaker, "HOME", tmp_path / "nightly")
    monkeypatch.setattr(caretaker, "STATE", tmp_path / "state.json")
    (tmp_path / "nightly").mkdir()
    return tmp_path / "nightly"


@pytest.fixture
def database(monkeypatch):
    """A database that answers with TABLES, and a restored copy that holds `database.copy`."""

    class Database:
        copy = TABLES
        live = TABLES
        asked = []

        def __init__(self, container, name, wait=900):
            self.where = (container, name)

        def __enter__(self):
            return self

        def __exit__(self, *_):
            return None

        def ask(self, sql):
            Database.asked.append(sql)
            if "pg_export_snapshot" in sql:
                return [["00000003-1"]]
            return Database.live if sql == caretaker.CONTENTS else [["advisor_owner"]]

    def run(what, command, *, feed=None, into=None, wait=60):
        assert what == "pg_dump" and "--snapshot=00000003-1" in command
        into.write(b"the dump")
        return ""

    monkeypatch.setattr(caretaker, "Conversation", Database)
    monkeypatch.setattr(caretaker, "run", run)
    monkeypatch.setattr(caretaker, "restored", lambda dump, roles: Database.copy)
    return Database


# ---------------------------------------------------------------- the backup


def test_a_backup_counts_once_its_copy_came_back_whole(home, database):
    made = caretaker.backup()
    assert (
        [one["name"] for one in caretaker.backups()]
        == [made["name"]]
        == ["advisor-20261224T230000Z"]
    )
    assert (made["tables"], made["rows"], made["bytes"]) == (2, 3971, 8)
    assert (home / made["file"]).read_bytes() == b"the dump"
    assert not list(home.glob("*.part"))
    # one moment for everything: the copy and the comparison belong to one open transaction
    assert database.asked[0] == "BEGIN ISOLATION LEVEL REPEATABLE READ, READ ONLY;"


@pytest.mark.parametrize(
    ("copy", "names"),
    [
        ([["core_student", "3970", "12345"], TABLES[1]], "1: core_student"),
        ([["core_student", "3971", "99999"], TABLES[1]], "1: core_student"),
        (TABLES[:1], "1: rate_limit_buckets"),
        ([*TABLES, ["another", "1", "1"]], "1: another"),
        ([], "2: core_student, rate_limit_buckets"),
    ],
    ids=["a row is missing", "a value differs", "a table is missing", "one too many", "empty"],
)
def test_a_copy_that_is_not_the_same_is_no_backup(home, database, clock, copy, names):
    database.copy = copy
    with pytest.raises(Trouble) as caught:
        caretaker.backup()
    assert f"not the same as the database ({names})" in str(caught.value)
    assert caretaker.backups() == []
    assert clock.slept == [600]  # one more try, and only then the owner hears of it
    assert "not the same" in caretaker.load(home / "failure.json")["text"]
    database.copy = TABLES
    caretaker.backup()
    assert len(caretaker.backups()) == 1 and not (home / "failure.json").exists()


def test_two_empty_answers_are_no_proof(home, database):
    database.live = database.copy = []
    with pytest.raises(Trouble, match="shows no tables"):
        caretaker.backup(tries=1)


def test_the_second_try_can_save_the_night(home, database, monkeypatch, clock):
    answers = iter([Trouble("pg_restore ended with error 1"), TABLES])

    def restored(dump, roles):
        answer = next(answers)
        if isinstance(answer, Exception):
            raise answer
        return answer

    monkeypatch.setattr(caretaker, "restored", restored)
    caretaker.backup()
    assert clock.slept == [600] and not (home / "failure.json").exists()


def test_an_unexpected_error_is_told_as_well(home, database, monkeypatch):
    monkeypatch.setattr(caretaker, "restored", lambda dump, roles: 1 / 0)
    with pytest.raises(Trouble, match="ZeroDivisionError"):
        caretaker.backup(tries=1)
    assert caretaker.load(home / "failure.json")["text"] == "ZeroDivisionError"


def test_a_full_disk_stops_the_backup_before_it_starts(home, database, monkeypatch):
    disk = namedtuple("disk", "total used free")
    monkeypatch.setattr(caretaker.shutil, "disk_usage", lambda _: disk(100, 99, 2 * 1024**3))
    with pytest.raises(Trouble, match="less than 3 GB"):
        caretaker.backup(tries=1)
    assert not list(home.glob("*.pgdump*"))


def add(home, made):
    name = f"advisor-{made:%Y%m%dT%H%M%SZ}"
    for ending in (".pgdump", "-setup.tar.gz"):
        (home / f"{name}{ending}").write_bytes(b"x")
    one = {"name": name, "made": caretaker.written(made), "file": f"{name}.pgdump"}
    caretaker.save(home / f"{name}.json", {**one, "bytes": 1, "tables": 1})
    return name


def test_what_a_killed_night_left_is_cleared_away(home, database):
    whole = add(home, NIGHT - timedelta(days=1))
    for left in (
        "advisor-20261222T230000Z.pgdump.part",
        "advisor-20261221T230000Z.pgdump",
        "advisor-20261221T230000Z-setup.tar.gz",
        "advisor-20261221T230000Z.json.part",
    ):
        (home / left).write_bytes(b"left")
    made = caretaker.backup()
    assert {path.name[:24] for path in home.glob("advisor-*")} == {whole, made["name"]}
    assert len(list(home.glob("advisor-*"))) == 6


def test_told_to_stop_while_the_empty_database_starts_it_takes_it_away(monkeypatch):
    done = []

    def run(what, command, **_):
        if what == "the empty database":
            done.append(command[len(caretaker.DOCKER)])
            raise SystemExit(1)
        return "sha256:image"

    monkeypatch.setattr(caretaker, "run", run)
    monkeypatch.setattr(
        caretaker.subprocess,
        "run",
        lambda command, **_: done.append(" ".join(command[len(caretaker.DOCKER) :])),
    )
    with pytest.raises(SystemExit):
        caretaker.restored(Path("dump"), [])
    assert done == [f"rm -f -v {caretaker.CHECK}", "run", f"rm -f -v {caretaker.CHECK}"]


def test_backups_stay_for_thirty_days(home, clock):
    names = [add(home, NIGHT - timedelta(days=day)) for day in range(40)]
    (home / "copied.json").write_text("{}")
    caretaker.clean_up()
    assert [one["name"] for one in caretaker.backups()] == sorted(names[:31])
    assert len(list(home.iterdir())) == 31 * 3 + 1


def test_the_last_seven_stay_however_old_they_are(home, clock):
    names = [add(home, NIGHT - timedelta(days=100 + day)) for day in range(10)]
    caretaker.clean_up()
    assert [one["name"] for one in caretaker.backups()] == sorted(names[:7])


def test_the_setup_travels_with_the_names_of_the_settings_only(home, database):
    made = caretaker.backup()
    with tarfile.open(home / made["setup"]) as pack:
        held = {entry.name: pack.extractfile(entry).read() for entry in pack if entry.isfile()}
    assert set(held) == {"settings-names.txt", "compose.yaml", "advisor/Dockerfile"}
    assert held["settings-names.txt"] == b"private/advisor-runtime.env: DJANGO_SECRET_KEY\n"
    assert not any(b"never" in text for text in held.values())


def test_the_complaint_of_a_database_program_stays_on_the_server(home):
    """It can quote a row: "CONTEXT: COPY core_student, line 5: 4012345 ..."."""
    script = "import sys; sys.stderr.write('COPY core_student: 4012345'); sys.exit(3)"
    with pytest.raises(Trouble) as caught:
        caretaker.run("pg_restore", [caretaker.sys.executable, "-c", script])
    assert str(caught.value) == "pg_restore ended with error 3"
    assert "4012345" in (home / "last-error.txt").read_text()


def test_a_program_that_hangs_or_is_missing_is_trouble(home):
    with pytest.raises(Trouble, match="took longer than 1 seconds"):
        script = "import time; time.sleep(30)"
        caretaker.run("pg_dump", [caretaker.sys.executable, "-c", script], wait=1)
    with pytest.raises(Trouble, match="could not be started"):
        caretaker.run("docker", ["no-such-program-here"])


HANGS = [caretaker.sys.executable, "-c", "import time; time.sleep(15)"]


def test_a_database_that_hangs_is_given_up(monkeypatch):
    """The words behind the program are Docker's: this one takes no notice of them."""
    monkeypatch.setattr(caretaker, "DOCKER", HANGS)
    started = time.monotonic()
    with pytest.raises(Trouble, match="the database did not answer"):
        caretaker.Conversation("database", "advisor", wait=1)
    assert time.monotonic() - started < 10


# ---------------------------------------------------------------- the looks


def page(monkeypatch, answers):
    """`answers`: for each visit (status, days) or an error; the last one repeats."""
    visits = []

    def visit(host, path):
        answer = answers[min(len(visits), len(answers) - 1)]
        visits.append((host, path))
        if isinstance(answer, Exception):
            raise answer
        return (301 if host.startswith("www.") and answer[0] == 200 else answer[0]), answer[1]

    monkeypatch.setattr(caretaker, "visit", visit)
    return visits


def test_the_website_works(monkeypatch, clock):
    visits = page(monkeypatch, [(200, 60)])
    assert caretaker.look_at_site() == []
    assert [path for _, path in visits] == ["/health/", "/login/", "/"]


def test_a_release_restarts_the_website_and_nobody_is_told(monkeypatch, clock):
    page(monkeypatch, [ConnectionRefusedError(), (502, 60), (200, 60)])
    monkeypatch.setattr(caretaker, "LOOKS", {"website": caretaker.look_at_site})
    assert caretaker.look_around() == ({"website": []}, set())
    assert clock.slept == [0, 30, 30]


@pytest.mark.parametrize(
    ("answer", "words"),
    [
        (ConnectionRefusedError(), "/health/, ConnectionRefusedError"),
        ((503, 60), "/health/, it answers with error 503"),
    ],
)
def test_a_website_that_stays_away_is_told_within_ten_minutes(monkeypatch, clock, answer, words):
    page(monkeypatch, [answer])
    monkeypatch.setattr(caretaker, "LOOKS", {"website": caretaker.look_at_site})
    [one] = caretaker.look_around()[0]["website"]
    assert words in one.text and one.key == "site"
    assert sum(clock.slept) == 90  # and the next look starts five minutes after this one
    clock.slept.clear()
    caretaker.look_around(known={"site"})
    assert clock.slept == [0]  # nobody has to wait for what is known


def test_a_certificate_that_was_not_renewed(monkeypatch, clock):
    page(monkeypatch, [(200, 13)])
    assert [one.text for one in caretaker.look_at_site()] == [
        f"The certificate of {host} ends in 13 days and was not renewed."
        for host in (caretaker.SITE, f"www.{caretaker.SITE}")
    ]
    page(monkeypatch, [(200, 14)])
    assert caretaker.look_at_site() == []


def containers(monkeypatch, *changes, only=None):
    here = [
        {
            "Name": f"/{name}",
            "RestartCount": 0,
            "State": {"Running": True, "StartedAt": "2026-12-01T08:00:00.123456789Z"},
        }
        for name in caretaker.CONTAINERS
        if only is None or name in only
    ]
    for name, change in changes:
        for one in here:
            if one["Name"] == f"/{name}":
                one.update(change)
    answer = subprocess.CompletedProcess([], 0, stdout=json.dumps(here).encode())
    monkeypatch.setattr(caretaker.subprocess, "run", lambda *_, **__: answer)


def fell(at, times, **state):
    """What Docker says about a container that it started again by itself."""
    state = {"Running": True, "StartedAt": f"{at}.123456789Z", **state}
    return {"RestartCount": times, "State": state}


def test_a_program_that_falls_over_again_and_again_is_one_piece_of_news_a_day(monkeypatch, clock):
    def keys():
        return [one.key for one in caretaker.look_at_containers()]

    containers(monkeypatch, (caretaker.WEB, fell("2026-12-24T22:00:00", 1)))
    first = keys()
    containers(monkeypatch, (caretaker.WEB, fell("2026-12-24T22:59:00", 30)))
    assert keys() == first != []
    # caught while Docker waits to start it again, which it calls "running"
    containers(monkeypatch, (caretaker.WEB, fell("2026-12-24T22:59:00", 31, Restarting=True)))
    assert keys() == [f"container {caretaker.WEB}", *first]
    clock.at += timedelta(days=1)
    containers(monkeypatch, (caretaker.WEB, fell("2026-12-25T22:00:00", 32)))
    assert len(keys()) == 1 and keys() != first
    clock.at += timedelta(days=1)  # long ago: a caretaker that forgot everything says nothing
    assert keys() == []


def test_the_containers(monkeypatch, clock):
    containers(monkeypatch)
    assert caretaker.look_at_containers() == []
    containers(
        monkeypatch,
        (caretaker.DB, {"State": {"Running": False}}),
        (caretaker.WEB, {"State": {"Running": True, "Health": {"Status": "unhealthy"}}}),
        ("ovh-migration-caddy-1", fell("2026-12-24T22:58:00", 2)),
    )
    found = {one.text: one.once for one in caretaker.look_at_containers()}
    assert found == {
        "The database is not running.": False,
        "The program of the website runs but does not work.": False,
        "The web server stopped by itself and was started again (restart number 2).": True,
    }
    containers(monkeypatch, only=[caretaker.WEB])
    assert [one.text for one in caretaker.look_at_containers()] == [
        "The database is not running.",
        "The web server is not running.",
        "The nightly clean-up is not running.",
    ]
    containers(monkeypatch, only=[])
    with pytest.raises(Trouble, match="docker does not answer"):
        caretaker.look_at_containers()


def test_the_disk(monkeypatch):
    disk = namedtuple("disk", "total used free")
    monkeypatch.setattr(caretaker.shutil, "disk_usage", lambda _: disk(105, 84, 16))
    assert caretaker.look_at_disk() == []
    monkeypatch.setattr(caretaker.shutil, "disk_usage", lambda _: disk(105, 85 << 30, 15 << 30))
    assert [one.text for one in caretaker.look_at_disk()] == [
        "The disk of the server is 85% full, 15 GB are left."
    ]


def test_the_backups(home, clock):
    texts = lambda: [one.text for one in caretaker.look_at_backups()]  # noqa: E731
    assert texts() == [
        "The backup of last night is missing. There is no good one yet.",
        "Your computer has not fetched a backup yet. Is it switched on?",
    ]
    name = add(home, NIGHT)
    caretaker.copied(name)
    assert texts() == []
    clock.at = NIGHT + timedelta(hours=26)
    assert texts() == []
    clock.at = NIGHT + timedelta(hours=26, minutes=1)
    assert texts() == [
        "The backup of last night is missing. The last good one is from 25 December at 02:00."
    ]
    caretaker.save(home / "failure.json", {"at": caretaker.written(clock.at), "text": "why"})
    clock.at = NIGHT + timedelta(days=3, minutes=1)
    assert texts() == [
        "The backup of 26 December at 04:01 failed: why. "
        "The last good one is from 25 December at 02:00.",
        "Your computer has not fetched a backup since 25 December at 02:00. Is it switched on?",
    ]


def test_only_a_backup_that_exists_can_be_fetched(home):
    with pytest.raises(Trouble, match="no such backup"):
        caretaker.copied("advisor-20200101T000000Z")
    assert not (home / "copied.json").exists()


def test_the_errors_of_the_website_without_the_numbers_of_students(monkeypatch):
    log = """[2026-12-24 10:00:00,1] WARNING django.request Not Found: /robots.txt
[2026-12-24 10:00:00,1] ERROR django.request Internal Server Error: /students/4012345/?q=Name
Traceback (most recent call last):
ValueError: 4012345
[2026-12-24 10:00:01,1] ERROR django.request Internal Server Error: /students/4099999/
[2026-12-24 10:00:01,1] ERROR core.services.student_otp student OTP email delivery failed
[2026-12-24 10:00:01,1] ERROR core.services.audit Strict audit write failed for 4012345
[2026-12-24 10:00:02 +0000] [1] [CRITICAL] WORKER TIMEOUT (pid:47)
[2026-12-24 10:00:02 +0000] [7] [ERROR] Error handling request /a/4012345/?name=Name
[2026-12-24 10:00:02 +0000] [7] [INFO] Booting worker with pid: 8
"""
    answer = subprocess.CompletedProcess([], 0, stdout=log.encode())
    monkeypatch.setattr(caretaker.subprocess, "run", lambda *_, **__: answer)
    found = caretaker.look_at_errors()
    assert [one.text for one in found] == [
        "The page /students/.../ ended with an error.",
        "An error: core.services.audit.",
        "An error: WORKER TIMEOUT (pid:47).",
        "An error: Error handling request /a/.../.",
    ]
    assert all(one.once for one in found)


def test_updates_that_wait_for_a_restart(tmp_path):
    waiting, uptime = tmp_path / "reboot-required", tmp_path / "uptime"
    uptime.write_text(f"{45 * 86400}.12 99.0\n")
    assert caretaker.look_at_updates(waiting, uptime) == []
    waiting.touch()
    [found] = caretaker.look_at_updates(waiting, uptime)
    assert "the last one was 45 days ago" in found.text and found.remind == 7
    uptime.write_text(f"{45 * 86400 - 1}.0 99.0\n")
    assert caretaker.look_at_updates(waiting, uptime) == []


@pytest.mark.parametrize(
    ("row", "text"),
    [
        (["mails", "239", "", ""], None),
        (["mails", "240", "", ""], "240 of the 300 emails of a day are used."),
        (["refused", "1", "", ""], None),
        (["refused", "2", "", ""], "Students cannot sign in: 2 emails with a code"),
        (
            ["failed", "A timetable", "3d7119b1-ebe0", "2026-12-24T10:00:00Z"],
            "A timetable job failed (number 3d7119b1, 24 December at 13:00).",
        ),
        (
            ["running", "A repair", "12", ""],
            "A repair job is still running after more than 3 hours",
        ),
    ],
)
def test_the_database_says(database, monkeypatch, row, text):
    monkeypatch.setattr(caretaker.Conversation, "ask", lambda self, sql: [row])
    found = caretaker.look_at_database()
    assert [text in one.text for one in found] == ([True] if text else [])
    assert [one.once for one in found] == ([row[0] == "failed"] if text else [])


def test_a_look_that_breaks_does_not_end_the_others(monkeypatch, clock):
    hiccup, looked = iter([Trouble("docker does not answer"), []]), []

    def programs():
        answer = next(hiccup)
        if isinstance(answer, Trouble):
            raise answer
        return answer

    def updates():
        looked.append(caretaker.now())
        return [Finding("updates", "Updates wait.")]

    looks = {
        "programs": programs,
        "disk": lambda: 1 / 0,
        "backups": lambda: (_ for _ in ()).throw(Trouble("why")),
        "updates": updates,
        "error lines": lambda: [Finding("error /x/", "It happened.", once=True)],
    }
    monkeypatch.setattr(caretaker, "LOOKS", looks)
    found, blind = caretaker.look_around(known={"updates"})
    assert blind == {"disk", "backups"} and clock.slept == [0, 30, 30, 30]
    assert len(looked) == 1  # only what is new is looked at again
    assert [one.text for ones in found.values() for one in ones] == [
        "The disk could not be checked: ZeroDivisionError.",
        "The backups could not be checked: why.",
        "Updates wait.",
        "It happened.",
    ]


def test_all_the_looks_together_end_before_the_timer_ends_them():
    """Each round can hang in the website (three pages) and in Docker (three looks)."""
    source = (ROOT / "ops/caretaker.py").read_text(encoding="utf-8")
    looks = source[source.index("def look_at_site") : source.index("def look_at_updates")]
    waits = [int(number) for number in re.findall(r"(?:timeout|wait)=(\d+)", looks)]
    assert waits == [20, 20, 20]
    unit = (ROOT / "ops/advisor-watch.service").read_text(encoding="utf-8")
    assert "TimeoutStartSec=15min\n" in unit
    assert 4 * (sum(waits) + 3 * 15) + 90 < 15 * 60 - 3 * 60  # and the message needs a moment


# ---------------------------------------------------------------- the messages


class Post:
    """A post box; `refuses` makes the mail service fail."""

    def __init__(self):
        self.sent, self.refuses = [], False

    def __call__(self, subject, text):
        if self.refuses:
            raise Trouble("the mail service refused the message (500)")
        self.sent.append((subject, text))


@pytest.fixture
def post(monkeypatch, home):
    post = Post()
    post.found, post.blind, post.marks = {}, set(), []
    monkeypatch.setattr(caretaker, "mail", post)
    monkeypatch.setattr(caretaker, "look_around", lambda known=(): (post.found, post.blind))
    monkeypatch.setattr(caretaker, "leave_marks", lambda **marks: post.marks.append(marks))
    return post


DISK = Finding("disk", "The disk is 90% full.")
LOOK_AROUND = caretaker.look_around


def looks(clock, number=1, minutes=5):
    """`number` runs of the timer."""
    for _ in range(number):
        clock.at += timedelta(minutes=minutes)
        caretaker.watch()


def test_a_problem_is_told_once_then_every_day_then_that_it_is_over(post, clock):
    caretaker.watch()
    assert post.sent == []
    post.found = {"disk": [DISK]}
    caretaker.watch()
    [(subject, text)] = post.sent
    assert subject == "Smart Academic Adviser: The disk is 90% full."
    assert "NEEDS ATTENTION\n- The disk is 90% full.\n" in text and "Claude Code" in text
    looks(clock, 12 * 23)  # nearly a day of looks
    assert len(post.sent) == 1
    clock.at = NIGHT + timedelta(days=1)
    caretaker.watch()
    assert len(post.sent) == 2
    assert "- The disk is 90% full. (since 25 December at 02:00)" in post.sent[1][1]
    post.found = {"disk": []}
    looks(clock, 6)  # it was not seen for 25 minutes: too early to say so
    assert len(post.sent) == 2
    looks(clock, 6)
    assert len(post.sent) == 3
    subject, text = post.sent[2]
    assert subject == "Smart Academic Adviser: everything is fine again"
    lasted = "(from 25 December at 02:00 to 26 December at 02:05)"
    assert f"OVER, this is no longer so\n- The disk is 90% full. {lasted}\n" in text
    assert "Claude Code" not in text


def test_only_what_is_new_has_to_last_a_minute_and_a_half(post, clock, monkeypatch):
    monkeypatch.setattr(caretaker, "look_around", LOOK_AROUND)
    monkeypatch.setattr(caretaker, "LOOKS", {"disk": lambda: [DISK]})
    caretaker.watch()
    assert clock.slept == [0, 30, 30, 30]
    clock.slept.clear()
    caretaker.watch()
    assert clock.slept == [0] and len(post.sent) == 1


def test_what_can_wait_is_told_again_after_a_week(post, clock):
    post.found = {"updates": [Finding("updates", "Updates wait.", remind=7)]}
    for day in range(8):
        clock.at = NIGHT + timedelta(days=day)
        caretaker.watch()
    assert len(post.sent) == 2


def test_a_message_that_could_not_leave_is_sent_at_the_next_look(post, clock):
    post.found, post.refuses = {"disk": [DISK]}, True
    with pytest.raises(Trouble):
        caretaker.watch()
    assert post.marks == []  # a caretaker that cannot write counts as silent
    clock.at += timedelta(minutes=5)
    post.refuses = False
    caretaker.watch()
    assert len(post.sent) == 1 and len(post.marks) == 1
    assert "(since 25 December at 02:00)" in post.sent[0][1]


def test_that_it_is_over_is_not_lost_when_the_mail_fails(post, clock):
    post.found = {"disk": [DISK]}
    caretaker.watch()
    post.found, post.refuses = {"disk": []}, True
    looks(clock, 6)
    with pytest.raises(Trouble):
        looks(clock)
    post.refuses = False
    looks(clock, 3)
    assert [subject for subject, _ in post.sent][1:] == [
        "Smart Academic Adviser: everything is fine again"
    ]


def test_a_look_that_could_not_be_done_solves_nothing(post, clock):
    post.found = {"disk": [DISK]}
    caretaker.watch()
    post.found, post.blind = (
        {"disk": [Finding("blind disk", "The disk could not be checked.")]},
        {"disk"},
    )
    looks(clock, 24)
    assert len(post.sent) == 2 and "OVER" not in post.sent[1][1]
    post.found, post.blind = {"disk": [DISK]}, set()
    looks(clock, 24)  # the disk was told before; only the look itself is fine again
    assert len(post.sent) == 3
    assert post.sent[2][0] == "Smart Academic Adviser: 1 solved, 1 still open"


def test_a_certificate_that_ran_out_is_not_over(post, clock, monkeypatch):
    """The website goes away with it, and then nobody sees the certificate any more."""
    monkeypatch.setattr(caretaker, "look_around", LOOK_AROUND)
    monkeypatch.setattr(caretaker, "LOOKS", {"website": caretaker.look_at_site})
    page(monkeypatch, [(200, 5)])
    caretaker.watch()
    page(monkeypatch, [caretaker.ssl.SSLCertVerificationError(1, "certificate has expired")])
    looks(clock, 24)
    page(monkeypatch, [(200, 90)])
    looks(clock, 24)
    warned, away, over = [text for _, text in post.sent]
    assert warned.count("ends in 5 days") == 2  # the address with and without www
    assert "The website does not work" in away and "OVER" not in away
    assert over.count("ends in 5 days") == 2 and over.count("The website does not work") == 1


def test_a_database_that_hangs_holds_no_message_back(post, clock, monkeypatch):
    monkeypatch.setattr(caretaker, "look_around", LOOK_AROUND)
    monkeypatch.setattr(caretaker, "DOCKER", HANGS)
    page(monkeypatch, [ConnectionRefusedError()])

    def database():
        with caretaker.Conversation("database", "advisor", wait=1) as live:
            return live.ask("SELECT 1")

    here = {"website": caretaker.look_at_site, "database": database}
    monkeypatch.setattr(caretaker, "LOOKS", here)
    caretaker.watch()
    [(_, text)] = post.sent
    assert "The website does not work" in text
    assert "The database could not be checked: the database did not answer." in text


def test_something_that_happened_is_told_once_and_never_solved(post, clock):
    happened = Finding("error /x/", "The page /x/ ended with an error.", once=True)

    def hours(number, *with_it):
        for hour in range(number):
            post.found = {"error lines": [happened] if hour in with_it else []}
            caretaker.watch()
            clock.at += timedelta(hours=1)

    hours(90, 0, 1, 40, 87)  # never two days of silence between them: one piece of news
    assert len(post.sent) == 1
    hours(45, 44)
    assert len(post.sent) == 1
    hours(51, 50)
    assert len(post.sent) == 2


def test_what_happened_while_no_mail_could_leave_is_told_later(post, clock):
    """An error line is read for ten minutes only; the mail service can be away for longer."""
    happened = Finding("error /x/", "The page /x/ ended with an error.", once=True)
    post.found, post.refuses = {"error lines": [happened]}, True
    for _ in range(3):
        with pytest.raises(Trouble):
            caretaker.watch()
        clock.at += timedelta(minutes=5)
        post.found = {"error lines": []}
        if _ == 0:
            post.found["disk"] = [DISK]
    post.refuses = False
    for _ in range(3):
        caretaker.watch()
        clock.at += timedelta(minutes=5)
    [(_, text)] = post.sent
    assert text.count("The page /x/ ended with an error.") == 1
    post.found["error lines"] = [happened]
    caretaker.watch()
    assert len(post.sent) == 1


def test_a_problem_that_was_gone_before_a_message_could_leave_is_told_as_over(post, clock):
    post.found, post.refuses = {"disk": [DISK]}, True
    with pytest.raises(Trouble):
        caretaker.watch()
    post.found, post.refuses = {"disk": []}, False
    looks(clock, 24)
    [(subject, text)] = post.sent
    assert "OVER, this is no longer so\n- The disk is 90% full. (from 25 Dec" in text


def test_what_comes_and_goes_every_few_minutes_is_one_problem(post, clock):
    for look in range(12 * 23):
        post.found = {"disk": [DISK] if look % 2 else []}
        looks(clock)
    assert len(post.sent) == 1 and len(post.marks) == 12 * 23


def test_every_outage_of_a_day_is_told_at_once(post, clock):
    """Down for ten minutes at 03:00 and at 06:00, and from 14:00 for six hours."""
    away = [(60, 70), (240, 250), (720, 1080)]
    told = []
    for minute in range(5, 24 * 60, 5):
        down = any(start <= minute < end for start, end in away)
        post.found = {"website": [Finding("site", "The website is down.")] if down else []}
        looks(clock)
        told += [minute] * (len(post.sent) - len(told))
    assert told == [60, 100, 240, 280, 720, 1110]
    assert "- The website is down.\n" in post.sent[4][1]  # new, and not "since 03:00"


def test_what_comes_back_every_hour_does_not_flood(post, clock):
    for minute in range(0, 24 * 60, 5):
        post.found = {"disk": [DISK] if minute % 60 == 0 else []}
        looks(clock)
    assert 10 < len(post.sent) <= 21


def test_a_problem_that_was_gone_has_to_last_again(post, clock, monkeypatch):
    """A restart a few minutes later must not count as the same problem."""
    known = []

    def look_around(**how):
        known.append(how["known"])
        return post.found, set()

    monkeypatch.setattr(caretaker, "look_around", look_around)
    for found in ([DISK], [DISK], [], []):
        post.found = {"disk": found}
        looks(clock)
    assert known == [set(), {"disk"}, {"disk"}, set()]


def test_a_flood_is_gathered_and_nothing_of_it_is_lost(post, clock, monkeypatch):
    """A new error every five minutes, and in the middle of it the website goes away."""
    left, away = [], NIGHT + timedelta(hours=8)
    post.found = {"website": [], "error lines": []}

    def mail(subject, text):
        left.append(clock.at)
        post(subject, text)

    monkeypatch.setattr(caretaker, "mail", mail)
    for number in range(12 * 20):
        happened = Finding(f"error {number}", f"Error {number}.", once=True)
        post.found["error lines"] = [happened]
        if clock.at >= away:
            post.found["website"] = [Finding("site", "The website does not work.")]
        looks(clock)
    pauses = [later - earlier for earlier, later in zip(left, left[1:], strict=False)]
    assert pauses[:4] == [timedelta(minutes=5)] * 4
    assert set(pauses[4:]) == {timedelta(minutes=90)}
    assert ["This is a busy day" in text for _, text in post.sent][:6] == [False] * 4 + [
        True,
        False,
    ]
    everything = "".join(text for _, text in post.sent)
    told = 12 * 20 - 18  # the others wait for the next message
    assert [everything.count(f"- Error {number}.\n") for number in range(told)] == [1] * told
    alarms = [at for at, (_, text) in zip(left, post.sent, strict=True) if "website" in text]
    assert timedelta(0) <= alarms[0] - away <= timedelta(minutes=90)


@pytest.mark.parametrize("error", [Trouble("refused"), PermissionError(), SystemExit(1)])
def test_messages_that_could_not_leave_do_not_count(post, clock, monkeypatch, error):
    def mail(subject, text):
        raise error

    post.found = {"disk": [DISK]}
    with monkeypatch.context() as patch:
        patch.setattr(caretaker, "mail", mail)
        for _ in range(30):
            with pytest.raises(type(error)):
                looks(clock)
    looks(clock)
    assert len(post.sent) == 1 and len(caretaker.load(caretaker.STATE)["sent"]) == 1


def test_a_disk_that_takes_nothing_any_more_stops_no_message(post, home, monkeypatch, clock):
    """What was told lies in the memory of the server, and no look writes to the disk."""
    real = Path.open

    def open_(path, mode="r", *more, **how):
        if path.is_relative_to(home) and mode != "r":
            raise OSError(28, "No space left on device")
        return real(path, mode, *more, **how)

    monkeypatch.setattr(Path, "open", open_)
    monkeypatch.setattr(caretaker, "look_around", LOOK_AROUND)
    looking = {"disk": lambda: [DISK], "backups": caretaker.look_at_backups}
    monkeypatch.setattr(caretaker, "LOOKS", looking)
    looks(clock, 12)
    [(_, text)] = post.sent
    assert "The disk is 90% full." in text and "The backup of last night is missing" in text
    assert len(post.marks) == 12


def test_without_a_memory_nothing_leaves_and_it_counts_as_silent(post, monkeypatch):
    """The same message would leave every five minutes. This is what GitHub tells."""

    def save(path, value):
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(caretaker, "save", save)
    post.found = {"disk": [DISK]}
    for _ in range(3):
        with pytest.raises(OSError):
            caretaker.watch()
    assert post.sent == [] and post.marks == []


def test_many_things_make_one_message(post):
    post.found = {"disk": [DISK], "backups": [Finding("copy", "Nothing was fetched.")]}
    caretaker.watch()
    [(subject, text)] = post.sent
    assert subject == "Smart Academic Adviser: The disk is 90% full. (and 1 more)"
    assert text.count("\n- ") == 2


def test_a_subject_stays_short():
    news = caretaker.News(["x" * 400], [], [], {})
    subject, text = caretaker.letter(news, NIGHT)
    assert len(subject) == 150 and "x" * 400 in text


class Service:
    """Stands for the mail service's HTTPS connection."""

    status, seen = 201, []

    def __init__(self, host, timeout):
        self.host = host

    def request(self, method, path, body, headers):
        Service.seen.append((method, self.host + path, json.loads(body), headers))

    def getresponse(self):
        return namedtuple("answer", "status")(Service.status)

    def close(self):
        pass


@pytest.fixture
def service(monkeypatch, tmp_path):
    settings = tmp_path / "mail.env"
    settings.write_text("BREVO_API_KEY=made-up=key\nBREVO_FROM_EMAIL=site@example.invalid\n")
    monkeypatch.setattr(caretaker, "MAIL_FILE", settings)
    monkeypatch.setattr(caretaker, "MAIL_TO", "owner@example.invalid")
    monkeypatch.setattr(caretaker.http.client, "HTTPSConnection", Service)
    Service.status, Service.seen = 201, []
    return Service


def test_a_message_goes_straight_to_the_mail_service(service):
    caretaker.mail("Subject", "Text")
    [(method, address, body, headers)] = service.seen
    assert (method, address) == ("POST", "api.brevo.com/v3/smtp/email")
    assert headers["api-key"] == "made-up=key"
    assert body["to"] == [{"email": "owner@example.invalid"}]
    assert (body["subject"], body["textContent"]) == ("Subject", "Text")


def test_a_refused_message_is_trouble_and_the_key_stays_secret(service, monkeypatch):
    service.status = 401
    with pytest.raises(Trouble) as caught:
        caretaker.mail("Subject", "Text")
    assert str(caught.value) == "the mail service refused the message (401)"
    for name, value in (("MAIL_TO", ""), ("MAIL_FILE", Path("nowhere.env"))):
        with monkeypatch.context() as patch:
            patch.setattr(caretaker, name, value)
            with pytest.raises(Trouble, match="settings are missing"):
                caretaker.mail("Subject", "Text")


# ---------------------------------------------------------------- how it is started


def test_the_marks_name_the_last_look_and_the_last_good_backup(home, database, monkeypatch):
    monkeypatch.setattr(caretaker, "LOOKS", {})
    caretaker.watch()
    [sql] = database.asked[-1:]
    assert "caretaker:watch" in sql and "caretaker:backup" not in sql
    add(home, NIGHT - timedelta(days=1))
    add(home, NIGHT - timedelta(hours=3))
    caretaker.watch()
    [sql] = database.asked[-1:]
    assert "('caretaker:watch', '2026-12-24T23:00:00Z', 0, 0)" in sql
    assert "('caretaker:backup', '2026-12-24T20:00:00Z', 0, 0)" in sql


def test_the_words_on_the_command_line(monkeypatch, capsys):
    done = []
    monkeypatch.setattr(caretaker, "backup", lambda: {"name": "advisor-1", "made": "then"})
    monkeypatch.setattr(caretaker, "leave_marks", lambda **marks: done.append(marks))
    monkeypatch.setattr(caretaker, "watch", lambda: done.append("watch"))
    monkeypatch.setattr(caretaker, "mail", lambda *words: done.append(words))
    assert caretaker.main(["backup"]) == 0 and "advisor-1" in capsys.readouterr().out
    assert caretaker.main(["watch"]) == caretaker.main(["message", "Hello"]) == 0
    assert done == [  # the site knows of a new backup at once
        {"backup": "then"},
        "watch",
        ("Smart Academic Adviser: a test message", "Hello\n"),
    ]
    assert caretaker.main([]) == caretaker.main(["restore"]) == 2
    monkeypatch.setattr(caretaker, "backup", lambda: (_ for _ in ()).throw(Trouble("why")))
    assert caretaker.main(["backup"]) == 1 and "TROUBLE: why" in capsys.readouterr().err


def test_the_status_sends_nothing_and_remembers_nothing(home, monkeypatch, capsys, clock):
    add(home, NIGHT)
    monkeypatch.setattr(caretaker, "LOOKS", {"disk": lambda: [DISK], "updates": list})
    monkeypatch.setattr(caretaker, "mail", lambda *_: pytest.fail("a message was sent"))
    before = sorted(home.iterdir())
    assert caretaker.main(["status"]) == 0 and clock.slept == [0]
    assert capsys.readouterr().out.splitlines() == [
        "disk: The disk is 90% full.",
        "updates: fine",
        "backup 2026-12-24T23:00:00Z: 1 bytes, 1 tables, whole",
    ]
    assert sorted(home.iterdir()) == before and not caretaker.STATE.exists()


def test_the_timers_start_what_the_installer_installs():
    ops = ROOT / "ops"
    installer = (ops / "install.sh").read_text(encoding="utf-8")
    [target] = re.findall(r"install -D -m 644 caretaker\.py (\S+)", installer)
    for name, word in (("backup", "backup"), ("watch", "watch")):
        unit = (ops / f"advisor-{name}.service").read_text(encoding="utf-8")
        assert f"ExecStart=/usr/bin/python3 {target} {word}\n" in unit
        assert "EnvironmentFile=/etc/advisor-caretaker.env\n" in unit
        # Behind sudo a command that hangs cannot be ended, and then no message leaves.
        assert "SupplementaryGroups=docker\nEnvironment=CARETAKER_DOCKER=docker\n" in unit
        assert f"advisor-{name}.service advisor-{name}.timer" in installer
    night = (ops / "advisor-backup.timer").read_text(encoding="utf-8")
    assert "OnCalendar=*-*-* 23:00:00 UTC\n" in night  # 02:00 in Madinah
    assert "OnUnitInactiveSec=5min\n" in (ops / "advisor-watch.timer").read_text(encoding="utf-8")
    [memory] = re.findall(r"^RuntimeDirectory=(\S+)\n", unit, re.MULTILINE)  # of the looks
    assert "RuntimeDirectoryPreserve=yes\n" in unit
    assert caretaker.setting("STATE", "") == ""
    assert f'"/run/{memory}/state.json"' in (ops / "caretaker.py").read_text(encoding="utf-8")
    # nothing that belongs on the server alone may stand in this public folder
    everything = "".join(
        path.read_text(encoding="utf-8") for path in ops.iterdir() if path.is_file()
    )
    assert not re.search(r"\b\d{1,3}(\.\d{1,3}){3}\b", everything.replace("127.0.0.1", ""))
    assert not re.search(r"[\w.]+@(?!example)[\w-]+\.\w+", everything)
