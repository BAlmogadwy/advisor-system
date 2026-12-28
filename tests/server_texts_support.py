"""What the server can say to a page, read from its source: every sentence and code of the
functions that answer it, with a sample in the place of each value. For the tests that ask
the page for the Arabic of each (tests/test_timetable_repair_arabic.py and
tests/test_timetable_split_page_arabic.py)."""

from __future__ import annotations

import ast
import re
from collections.abc import Iterable, Mapping, Set
from itertools import product
from pathlib import Path
from types import MappingProxyType
from typing import NamedTuple

ROOT = Path(__file__).resolve().parents[1]

CODE = r"[A-Z][A-Z0-9]+(?:_[A-Z0-9]+)+"
SENTENCE = r".*[A-Za-z]{2,}[,;:]? [A-Za-z0-9].*"
STATE = r"[a-z]+(?:_[a-z0-9]+)*"
NOTHING: Mapping[str, str | tuple[str, ...]] = MappingProxyType({})
#: Calls that take a text for the log, the database or an engine's own notes, or look for one.
UNSAID = r"(?i)(?:.*\.)?(?:get|_)?log(?:ger|ging)?(?:\(.*\))?\.\w+|.*\.(?:raw|execute|notes\.append|startswith)"


class Speaker(NamedTuple):
    says: str = f"{CODE}|{SENTENCE}"
    #: Only these functions of the file; empty for all of them.
    functions: Set[str] = frozenset()
    #: Not these.
    silent: Set[str] = frozenset()
    #: Texts under these names are left out: a part of an answer that no page draws.
    names: Set[str] = frozenset()
    #: A code in small letters looks like any key of an answer: it counts under these names.
    states: Set[str] = frozenset()
    #: What stands for a value: by the whole expression, or by the last name in it
    #: (`course_code` for `item["course_code"]`). Another value is a 7.
    samples: Mapping[str, str | tuple[str, ...]] = NOTHING


def _place(node: ast.AST, parents: Mapping[ast.AST, ast.AST]) -> tuple[str, str]:
    """The name a text is given ("status", as an argument "status="; "" when it is handed
    on as it is), and its function."""
    name = None
    while (up := parents.get(node)) is not None:
        if name is None:
            if isinstance(up, ast.Dict):
                key = up.keys[up.values.index(node)] if node in up.values else None
                name = "" if key is None else ast.unparse(key).strip("'\"")
            elif isinstance(up, ast.Assign):
                target = up.targets[0]
                name = ast.unparse(target.slice if isinstance(target, ast.Subscript) else target)
                name = name.strip("'\"")
            elif isinstance(up, ast.keyword):
                name = f"{up.arg}="
            elif isinstance(up, ast.Call | ast.Return | ast.Compare):
                name = ""
        if isinstance(up, ast.FunctionDef):
            return name or "", up.name
        node = up
    return name or "", ""


def _unsaid(node: ast.AST, parents: Mapping[ast.AST, ast.AST]) -> bool:
    """Whether the text is only part of another one, a key, a docstring, or not for a page."""
    if isinstance(parents.get(node), ast.Expr | ast.Subscript | ast.Compare):
        return True
    while (up := parents.get(node)) is not None and not isinstance(up, ast.stmt):
        if isinstance(up, ast.FormattedValue) or _is_text(up):
            return True
        if isinstance(up, ast.Call) and re.fullmatch(UNSAID, ast.unparse(up.func)):
            return True
        node = up
    return False


def _is_text(node: ast.AST) -> bool:
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
        return _is_text(node.left) or _is_text(node.right)
    return isinstance(node, ast.JoinedStr) or (
        isinstance(node, ast.Constant) and isinstance(node.value, str)
    )


def _versions(node: ast.AST, samples: Mapping[str, str | tuple[str, ...]]) -> tuple[str, ...]:
    """What the expression may say: more than one for "a if … else b" and for "a or b"."""
    if isinstance(node, ast.Constant):
        return (str(node.value),)
    if isinstance(node, ast.JoinedStr):
        parts = [
            part.value if isinstance(part, ast.FormattedValue) else part for part in node.values
        ]
        return tuple("".join(one) for one in product(*(_versions(part, samples) for part in parts)))
    if isinstance(node, ast.BinOp) and _is_text(node):
        both = (_versions(node.left, samples), _versions(node.right, samples))
        return tuple("".join(one) for one in product(*both))
    said = ast.unparse(node)
    if said not in samples:
        if isinstance(node, ast.IfExp):
            return _versions(node.body, samples) + _versions(node.orelse, samples)
        if isinstance(node, ast.BoolOp) and isinstance(node.op, ast.Or):
            return tuple(one for value in node.values for one in _versions(value, samples))
        said = (re.findall(r"[A-Za-z_]+", said) or [""])[-1]
    sample = samples.get(said, "7")
    return (sample,) if isinstance(sample, str) else sample


def texts(path: str, speaker: Speaker) -> dict[str, str]:
    """What the file can say, and where it says it."""
    said: dict[str, str] = {}
    tree = ast.parse((ROOT / path).read_text(encoding="utf-8"))
    parents = {child: node for node in ast.walk(tree) for child in ast.iter_child_nodes(node)}
    for node in ast.walk(tree):
        if not _is_text(node) or _unsaid(node, parents):
            continue
        name, function = _place(node, parents)
        if (
            name in speaker.names
            or function in speaker.silent
            or (speaker.functions and function not in speaker.functions)
        ):
            continue
        for text in _versions(node, speaker.samples):
            if re.fullmatch(speaker.says, text) or (
                re.fullmatch(STATE, text) and name.rstrip("=") in speaker.states
            ):
                said.setdefault(
                    text, f"{path}:{getattr(node, 'lineno', 0)} {function} {name}".strip()
                )
    return said


_APART = re.compile(f"{chr(0x2066)}[^{chr(0x2069)}]*{chr(0x2069)}")


def not_arabic(said: Mapping[str, str], answers: Iterable[str]) -> list[str]:
    """The texts whose answer has no Arabic letter, a word outside what is set apart, or a
    sentence inside it, each with its place."""
    return [
        f"{where}: {text!r}" + (f" -> {answer!r}" if answer != text else "")
        for (text, where), answer in zip(said.items(), answers, strict=True)
        if not re.search(f"[{chr(0x621)}-{chr(0x64A)}]", answer)
        or re.search("[A-Za-z]{2,}", _APART.sub("", answer))
        or re.search("[A-Za-z]{2,} [a-z]{2,}", answer)
    ]
