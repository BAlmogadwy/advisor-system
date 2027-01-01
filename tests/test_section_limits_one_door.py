"""The section limits are in one table with one door, and who asks names the side (ADR-036).

Men and women have limits of their own. A reader that forgot the side would size the women by the
men's number on the very day on which the two are different, and on no day before.
"""

from __future__ import annotations

import ast
import json
import re
from importlib import import_module
from pathlib import Path
from types import SimpleNamespace

import pytest
from django.apps import apps
from django.conf import settings
from django.db import IntegrityError, connection, transaction

from core.models import ProgrammeRequirement, SectionLimit
from core.services import db_admin_ops
from core.services.section_limits import limit_in_a_file, saved_limits
from tests.section_limits_support import limits_on_file, save_limit
from tests.test_programme_meeting_pattern_imports import (
    audit_details,
    oracle_row,
    super_admin_client,
)

pytestmark = pytest.mark.django_db

ROOT = Path(settings.BASE_DIR)
SOURCES = {
    path.relative_to(ROOT).as_posix(): path.read_text(encoding="utf-8")
    for folder in ("core", "scheduler", "scripts")
    for path in sorted((ROOT / folder).rglob("*.py"))
}
#: The modules that answer what a limit is.
ANSWER = ("section_limits", "section_planning", "section_home_plan", "section_home_report")


@pytest.fixture(autouse=True)
def _no_file_backups(monkeypatch):
    """The test database is no file, and the importers' copy of it is not what is tested."""
    monkeypatch.setattr(db_admin_ops, "create_backup_snapshot", lambda: {"ok": True})


def _naming(*words: str) -> set[str]:
    return {
        path
        for path, text in SOURCES.items()
        if all(re.search(rf"\b{word}\b", text) for word in words)
        and not path.startswith("core/migrations/")
    }


def test_the_table_has_one_door() -> None:
    assert _naming("SectionLimit") == {
        "core/models.py",
        "core/services/section_limits.py",
        "core/admin.py",  # in a remark: why the form has no limit
    }
    assert "SectionLimit.objects" not in SOURCES["core/admin.py"]


def test_nothing_uses_the_column_of_before() -> None:
    """It is kept for one release, so that going back needs the older code alone.

    ``max_capacity`` is also what the timetable engine calls the chairs of a section, and what the
    save and the plan file call a limit: of those that name the study plan as well, these two."""
    assert _naming("ProgrammeRequirement", "max_capacity") == {
        "core/models.py",
        "core/admin.py",
        "core/services/db_admin_ops.py",
        "core/services/section_limits.py",
    }


@pytest.mark.parametrize("module", ANSWER)
def test_who_asks_names_the_side(module: str) -> None:
    """No function takes a side for granted."""
    taken_for_granted = []
    asking = 0
    for node in ast.walk(ast.parse(SOURCES[f"core/services/{module}.py"])):
        if not isinstance(node, ast.FunctionDef):
            continue
        plain = [*node.args.posonlyargs, *node.args.args]
        without = [None] * (len(plain) - len(node.args.defaults))
        given = zip(plain, [*without, *node.args.defaults], strict=True)
        for argument, default in [
            *given,
            *zip(node.args.kwonlyargs, node.args.kw_defaults, strict=True),
        ]:
            if argument.arg in {"side", "sides"}:
                asking += 1
                if default is not None:
                    taken_for_granted.append(node.name)
    assert taken_for_granted == []
    assert asking


@pytest.mark.parametrize(
    "wrong", [{"side": "X"}, {"side": ""}, {"max_students": 0}, {"max_students": 501}]
)
def test_the_table_takes_a_side_and_a_number_that_means_something(wrong: dict) -> None:
    good = {"programme": "AI", "course_code": "CS211", "side": "M", "max_students": 30}
    with pytest.raises(IntegrityError), transaction.atomic():
        SectionLimit.objects.create(**good | wrong)
    SectionLimit.objects.create(**good)
    with pytest.raises(IntegrityError), transaction.atomic():
        SectionLimit.objects.create(**good | {"max_students": 31})


# ── the change from one limit to two ─────────────────────────────


def test_each_side_starts_with_the_limit_there_was() -> None:
    """A number below 1 was no limit. One above 500 closed no section, as 500 does not."""
    for program, code, limit in (
        ("AI", "CS211", 30),
        ("DS", "CS211", 35),
        ("AI", "AI331", None),
        ("AI", "AI492", 0),
        ("AI", "MATH 203", 999),
        # One course, twice in the plan: a section was sized by the lower number.
        ("IS", "IS 201", 28),
        ("IS", "is201", 25),
        ("IS", "IS 202", 24),
        ("IS", "is202", 27),
    ):
        ProgrammeRequirement.objects.create(
            program=program, course_code=code, credit_hours=3, max_capacity=limit
        )
    before = list(ProgrammeRequirement.objects.order_by("pk").values())

    copy = import_module("core.migrations.0113_limits_to_both_sides").to_both_sides
    copy(apps, SimpleNamespace(connection=connection))

    limits = {("AI", "CS211"): 30, ("DS", "CS211"): 35, ("AI", "MATH203"): 500}
    limits |= {("IS", "IS201"): 25, ("IS", "IS202"): 24}
    assert limits_on_file() == {(*key, side): n for key, n in limits.items() for side in "MF"}
    # The column of before is as it was: the older program still reads it after a way back.
    assert list(ProgrammeRequirement.objects.order_by("pk").values()) == before


