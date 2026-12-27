# mypy: disable-error-code="no-untyped-def"

from __future__ import annotations

import json
import os
import re
import shlex
from fnmatch import fnmatch
from io import StringIO
from pathlib import Path

import pytest
from django.core.management import call_command
from django.core.management.base import CommandError

from core.management.commands.import_timetable_delta import _parse_expected_counts
from core.services.timetable_delta_import import EXPECTED_OPERATION_KEYS
from tests.section_terms import offer_again
from tests.timetable_sites import (
    FIRST,
    SECOND,
    for_programmes,
    frozen,
    in_state,
    leave,
    register,
    rows_of,
    section,
    student,
)

RUNBOOK = Path(__file__).resolve().parents[1] / "RELEASE_RUNBOOK.md"


def test_expected_count_parser_requires_supported_unique_nonnegative_keys():
    values = [f"{key}={index}" for index, key in enumerate(EXPECTED_OPERATION_KEYS)]
    assert _parse_expected_counts(values) == {
        key: index for index, key in enumerate(EXPECTED_OPERATION_KEYS)
    }

    with pytest.raises(CommandError, match="supported KEY=COUNT"):
        _parse_expected_counts(["accounts_deleted=1"])
    with pytest.raises(CommandError, match="Duplicate"):
        _parse_expected_counts(["sections_created=1", "sections_created=1"])
    with pytest.raises(CommandError, match="cannot be negative"):
        _parse_expected_counts(["sections_created=-1"])


def _said(command: str, *args: str, **options: object) -> str:
    out = StringIO()
    call_command(command, *args, stdout=out, **options)
    return out.getvalue()


@pytest.mark.django_db(transaction=True)
@pytest.mark.parametrize(
    ("state", "term"), [("A", FIRST), ("B", FIRST), ("B", SECOND), ("C", SECOND)]
)
def test_the_three_commands_bring_the_registrations_of_a_term_online(tmp_path, state, term):
    in_state(state)
    new, less, stays = student(700001), student(700002), student(700003, "DS")
    known = section(term, "AI 101", "M1", "SUN 09:00 10:00 R1")
    unknown = section(term, "AI 102", "M1", "MON 09:00 10:00 R2")
    for_programmes(known, "import", "AI")
    register(new, known, unknown)
    register(less, known)
    register(stays, known)
    if state != "A":
        offer_again(*(FIRST if term == SECOND else SECOND))
    target = frozen(tmp_path / "target.sqlite3")
    # The live site has one section, without its room, and an older set of registrations.
    unknown.delete()
    known.meetings.update(room="")
    leave(new, known)
    register(less, section(term, "AI 199", "M1", "WED 09:00 10:00"))
    other = rows_of(FIRST if term == SECOND else SECOND)

    named = {"year": term.year, "term": term.term, "output": str(tmp_path / "baseline.json")}
    _said("export_timetable_baseline", **named)
    file = {**named, "baseline": named["output"], "target": str(target)}
    file["output"] = delta = str(tmp_path / "delta.json")
    _said("export_timetable_delta", **file)

    before = rows_of(term)
    dry_run = _said("import_timetable_delta", delta).splitlines()
    assert dry_run[:5] == [
        f"Term {term}: the registrations of 2 student(s) change.",
        "  Registrations: 2 added, 1 removed.",
        "  Students left with none: 0.",
        "  Sections: 1 created, 1 changed.",
        "  Meetings (a time in a room): 2 added, 0 changed, 1 removed.",
    ]
    details = json.loads(dry_run[5])
    assert details["mode"] == "dry_run"
    assert dry_run[6].startswith("DRY RUN ONLY")
    assert rows_of(term) == before
    with pytest.raises(CommandError, match="requires --expect-sha256"):
        call_command("import_timetable_delta", delta, apply=True)

    applied = _said(
        "import_timetable_delta",
        delta,
        apply=True,
        expect_sha256=details["artifact_sha256"],
        expect_base_state_sha256=details["base_state_sha256"],
        expect_count=[f"{key}={count}" for key, count in details["operations"].items()],
    ).splitlines()
    assert applied[:5] == dry_run[:5]
    assert json.loads(applied[5])["mode"] == "applied"
    assert rows_of(FIRST if term == SECOND else SECOND) == other

    again = _said("import_timetable_delta", delta)
    assert again.startswith(f"Term {term}: what this file changes is in place already.\n")
    assert "TARGET ALREADY PRESENT" in again
    assert "zero writes were performed" in again
    assert "DRY RUN ONLY" not in again

    _said("export_timetable_baseline", **named, force=True)
    with pytest.raises(CommandError, match=f"Nothing to publish.*{term}"):
        call_command("export_timetable_delta", **file, force=True, stdout=StringIO())


def _commands(step: int) -> str:
    """The code of one step of the runbook, each command in one line."""
    runbook = RUNBOOK.read_text(encoding="utf-8")
    steps = runbook.partition("### Make the file and apply it\n")[2].partition("\n## ")[0]
    text = re.split(r"\n\d\. \*\*", steps)[step]
    return "".join(re.findall(r"```sh\n(.*?)```", text, re.DOTALL)).replace("\\\n", " ")


def _take(step: int, folder: Path, printed: dict | None = None) -> str:
    """What the program of a step says, started as the runbook spells it, with what the dry run
    ``printed`` in the open places. Both computers are one folder here: a file that is sent from
    one to the other is there already."""
    spelled = _commands(step).partition("manage.py ")[2].partition("\n")[0]
    spelled = re.sub(r"(\w+)=<n>", lambda one: f"{one[1]}={printed['operations'][one[1]]}", spelled)
    spelled = re.sub(r"<(\w+)>", lambda one: printed[one[1]], spelled)
    command, *args = (
        str(folder / Path(one).name) if one.startswith(("/tmp/", "outputs/")) else one
        for one in shlex.split(spelled)
    )
    return _said(command, *args)


@pytest.mark.django_db(transaction=True)
def test_the_steps_of_the_runbook_work_as_they_are_spelled_and_can_begin_again(tmp_path):
    """State B, and 1448/2 as in the runbook. A room changes online while the file is on its way:
    back to step 1, and the files of the first try are still there."""
    in_state("B")
    who, at = student(700001), section(SECOND, "AI 101", "M1", "SUN 09:00 10:00 R1")
    register(who, at)
    frozen(tmp_path / "timetable-copy.sqlite3")
    leave(who, at)
    _take(1, tmp_path)
    _take(3, tmp_path)
    at.meetings.update(room="R2")
    with pytest.raises(CommandError, match="something of it changed here after the baseline"):
        _take(4, tmp_path)

    _take(1, tmp_path)
    _take(3, tmp_path)
    printed = json.loads(_take(4, tmp_path).splitlines()[5])
    assert json.loads(_take(5, tmp_path, printed).splitlines()[5])["mode"] == "applied"
    assert "what this file changes is in place already" in _take(6, tmp_path)

    # Step 7 deletes what the steps wrote on the scraping computer, and nothing else there. The
    # digest of the baseline is a file of the server alone.
    (tmp_path / "timetable-results.csv").touch()
    deleted = re.findall(r"outputs/([\w*.-]+)", _commands(7))
    left = {name for name in os.listdir(tmp_path) if not any(fnmatch(name, one) for one in deleted)}
    assert left == {"timetable-baseline.json.sha256", "timetable-results.csv"}
