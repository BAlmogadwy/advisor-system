"""GitHub looks at the website from outside (ops/site_check.py): when does a run end red?

A red run is an email to the owner, so it has to come at once, and it must not come every
ten minutes.
"""

import http.server
import json
import subprocess
import threading
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
import yaml

from ops import site_check

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def github(monkeypatch):
    """`github.red` has the time since the last run of each workflow that ended red."""

    class GitHub:
        red, broken, asked = {}, False, []

        def run(self, words, **_):
            self.asked.append(words)
            [file] = [name for name in self.red if f"/workflows/{name}/" in words[2]] or [""]
            at = datetime.now(UTC) - self.red[file] if file else None
            out = f"{at:%Y-%m-%dT%H:%M:%SZ}\n" if at else ""
            return subprocess.CompletedProcess(words, int(self.broken), stdout=out)

    github = GitHub()
    github.asked, github.red = [], {}
    monkeypatch.setenv("GITHUB_REPOSITORY", "owner/repository")
    monkeypatch.setattr(site_check.subprocess, "run", github.run)
    monkeypatch.setattr(site_check.time, "sleep", lambda seconds: None)
    return github


def looks(monkeypatch, *answers):
    left = list(answers)
    monkeypatch.setattr(site_check, "look", lambda: left.pop(0) if len(left) > 1 else left[0])


def run(monkeypatch, word):
    """One run of the workflow whose file calls `word`."""
    [file] = [name for name, called in WORKFLOWS.items() if called == word]
    where = f"owner/repository/.github/workflows/{file}@refs/heads/master"
    monkeypatch.setenv("GITHUB_WORKFLOW_REF", where)
    return site_check.main([word])


WORKFLOWS = {"website.yml": "website", "website-warnings.yml": "warnings"}
AWAY = ("The website does not answer (TimeoutError).", [])
FINE = ("", [])
OLD = ("", ["The certificate of the website ends in 3 days and was not renewed."])


@pytest.mark.parametrize("word", ["website", "warnings"])
def test_a_website_that_works_ends_green(monkeypatch, github, capsys, word):
    looks(monkeypatch, FINE)
    assert run(monkeypatch, word) == 0
    assert capsys.readouterr().out == "Nothing to tell.\n" and github.asked == []


def test_a_restart_is_no_failure_but_a_minute_is(monkeypatch, github):
    looks(monkeypatch, AWAY, AWAY, AWAY, FINE)
    assert run(monkeypatch, "website") == 0
    looks(monkeypatch, AWAY, AWAY, AWAY, AWAY, FINE)
    assert run(monkeypatch, "website") == 1


@pytest.mark.parametrize(
    ("word", "answer", "red", "ends"),
    [
        ("website", AWAY, None, 1),
        ("website", AWAY, timedelta(minutes=59), 0),
        ("website", AWAY, timedelta(minutes=61), 1),
        ("warnings", OLD, None, 1),
        ("warnings", OLD, timedelta(minutes=61), 0),
        ("warnings", OLD, timedelta(hours=23, minutes=59), 0),
        ("warnings", OLD, timedelta(hours=24, minutes=1), 1),
    ],
)
def test_one_email_an_hour_or_one_a_day(monkeypatch, github, capsys, word, answer, red, ends):
    looks(monkeypatch, answer)
    [file] = [name for name, called in WORKFLOWS.items() if called == word]
    github.red = {file: red} if red else {}
    assert run(monkeypatch, word) == ends
    text = answer[0] or answer[1][0]
    assert f"::{'error' if ends else 'warning'}::{text}\n" in capsys.readouterr().out
    [words] = github.asked
    assert words[:2] == ["gh", "api"]
    assert words[2] == (
        f"repos/owner/repository/actions/workflows/{file}/runs?status=failure&per_page=1"
    )


def test_a_warning_never_keeps_quiet_about_a_website_that_is_down(monkeypatch, github):
    """The certificate is told at 10:26, and at 10:33 the server is gone."""
    looks(monkeypatch, OLD)
    assert run(monkeypatch, "website") == 0  # what can wait is the other one's business
    assert run(monkeypatch, "warnings") == 1
    github.red = {"website-warnings.yml": timedelta(minutes=7)}
    looks(monkeypatch, AWAY)
    assert run(monkeypatch, "website") == 1
    assert run(monkeypatch, "warnings") == 0  # one email about it is enough


