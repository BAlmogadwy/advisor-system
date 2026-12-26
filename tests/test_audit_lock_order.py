"""No audit row is written inside a plain transaction.

One writer at a time adds a row to the audit trail: a lock of the program lets it in, and it
locks the last row until its transaction ends. Inside ``transaction.atomic`` the first lock is
given back after each row and the second is kept, so two writers can wait for each other for
ever, and with them everybody who changes anything. ``audited_transaction`` keeps both.

Nobody sees that in a review: the row is often some calls away, like the one that a refused
change writes. So this reads the code and follows every call that stands inside a plain
transaction, by its name and through the imports, to the one function that adds a row; also
a function that somebody hands over to be run there. It cannot follow the methods of an object.
"""

from __future__ import annotations

import ast
from collections.abc import Iterator
from functools import cache
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FOLDERS = ("core", "scheduler", "config", "telegram_gateway", "whatsapp_gateway")
AUDIT = "core.services.audit"
Target = tuple[str, str]  # a module and the name of a function in it


class Code:
    """The project's modules, what each name in them stands for, and who calls whom."""

    def __init__(self, root: Path = ROOT) -> None:
        self.names: dict[str, dict[str, Target]] = {}
        self.functions: dict[Target, list[ast.FunctionDef | ast.AsyncFunctionDef]] = {}
        trees: dict[str, ast.Module] = {}
        for folder in FOLDERS:
            for path in (root / folder).rglob("*.py"):
                if "migrations" not in path.parts:
                    parts = path.relative_to(root).with_suffix("").parts
                    package = parts[-1] == "__init__"
                    module = ".".join(parts[:-1] if package else parts)
                    trees[module] = ast.parse(path.read_text(encoding="utf-8"))
                    self.names[module] = self._imports(trees[module], module, package)
        self.trees, self.modules = trees, set(trees)
        for module, tree in trees.items():
            for node in ast.walk(tree):
                if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
                    self.functions.setdefault((module, node.name), []).append(node)
        calls = {
            at: {to for node in nodes for _, to in self.calls(at[0], node)}
            for at, nodes in self.functions.items()
        }
        self.writes = {(AUDIT, "_append_audit_row")}
        while more := {at for at, to in calls.items() if to & self.writes} - self.writes:
            self.writes |= more

    @staticmethod
    def _imports(tree: ast.Module, module: str, package: bool) -> dict[str, Target]:
        names: dict[str, Target] = {}
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for one in node.names:
                    names[one.asname or one.name] = (one.name, "")
            elif isinstance(node, ast.ImportFrom):
                above = module.split(".")[: len(module.split(".")) - node.level + package]
                start = [".".join(above)] if node.level else []
                source = ".".join([*start, *([node.module] if node.module else [])])
                for one in node.names:
                    names[one.asname or one.name] = (source, one.name)
        return names

    def _means(self, module: str, function: ast.expr) -> Target | None:
        if isinstance(function, ast.Name):
            if (module, function.id) in self.functions:
                return module, function.id
            return self.names[module].get(function.id)
        if not isinstance(function, ast.Attribute):
            return None
        owner = ast.unparse(function.value)
        if owner in {"self", "cls"}:
            return module, function.attr
        source, name = self.names[module].get(owner, ("", ""))
        inside = f"{source}.{name}" if name else source
        return (inside, function.attr) if inside in self.modules else None

    def calls(self, module: str, node: ast.AST) -> Iterator[tuple[int, Target]]:
        for call in ast.walk(node):
            if isinstance(call, ast.Call):
                for function in (call.func, *self._handed_over(call)):
                    if (to := self._means(module, function)) is not None:
                        yield call.lineno, to

    @staticmethod
    def _handed_over(call: ast.Call) -> list[ast.expr]:
        return [*call.args, *(one.value for one in call.keywords)]

    def rows_inside(self, *openers: str) -> dict[str, set[int]]:
        """The lines, by module, that can write an audit row in a transaction so opened."""

        def opens(one: ast.expr) -> bool:
            return ast.unparse(one).split("(")[0] in openers

        found: dict[str, set[int]] = {}
        run_what_they_get: set[Target] = set()
        every = [(at[0], one) for at, nodes in self.functions.items() for one in nodes]
        for module, function in every:
            blocks: list[ast.AST] = [
                node
                for node in ast.walk(function)
                if isinstance(node, ast.With) and any(opens(one.context_expr) for one in node.items)
            ]
            if any(opens(one) for one in function.decorator_list):
                blocks = [function]
            for line, to in (one for block in blocks for one in self.calls(module, block)):
                if to in self.writes and module != AUDIT:
                    found.setdefault(module, set()).add(line)
            given = {one.arg for one in (*function.args.args, *function.args.kwonlyargs)}
            called = {ast.unparse(one.func) for block in blocks for one in _calls_in(block)}
            if given & called:
                run_what_they_get.add((module, function.name))
        for module, tree in self.trees.items():
            for call in _calls_in(tree):
                if self._means(module, call.func) in run_what_they_get:
                    for work in self._handed_over(call):
                        inside = {to for _, to in self.calls(module, work)}
                        if ({self._means(module, work)} | inside) & self.writes:
                            found.setdefault(module, set()).add(call.lineno)
        return found


def _calls_in(node: ast.AST) -> Iterator[ast.Call]:
    return (one for one in ast.walk(node) if isinstance(one, ast.Call))


@cache
def code() -> Code:
    return Code()


def test_no_audit_row_is_written_inside_a_plain_transaction():
    assert code().rows_inside("transaction.atomic", "atomic") == {}


WORK = """from django.db import transaction
from .services import audit
from .services.audit import log as say
def deep(): say()
def run(work, *, then=None):
    with transaction.atomic():
        work()
        then()
def block():
    with transaction.atomic():
        deep()  # seen
        map(deep, "ab")  # seen
@transaction.atomic
def whole():
    audit.log()  # seen
def hand_over():
    run(deep)  # seen
    run(print, then=deep)  # seen
    run(print, then=lambda: deep())  # seen
    run(print, then=print)
def fine():
    with transaction.atomic():
        print()
    deep()
"""


def test_the_search_follows_imports_and_what_is_handed_over(tmp_path):
    services = tmp_path / "core/services"
    services.mkdir(parents=True)
    adds = "def _append_audit_row(): ...\ndef log(): _append_audit_row()\n"
    (services / "audit.py").write_text(adds, encoding="utf-8")
    (tmp_path / "core/work.py").write_text(WORK, encoding="utf-8")
    seen = {number for number, line in enumerate(WORK.splitlines(), 1) if "# seen" in line}
    found = Code(tmp_path).rows_inside("transaction.atomic")
    assert found == {"core.work": seen}


def test_the_search_sees_the_rows_that_are_some_calls_away():
    """Were these transactions plain, it would name them: the seed's new accounts, and the
    refusals of the teacher screen."""
    found = code().rows_inside("audited_transaction")
    assert {"core.management.commands.seed_advisors", "core.instructor_views"} <= found.keys()
    assert len(found["core.instructor_views"]) >= 4
