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
    """`github.red` is the time since the last run that ended red."""

    class GitHub:
        red, broken, asked = None, False, []

        def run(self, words, **_):
            self.asked.append(words)
            at = datetime.now(UTC) - self.red if self.red else None
            out = f"{at:%Y-%m-%dT%H:%M:%SZ}\n" if at else ""
            return subprocess.CompletedProcess(words, int(self.broken), stdout=out)

    github = GitHub()
    github.asked = []
    monkeypatch.setenv("GITHUB_REPOSITORY", "owner/repository")
    monkeypatch.setattr(site_check.subprocess, "run", github.run)
    monkeypatch.setattr(site_check.time, "sleep", lambda seconds: None)
    return github


def looks(monkeypatch, *answers):
    left = list(answers)
    monkeypatch.setattr(site_check, "look", lambda: left.pop(0) if len(left) > 1 else left[0])


AWAY = ("The website does not answer (TimeoutError).", [])
FINE = ("", [])
OLD = ("", ["The certificate of the website ends in 3 days and was not renewed."])


def test_a_website_that_works_ends_green(monkeypatch, github, capsys):
    looks(monkeypatch, FINE)
    assert site_check.main() == 0
    assert capsys.readouterr().out == "The website works.\n" and github.asked == []


def test_a_restart_is_no_failure_but_a_minute_is(monkeypatch, github):
    looks(monkeypatch, AWAY, AWAY, AWAY, FINE)
    assert site_check.main() == 0
    looks(monkeypatch, AWAY, AWAY, AWAY, AWAY, FINE)
    assert site_check.main() == 1


@pytest.mark.parametrize(
    ("answer", "red", "ends"),
    [
        (AWAY, None, 1),
        (AWAY, timedelta(minutes=59), 0),
        (AWAY, timedelta(minutes=61), 1),
        (OLD, None, 1),
        (OLD, timedelta(minutes=61), 0),
        (OLD, timedelta(hours=23, minutes=59), 0),
        (OLD, timedelta(hours=24, minutes=1), 1),
    ],
)
def test_one_email_an_hour_or_one_a_day(monkeypatch, github, capsys, answer, red, ends):
    looks(monkeypatch, answer)
    github.red = red
    assert site_check.main() == ends
    text = answer[0] or answer[1][0]
    assert f"::{'error' if ends else 'warning'}::{text}\n" in capsys.readouterr().out
    [words] = github.asked
    assert words[:2] == ["gh", "api"]
    assert words[2] == (
        "repos/owner/repository/actions/workflows/website.yml/runs?status=failure&per_page=1"
    )


def test_when_github_does_not_answer_it_is_told(monkeypatch, github):
    looks(monkeypatch, AWAY)
    github.red, github.broken = timedelta(minutes=5), True
    assert site_check.main() == 1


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


def test_github_runs_it_every_ten_minutes_and_only_reads():
    path = ROOT / ".github/workflows/website.yml"
    workflow = yaml.safe_load(path.read_text(encoding="utf-8"))
    assert workflow[True]["schedule"] == [{"cron": "3-59/10 * * * *"}]  # `on:` is read as True
    assert workflow["permissions"] == {"contents": "read", "actions": "read"}
    # A run that waits behind another one is cancelled by the next, and GitHub writes about it.
    assert "concurrency" not in workflow
    steps = workflow["jobs"]["look"]["steps"]
    assert [step["run"] for step in steps if "run" in step] == ["python3 ops/site_check.py"]
    assert f"workflows/{path.name}/runs" in (ROOT / "ops/site_check.py").read_text(encoding="utf-8")