# ── a study plan that is taken in ────────────────────────────────

PLAN = "course_code,programme_term,credit_hours\nCS211,3,3\nAI331,5,4\n"


@pytest.fixture
def plan() -> dict:
    """AI teaches CS211 (30 a section) and AI331 (18 women a section)."""
    for code in ("CS211", "AI331"):
        ProgrammeRequirement.objects.create(
            program="AI", course_code=code, course_name=code, credit_hours=3, programme_term=1
        )
    save_limit("AI", "CS211", 30)
    save_limit("AI", "AI331", 18, sides="F")
    return limits_on_file()


def _of_the_women() -> dict:
    return saved_limits(["AI"], ["CS211", "AI331"], sides=("F",))


def _csv(text: str, **options) -> dict:
    return db_admin_ops.import_program_plan("AI", text, **options)


@pytest.mark.parametrize(
    "take_in",
    [
        lambda: _csv(PLAN),
        lambda: _csv(PLAN, replace_existing=True),
        lambda: db_admin_ops.import_oracle_plan_from_rows(
            "AI", [oracle_row("CS211", "CS211"), oracle_row("AI331", "AI331")], True
        ),
    ],
    ids=["csv", "csv, instead of what is there", "Oracle, instead of what is there"],
)
def test_a_plan_that_is_taken_in_keeps_the_limits(plan: dict, take_in) -> None:
    """Until now "replace" took the rows away, and the limits with them, without a word."""
    answer = take_in()
    assert ProgrammeRequirement.objects.filter(program="AI").count() == 2
    assert limits_on_file() == plan
    assert "limits" not in answer
    assert _of_the_women() == {("AI", "CS211"): 30, ("AI", "AI331"): 18}


@pytest.mark.parametrize(
    "gone",
    [
        lambda: db_admin_ops.delete_program_catalog("AI"),
        lambda: _csv(PLAN.replace("AI331", "AI999"), replace_existing=True),
    ],
    ids=["the plan", "the course"],
)
def test_a_limit_waits_until_its_course_is_in_the_plan_again(plan: dict, gone) -> None:
    """Meanwhile it says nothing: the sections of other programmes are not sized by it."""
    gone()
    assert ("AI", "AI331") not in _of_the_women()
    _csv(PLAN)
    assert _of_the_women() == {("AI", "CS211"): 30, ("AI", "AI331"): 18}
    assert limits_on_file() == plan


def test_a_file_with_limits_in_it_writes_them_for_men_and_women(plan: dict) -> None:
    """An empty cell takes a limit away. What the file does not name stays.

    Whatever the order of the file, the limits are written in the order of a save: two that hold
    their rows in different orders would wait for each other for ever.
    """
    save_limit("AI", "AI463", 22)
    text = "course_code,programme_term,credit_hours,max_capacity\ncs 211,3,3,25\nAI331,5,4,\n"
    client = super_admin_client()
    answer = client.post(
        "/ops/db/import-program-plan/",
        json.dumps({"program": "AI", "csv_text": text}),
        content_type="application/json",
    )
    assert answer.status_code == 200, answer.content
    limits = {("AI", "CS211"): 25, ("AI", "AI463"): 22}
    assert limits_on_file() == {(*key, side): n for key, n in limits.items() for side in "MF"}
    changed = [
        {"course_code": "AI331", "side": "F", "old": 18, "new": None},
        {"course_code": "CS211", "side": "M", "old": 30, "new": 25},
        {"course_code": "CS211", "side": "F", "old": 30, "new": 25},
    ]
    assert answer.json()["limits"] == changed
    assert audit_details("db.import_program_plan")[1]["limits"] == changed


@pytest.mark.parametrize("typed", ["0", "501", "-3", "2.5", "thirty"])
def test_a_file_with_a_limit_that_is_none_is_refused_whole(plan: dict, typed: str) -> None:
    text = "course_code,programme_term,credit_hours,max_capacity\nNEW101,1,3,20\n"
    with pytest.raises(ValueError, match="AI331"):
        _csv(f"{text}AI331,5,4,{typed}\n", replace_existing=True)
    assert limits_on_file() == plan
    assert ProgrammeRequirement.objects.filter(program="AI").count() == 2


@pytest.mark.parametrize(
    ("typed", "limit"),
    [("30", 30), (" 30 ", 30), ("٣٠", 30), ("", None), ("  ", None), (None, None)],
)
def test_a_limit_in_a_file(typed: str | None, limit: int | None) -> None:
    assert limit_in_a_file(typed, "CS211") == limit
