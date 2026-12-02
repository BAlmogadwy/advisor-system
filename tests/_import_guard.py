"""What a module imports as it loads, for the "imported lazily" guards."""

from __future__ import annotations

import ast


def load_time_imports(source: str) -> set[str]:
    """Every module a file imports when it loads: each import outside a
    function body, wherever it sits in the file (not only above the first
    ``def``), as its module and, for a ``from`` import, as ``module.name``."""
    tree = ast.parse(source)
    lazy = {
        id(node)
        for function in ast.walk(tree)
        if isinstance(function, ast.FunctionDef | ast.AsyncFunctionDef)
        for node in ast.walk(function)
    }
    names: set[str] = set()
    for node in ast.walk(tree):
        if id(node) in lazy:
            continue
        if isinstance(node, ast.Import):
            names.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            module = node.module or ""
            names.add(module)
            names.update(f"{module}.{alias.name}" for alias in node.names)
    return names
