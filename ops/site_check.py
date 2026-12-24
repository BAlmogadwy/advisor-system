"""Does the website work, seen from outside?

GitHub runs this every ten minutes (.github/workflows/website.yml) and sends an email when a
run ends red. The server has its own caretaker (caretaker.py), but a server that is gone
cannot write. To send one email and not one every ten minutes:

- the website does not work: red, but only once an hour;
- anything that can wait (the certificate, a silent caretaker): red, but only once a day.
"""

from __future__ import annotations

import http.client
import json
import os
import ssl
import subprocess
import sys
import time
from datetime import UTC, datetime, timedelta
from typing import Any

SITE = "smartacademicadviser.online"
CERTIFICATE_DAYS = 14


def look() -> tuple[str, list[str]]:
    """(why the website does not work, or ""; what can wait)"""
    door = http.client.HTTPSConnection(SITE, timeout=20)
    try:
        door.connect()
        certificate: Any = door.sock.getpeercert()
        ends = ssl.cert_time_to_seconds(certificate["notAfter"])
        door.request("GET", "/health/", headers={"User-Agent": "advisor-site-check"})
        answer = door.getresponse()
        body = answer.read(4096)
    except (OSError, http.client.HTTPException) as error:
        why = str(getattr(error, "verify_message", "")) or type(error).__name__
        return f"The website does not answer ({why}).", []
    finally:
        door.close()
    if answer.status != 200:
        return f"The website answers with error {answer.status}.", []
    later = []
    days = int((ends - time.time()) // 86400)
    if days < CERTIFICATE_DAYS:
        later.append(f"The certificate of the website ends in {days} days and was not renewed.")
    try:
        says = json.loads(body).get("caretaker", "")
    except (ValueError, AttributeError):
        return "The health page of the website shows something else.", later
    if says == "silent":
        later.append("The caretaker on the server has stopped looking or cannot write.")
    return "", later


def told_within(hours: int) -> bool:
    """Did a run of this check end red, and so send an email, in the last hours?"""
    runs = f"repos/{os.environ['GITHUB_REPOSITORY']}/actions/workflows/website.yml/runs"
    asked = [
        "gh",
        "api",
        f"{runs}?status=failure&per_page=1",
        "--jq",
        ".workflow_runs[].updated_at",
    ]
    answer = subprocess.run(asked, capture_output=True, text=True, timeout=60)
    if answer.returncode or not answer.stdout.strip():
        return False  # when in doubt, tell
    last = datetime.strptime(answer.stdout.split()[0], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=UTC)
    return datetime.now(UTC) - last < timedelta(hours=hours)


def tell(lines: list[str], hours: int) -> int:
    """The end of this run: red, unless the email about it left within these hours."""
    told = told_within(hours)
    for line in lines:
        print(f"::{'warning' if told else 'error'}::{line}")
    if told:
        print(f"This run stays green: an email left within the last {hours} hours.")
    return 0 if told else 1


def main() -> int:
    wrong, later = "", list[str]()
    for pause in (0, 20, 20, 20):  # a release restarts the website
        time.sleep(pause)
        wrong, later = look()
        if not wrong:
            break
    if wrong:
        return tell([wrong], hours=1)
    if later:
        return tell(later, hours=24)
    print("The website works.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
