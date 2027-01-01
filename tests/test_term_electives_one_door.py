"""The electives of a term are in one table with one door, and who asks names the side (ADR-035).

Men and women have lists of their own. Code that reads the table by itself would soon read both
lists as one: it works on every day on which the two are the same.
"""

from __future__ import annotations

import ast
import re
from importlib import import_module
from pathlib import Path
from types import SimpleNamespace

import pytest
from django.apps import apps
from django.conf import settings
from django.db import connection

from core.models import ElectiveCourse, ElectiveTermMapping, TermElective
from core.services.term_electives import offered, offered_in_any_term, sides_of

ROOT = Path(settings.BASE_DIR)
SOURCES = {
    path.relative_to(ROOT).as_posix(): path.read_text(encoding="utf-8")
    for folder in ("core", "scheduler", "scripts")
    for path in sorted((ROOT / folder).rglob("*.py"))
}
#: The modules that answer what is offered. What has no side there is no question about a list.
ANSWER = (
    "elective_readiness",
    "elective_resolver",
    "elective_row_filling",
    "elective_validation",
    "mapped_electives",
    "section_programmes",
    "term_electives",
)


def _naming(word: str) -> set[str]:
    return {
        path
        for path, text in SOURCES.items()
        if re.search(rf"\b{word}\b", text) and not path.startswith("core/migrations/")
    }


def test_the_table_has_one_door() -> None:
    """``elective_validation`` makes the rows that the door writes."""
    assert _naming("TermElective") == {
        "core/models.py",
        "core/services/elective_validation.py",
        "core/services/term_electives.py",
    }
    writer = SOURCES["core/services/elective_validation.py"]
    assert "TermElective.objects" not in writer


def test_nothing_uses_the_table_of_before() -> None:
    """It is kept for one release, so that going back needs the older code alone. A row written
    there is seen by nobody."""
    assert _naming("ElectiveTermMapping") == {"core/models.py"}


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


@pytest.mark.parametrize("side", [None, "m", "MF", "both"])
def test_what_is_no_side_is_refused_at_once(side: str | None) -> None:
    with pytest.raises(ValueError, match="Name the side"):
        offered("1448", 1, side)  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="Name the side"):
        offered_in_any_term(side)  # type: ignore[arg-type]


@pytest.mark.parametrize(
    ("named", "sides"),
    [
        ("M", ("M",)),
        (" f ", ("F",)),
        (["F", "M"], ("M", "F")),
        (["f"], ("F",)),
        ("", ("M", "F")),
        (None, ("M", "F")),
        ([], ("M", "F")),
        ("all", ("M", "F")),
    ],
)
def test_a_timetable_that_names_no_side_is_for_both(
    named: str | list[str] | None, sides: tuple[str, ...]
) -> None:
    assert sides_of(named) == sides


@pytest.mark.django_db
def test_each_side_starts_with_the_list_there_was() -> None:
    """Of every term: the running one's tells what the students of both sides are studying."""
    offered_before = [
        ("1447", 2, "AI", "AI1", "AI463"),
        ("1448", 1, "AI", "AI1", "AI463"),
        ("1448", 1, "AI", "AI1", "AI481"),
        ("1448", 1, "IS", "IS2", "IS411"),
    ]
    for year, term, programme, slot, code in offered_before:
        elective, _ = ElectiveCourse.objects.get_or_create(
            course_code=code, programme=programme, defaults={"course_name": code}
        )
        ElectiveTermMapping.objects.create(
            academic_year=year,
            term=term,
            programme=programme,
            placeholder_code=slot,
            elective=elective,
        )

    copy = import_module("core.migrations.0111_electives_to_both_sides").to_both_sides
    copy(apps, SimpleNamespace(connection=connection))

    row = ("academic_year", "term", "programme", "placeholder_code", "elective__course_code")
    for side in ("M", "F"):
        kept = TermElective.objects.filter(side=side).order_by("pk")
        assert list(kept.values_list(*row)) == offered_before
    # The table of before is as it was: the older code still reads it after a way back.
    assert list(ElectiveTermMapping.objects.order_by("pk").values_list(*row)) == offered_before
