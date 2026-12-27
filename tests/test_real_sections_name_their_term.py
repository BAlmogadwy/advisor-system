"""Nobody asks for "the real sections": everybody says of which term.

The sections of two terms stand side by side from the day the next one is planned until the
running one is over, and the registrar gives both the same labels. A reader that asks for every
section without a timetable of its own (``scenario__isnull=True``) mixes them, and nothing on a
screen would show it. So that question is asked in `core.services.real_sections` alone, where a
term has to be named, and the few that mean every term are listed here with their reason.
"""

from __future__ import annotations

import ast
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
READ = ("core", "scripts", "ops", "evals", "scheduler", "telegram_gateway", "whatsapp_gateway")

#: Who may still ask for the rows without a timetable, by file and function ("*" is the whole
#: file), and why.
RAW = {
    ("core/services/real_sections.py", "*"): "the place where it is asked",
    ("core/models.py", "*"): "the rules of the table itself",
    ("core/management/commands/export_release_seed.py", "*"): "whole tables, term and all",
    ("core/services/term_sections.py", "import_term_sections_from_csv"): "writes it with its term",
    ("evals/advisor/run_v21_saudi_e2e.py", "*"): "counts whole tables before and after a run",
    (
        "core/services/timetable_delta.py",
        "_capture_state",
    ): "reads a frozen copy by SQL, always one named term",
}

#: Who may ask for the real sections, registrations or teachers of ANY term, and why.
ANY_TERM = {
    ("core/services/course_identity.py", "SharedCodes"): "each registration with its own term",
    ("core/services/db_admin_ops.py", "delete_external_courses"): "the course goes from every term",
    ("core/services/people_names.py", "_sides"): "whom a person has ever taught",
    ("core/services/people_repair.py", "_at_the_same_time"): "compares within one term each",
    ("core/services/people_repair.py", "_one_teacher"): "one person's rows of every term move",
    ("core/services/section_programmes.py", "reconcile_observed_section_programs"): "by row id",
    ("core/services/student_sections.py", "arabic_term_section_course_names"): "a course's name",
    ("core/services/student_sections.py", "_registered_before"): "asks for an earlier term",
    ("core/services/student_sections.py", "replace_student_term_sections"): "by row id, to refuse",
    (
        "core/services/timetable_request_checks.py",
        "_sections_now",
    ): "each request with its own term",
    ("core/services/timetable_scenario_copy.py", "_copy_locked"): "each row with its own term",
}

_SQL = re.compile(r"\bscenario_id\s+IS\s+NULL\b", re.IGNORECASE)
_ANY = {"of_any_term", "links_of_any_term", "teachers_of_any_term"}


def _is(node: ast.AST, value: object) -> bool:
    return isinstance(node, ast.Constant) and node.value is value


def _asks_for_rows_without_a_timetable(node: ast.AST) -> bool:
    if isinstance(node, ast.keyword) and node.arg:
        field = node.arg.rsplit("__", 1)
        if len(field) == 2 and field[1] == "isnull":
            return field[0].split("__")[-1] in ("scenario", "scenario_id") and _is(node.value, True)
        return node.arg.split("__")[-1] in ("scenario", "scenario_id") and _is(node.value, None)
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return bool(_SQL.search(node.value)) or node.value.endswith("scenario__isnull")
    return False


def _asks_for_any_term(node: ast.AST) -> bool:
    name = getattr(node, "attr", None) if isinstance(node, ast.Attribute) else None
    if isinstance(node, ast.Name):
        name = node.id
    return name in _ANY


def places(source: str) -> tuple[set[str], set[str]]:
    """The functions of a file that ask the one question, and those that ask the other."""
    raw: set[str] = set()
    any_term: set[str] = set()

    def walk(node: ast.AST, where: str) -> None:
        for child in ast.iter_child_nodes(node):
            inside = where
            if isinstance(child, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef) and (
                where == "the file itself"
            ):
                inside = child.name
            if _asks_for_rows_without_a_timetable(child):
                raw.add(inside)
            if _asks_for_any_term(child):
                any_term.add(inside)
            walk(child, inside)

    walk(ast.parse(source), "the file itself")
    return raw, any_term


def everywhere() -> tuple[set[tuple[str, str]], set[tuple[str, str]]]:
    raw: set[tuple[str, str]] = set()
    any_term: set[tuple[str, str]] = set()
    for folder in READ:
        for path in sorted((ROOT / folder).rglob("*.py")):
            name = path.relative_to(ROOT).as_posix()
            if "/migrations/" in name or "/node_modules/" in name:
                continue
            first, second = places(path.read_text(encoding="utf-8-sig"))
            raw |= {(name, where) for where in first}
            any_term |= {(name, where) for where in second}
    return raw, any_term


@pytest.fixture(scope="module")
def found() -> tuple[set[tuple[str, str]], set[tuple[str, str]]]:
    return everywhere()


def _beyond(asked: set[tuple[str, str]], allowed: dict[tuple[str, str], str]) -> list[str]:
    return sorted(
        f"{name}: {where}"
        for name, where in asked
        if (name, where) not in allowed and (name, "*") not in allowed
    )


def test_the_real_sections_are_asked_for_by_term(found):
    asked, _any_term = found
    assert _beyond(asked, RAW) == [], (
        "These ask for every real section, of whatever term. Ask `core.services.real_sections` "
        "for those of ONE term: of_term, links_of_term, teachers_of_term."
    )


def test_every_term_at_once_is_asked_for_by_the_few_that_mean_it(found):
    _raw, asked = found
    asked = {one for one in asked if one[0] != "core/services/real_sections.py"}
    assert _beyond(asked, ANY_TERM) == [], (
        "These read the sections of every term together. If that is right, say why in ANY_TERM."
    )


def test_the_lists_name_nobody_who_stopped_asking(found):
    """A reason that outlives its reader would let the next one in unseen."""
    raw, any_term = found
    files = {name for name, _where in raw}
    assert {
        one for one in RAW if one not in raw and not (one[1] == "*" and one[0] in files)
    } == set()
    assert set(ANY_TERM) - any_term == set()


@pytest.mark.parametrize(
    "line",
    [
        "TermSection.objects.filter(scenario__isnull=True)",
        "TermSection.objects.filter(scenario=None, course_key=key)",
        "TermSection.objects.filter(scenario_id=None)",
        "rows.filter(term_section__scenario__isnull=True)",
        "rows.filter(Q(term_section__scenario_id__isnull=True) | Q(pk=1))",
        "rows.filter(**{'term_section__scenario__isnull': True})",
        "cursor.execute('SELECT 1 FROM term_sections WHERE scenario_id is  null')",
    ],
)
def test_the_question_is_recognised_however_it_is_written(line):
    assert places(f"def reader():\n    return {line}\n") == ({"reader"}, set())


@pytest.mark.parametrize(
    "line",
    [
        "TermSection.objects.filter(scenario__isnull=False)",
        "TermSection.objects.filter(scenario=draft)",
        "real_sections.of_term(year, term)",
        "TimetableScenario.objects.filter(term=None)",
    ],
)
def test_a_draft_or_a_named_term_is_no_such_question(line):
    assert places(f"def reader():\n    return {line}\n") == (set(), set())


def test_every_term_at_once_is_recognised_by_either_name():
    for line in ("real_sections.of_any_term()", "links_of_any_term().first()"):
        assert places(f"class Reader:\n    def one(self):\n        return {line}\n") == (
            set(),
            {"Reader"},
        )
