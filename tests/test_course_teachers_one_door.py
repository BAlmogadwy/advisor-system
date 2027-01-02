"""Who may teach a course is in one table with one door, and who asks names the side (ADR-042).

Until now each programme had its own list, and every reader put them together in a way of its own.
Code that reads the table by itself would soon do that again.
"""

from __future__ import annotations

import ast
import re
from pathlib import Path

import pytest
from django.conf import settings

ROOT = Path(settings.BASE_DIR)
SOURCES = {
    path.relative_to(ROOT).as_posix(): path.read_text(encoding="utf-8")
    for folder in ("core", "scheduler", "scripts")
    for path in sorted((ROOT / folder).rglob("*.py"))
}
#: The modules that answer who may teach a course, and who says so.
ANSWER = ("access/teachers", "course_teachers", "department_courses")


def _naming(word: str) -> set[str]:
    return {
        path
        for path, text in SOURCES.items()
        if re.search(rf"\b{word}\b", text) and not path.startswith("core/migrations/")
    }


def test_the_table_has_one_door() -> None:
    assert _naming("CourseTeacher") == {
        "core/models.py",
        "core/services/course_teachers.py",
        "core/services/people_repair.py",  # as a word of its audit row
    }
    assert "CourseTeacher." not in SOURCES["core/services/people_repair.py"]


def test_nothing_reads_the_table_of_before() -> None:
    """It is kept for one release, so that going back needs the older code alone. Only the join
    of two teachers still touches it: a teacher who stands in it could not be deleted."""
    assert _naming("CourseInstructor") == {
        "core/models.py",
        "core/services/people_repair.py",
    }
    assert _naming("course_links") == {"core/models.py"}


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
            if argument.arg == "side":
                asking += 1
                if default is not None:
                    taken_for_granted.append(node.name)
    assert taken_for_granted == []
    assert asking