def test_when_github_does_not_answer_it_is_told(monkeypatch, github):
    looks(monkeypatch, AWAY)
    github.red, github.broken = {"website.yml": timedelta(minutes=5)}, True
    assert run(monkeypatch, "website") == 1


def test_another_word_is_refused(monkeypatch, github, capsys):
    looks(monkeypatch, FINE)
    assert site_check.main([]) == site_check.main(["everything"]) == 2
    assert "site_check.py warnings" in capsys.readouterr().err


@pytest.fixture
def website(monkeypatch):
    """A real server on this computer; only the encryption is left out."""

    class Answer(http.server.BaseHTTPRequestHandler):
        status, body, days = 200, b'{"status": "ok"}', 60

        def do_GET(self):
            Answer.path_asked = self.path
            self.send_response(Answer.status)
            self.end_headers()
            self.wfile.write(Answer.body)

        def log_message(self, *_):
            pass

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Answer)
    threading.Thread(target=server.serve_forever, daemon=True).start()

    class Connection(http.client.HTTPConnection):
        def __init__(self, host, timeout):
            assert host == "smartacademicadviser.online"
            super().__init__("127.0.0.1", server.server_port, timeout=timeout)

        def connect(self):
            super().connect()
            real = self.sock
            ends = datetime.now(UTC) + timedelta(days=Answer.days, hours=1)

            class Sock:
                def getpeercert(self):
                    return {"notAfter": f"{ends:%b %d %H:%M:%S %Y} GMT"}

                def __getattr__(self, name):
                    return getattr(real, name)

            self.sock = Sock()

    monkeypatch.setattr(site_check.http.client, "HTTPSConnection", Connection)
    yield Answer
    server.shutdown()
    server.server_close()


def test_what_one_look_sees(website):
    assert site_check.look() == ("", []) and website.path_asked == "/health/"
    website.days = 13
    assert site_check.look() == (
        "",
        ["The certificate of the website ends in 13 days and was not renewed."],
    )
    website.days = 14
    for caretaker in ("ok", "unknown"):
        website.body = json.dumps({"status": "ok", "caretaker": caretaker}).encode()
        assert site_check.look() == ("", [])
    website.body = b'{"status": "ok", "caretaker": "silent"}'
    assert site_check.look() == (
        "",
        ["The caretaker on the server has stopped looking or cannot write."],
    )
    for body in (b"<h1>Buy this domain</h1>", b"[]", b""):
        website.body = body
        assert site_check.look()[0] == "The health page of the website shows something else."
    website.status = 503
    assert site_check.look() == ("The website answers with error 503.", [])


def test_a_server_that_is_gone(monkeypatch):
    class Gone:
        def __init__(self, host, timeout):
            pass

        def connect(self):
            raise ConnectionRefusedError

        def close(self):
            pass

    monkeypatch.setattr(site_check.http.client, "HTTPSConnection", Gone)
    assert site_check.look() == ("The website does not answer (ConnectionRefusedError).", [])


@pytest.mark.parametrize(
    ("file", "times"),
    [("website.yml", "3-59/10 * * * *"), ("website-warnings.yml", "26 * * * *")],
)
def test_github_runs_it_by_the_clock_and_only_reads(file, times):
    workflow = yaml.safe_load((ROOT / ".github/workflows" / file).read_text(encoding="utf-8"))
    assert workflow[True]["schedule"] == [{"cron": times}]  # `on:` is read as True
    assert workflow["permissions"] == {"contents": "read", "actions": "read"}
    # A run that waits behind another one is cancelled by the next, and GitHub writes about it.
    assert "concurrency" not in workflow
    steps = workflow["jobs"]["look"]["steps"]
    called = [step["run"] for step in steps if "run" in step]
    assert called == [f"python3 ops/site_check.py {WORKFLOWS[file]}"]
