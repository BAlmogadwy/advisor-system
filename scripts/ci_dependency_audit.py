"""The package half of GitHub's security check: pip-audit, with exceptions that END.

A check that is always red hides the next problem.  So a known problem in an outside
package that cannot be corrected yet is accepted for a time, with a reason and a last
day.  After that day the entry no longer counts, and pip-audit turns the check red again.

When the check is red because of a package:

1. Update the package to a version that pip-audit names under "Fix Versions".
2. Only if there is none, or it cannot be taken yet, add the problem to ``ACCEPTED``:
   why the project can live with it, and until when.  Remove the entry again together
   with the update that corrects the problem.

Run it on the machine you work on with ``python scripts/ci_dependency_audit.py``.
"""

from __future__ import annotations

import subprocess
import sys
from datetime import UTC, date, datetime, timedelta
from typing import NamedTuple

# An entry counts only during the last 100 days before its end, so a problem that is
# accepted "until 2099" is not accepted at all.
LONGEST = timedelta(days=100)


class Accepted(NamedTuple):
    problem: str
    last_day: date
    why: str


ACCEPTED = (
    Accepted(
        "GHSA-rr9w-vmjp-9cg9",
        date(2027, 1, 15),
        "Pillow 13.0.0: the correction comes with 13.1.0, due on 2 January 2027. The app "
        "draws pictures of its own and never uses ImageMath, the part with the fault.",
    ),
    Accepted(
        "GHSA-6w46-j5rx-g56g",
        date(2027, 3, 31),
        "pytest 8.4.1: the correction needs pytest 9, a change of its own. Only somebody "
        "with an account on the machine that runs the tests could use the fault.",
    ),
)


def counts(entry: Accepted, today: date) -> bool:
    return today <= entry.last_day <= today + LONGEST


def main() -> int:
    today = datetime.now(UTC).date()
    options: list[str] = []
    for entry in ACCEPTED:
        if counts(entry, today):
            options += ["--ignore-vuln", entry.problem]
            state = f"accepted until {entry.last_day}"
        else:
            state = f"NOT accepted, {entry.last_day} is not within the next {LONGEST.days} days"
        print(f"{entry.problem}: {state}. {entry.why}", flush=True)
    # --strict: a package that could not be looked up must not pass as a good one.
    audit = subprocess.run([sys.executable, "-m", "pip_audit", "--strict", *options], check=False)
    if audit.returncode:
        print(
            "::error title=Security check::An outside package has a problem that is neither "
            "corrected nor accepted, or the packages could not be looked up. See the lines "
            "above; what to do is written in scripts/ci_dependency_audit.py."
        )
    return audit.returncode


if __name__ == "__main__":
    raise SystemExit(main())
