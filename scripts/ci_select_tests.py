"""Choose the tests that a change needs.

The whole suite takes about 20 minutes on ten machines.  A pull request runs only the
tests that have to do with the files it changes.  The whole suite runs every night, and
before every release ("Tests on GitHub" in RELEASE_RUNBOOK.md).

A test file is chosen for a changed file when it

* is the changed file, or uses it: imports it, names it or asks for one of its pages;
* uses a file that uses the changed one: one step, not more, but for a template from all the
  templates that show it;
* works in a browser or in Node, and the change touches a page: its template, script,
  style, view or address.

Besides, every change runs the single tests that check a rule for the whole project: those
that walk through its folders, its pages or its tables, or have a script do it.

"Uses" is read from the files as they are, so there is no list to keep up to date.  What
cannot be read that way needs the whole suite: the tables, the packages, the policies, the
settings that Django reads itself, the set-up of the tests, these scripts, or a file that no
test knows.

This choice can miss a test, and then the mistake shows the next night.  That is why a pull
request gets the whole suite, too, while the last full run on ``master`` is red, too old or
unknown (``scripts/ci_full_run.py``).

On GitHub (.github/workflows/ci.yml) and for a branch on your own computer::

    python -m scripts.ci_select_tests --base HEAD^1
    python -m scripts.ci_select_tests --base origin/master
"""

from __future__ import annotations

import argparse
import ast
import difflib
import json
import math
import os
import re
import subprocess  # nosec B404
from collections import Counter, defaultdict
from collections.abc import Iterable, Iterator, Mapping, Sequence, Set
from dataclasses import dataclass, field
from fnmatch import fnmatchcase
from functools import cached_property
from pathlib import Path, PurePosixPath

from scripts import ci_full_run

ROOT = Path(__file__).resolve().parents[1]
SECONDS_FILE = Path(__file__).with_name("ci_test_seconds.json")

# ── What cannot be read from the files ───────────────────────────────────────

# A change here can change the result of any test.
EVERYTHING = (
    ".github/*",
    "scripts/ci_*",
    "requirements*.txt",
    ".python-version",
    "runtime.txt",
    "pyproject.toml",
    "package.json",
    "package-lock.json",
    "manage.py",
    "config/*",
    "*/models.py",
    "*/migrations/*",
    "*/apps.py",
    "*/middleware.py",
    "*/__init__.py",
    "policies/*.yaml",
)
# Programs only speak of these, in their comments. A test that reads one names it itself.
NOTHING = ("*.md", ".gitignore", ".gitattributes", ".git-blame-ignore-revs")
# In these long lists the changed entries count, not the file.
SETTINGS = "config/settings.py"
ROOT_URLS = "config/urls.py"
URLS = ("*/urls.py",)
# Django has no setting with such a name: only this project reads it.
OWN_SETTING = re.compile(r"(TIMETABLE|STUDENT|EXAM|PLANNER|TELEGRAM|WHATSAPP|SENDGRID|BREVO)_")

PAGES = ("static/*", "*/templates/*")
TEMPLATES = ("*.html",)
# board.js?v=3: a template raises the number whenever that file changes, and is still the same.
VERSION = re.compile(r"\?v=\d+")
READABLE = (".py", ".html", ".js", ".cjs", ".css")
# A word of a file name, without the full stop after it.
WORD = re.compile(r"[\w.-]*\w")
# f"core/services/{name}.py" or f"core.services.{name}", the names elsewhere in the file.
FILE_BY_NAME = re.compile(r"[\w/.-]+\*[\w.-]*")
OPENS_A_PAGE = re.compile(r"playwright|live_server|LiveServer|[\"']node[\"']")
WALKS = re.compile(
    r"rglob|\.glob\(|iterdir|os\.walk|walk_packages|ls-files|git.{1,4}grep"
    r"|get_resolver|urlpatterns|get_models|get_commands"
)

# ── How many machines ────────────────────────────────────────────────────────

MOST_PARTS = 10
# As much as one machine should get, in the seconds of ci_test_seconds.json.  With less,
# getting the machines ready would take longer than the tests.
PART_SECONDS = 240.0
UNKNOWN_FILE_SECONDS = 20.0


def matches(path: str, patterns: Iterable[str]) -> bool:
    return any(fnmatchcase(path, pattern) for pattern in patterns)


def is_test(path: str) -> bool:
    return re.fullmatch(r"(tests|core)/(.*/)?(test_[^/]*|[^/]*_test)\.py", path) is not None


# ── What one file says ───────────────────────────────────────────────────────


@dataclass
class Facts:
    """What a file says about others, before anybody knows which others there are."""

    modules: set[str] = field(default_factory=set)  # what it imports, with dots
    words: set[str] = field(default_factory=set)  # the words in its strings
    strings: set[str] = field(default_factory=set)  # its short strings, whole
    opens_a_page: bool = False
    # Its tests that check the whole project.  Only a * if it lists the files for others.
    rules: set[str] = field(default_factory=set)

    def add(self, text: str) -> None:
        self.words.update(re.findall(WORD, text))
        if len(text) <= 200:
            self.strings.add(text)


def facts(path: str, text: str) -> Facts:
    found = Facts()
    if not path.endswith(".py"):
        found.words = found.strings = set(re.findall(WORD, text))
        return found
    tree = ast.parse(text)
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            found.modules.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            module = imported_from(node, path)
            found.modules.update([module, *(f"{module}.{alias.name}" for alias in node.names)])
        elif isinstance(node, ast.Constant) and isinstance(node.value, str):
            found.add(node.value)
        elif isinstance(node, ast.JoinedStr):
            found.add(joined(node))
        elif isinstance(node, ast.Attribute) and OWN_SETTING.match(node.attr):
            found.words.add(node.attr)  # settings.TIMETABLE_...
        elif isinstance(node, ast.keyword) and node.arg and OWN_SETTING.match(node.arg):
            found.words.add(node.arg)  # override_settings(TIMETABLE_...=True)
    found.opens_a_page = OPENS_A_PAGE.search(text) is not None
    if WALKS.search(text):
        if is_test(path):
            found.rules = walking_tests(tree)
        elif path.startswith("tests/") or "ls-files" in text:
            found.rules = {"*"}
    return found


def imported_from(node: ast.ImportFrom, path: str) -> str:
    package = path.removesuffix(".py").split("/")[: -node.level] if node.level else []
    return ".".join([*package, *([node.module] if node.module else [])])


def joined(node: ast.JoinedStr) -> str:
    """An f-string with a * for every value in it."""
    return "".join(
        str(part.value) if isinstance(part, ast.Constant) else "*" for part in node.values
    )


def walking_tests(tree: ast.Module) -> set[str]:
    """The tests that walk through the project, themselves or by a function of their file.

    Only ``*`` when the file already walks while it is loaded: then it is all its tests.
    """
    functions: dict[str, str] = defaultdict(str)
    outside = []
    todo: list[ast.stmt] = list(tree.body)
    while todo:
        node = todo.pop()
        if isinstance(node, ast.ClassDef):
            todo.extend(node.body)
        elif isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
            functions[node.name] += ast.unparse(node) + "\n"
        else:
            outside.append(ast.unparse(node))
    if any(WALKS.search(text) for text in outside):
        return {"*"}
    walking: set[str] = set()
    more = {name for name, text in functions.items() if WALKS.search(text)}
    while more - walking:
        walking |= more
        names = re.compile(rf"\b({'|'.join(sorted(walking))})\b")
        more = {name for name, text in functions.items() if names.search(text)}
    return {name for name in walking if name.startswith("test")}


# ── Pages ────────────────────────────────────────────────────────────────────


@dataclass(frozen=True)
class Route:
    """One entry of a urls.py."""

    shape: str  # /ops/exam/runs/*/
    name: str
    modules: frozenset[str]  # where its view is
    lines: range

    def asked_by(self, own: Facts) -> bool:
        if self.name and self.name in own.strings:
            return True
        return any(same_page(text, self.shape) for text in own.strings if text.startswith("/"))


def same_page(asked: str, shape: str) -> bool:
    mine, theirs = re.split(r"[?#]", asked)[0].split("/"), shape.split("/")
    return len(mine) == len(theirs) and all(
        a == b or "*" in a or "*" in b for a, b in zip(mine, theirs, strict=True)
    )


def path_calls(text: str) -> Iterator[tuple[ast.Call, str]]:
    """Every entry of a urls.py with its address, a * for every value in it."""
    for node in ast.walk(ast.parse(text)):
        kind = getattr(node.func, "id", "") if isinstance(node, ast.Call) else ""
        if isinstance(node, ast.Call) and kind in ("path", "re_path"):
            address = node.args[0].value if isinstance(node.args[0], ast.Constant) else "*"
            value = r"<[^>]*>" if kind == "path" else r"\([^()]*\)"
            yield node, re.sub(value, "*", str(address).strip("^$"))


def routes(path: str, text: str, prefix: str, module_of: Mapping[str, str]) -> list[Route]:
    origin = {}
    for node in ast.walk(ast.parse(text)):
        if isinstance(node, ast.ImportFrom):
            module = imported_from(node, path)
            for alias in node.names:
                file = module_of.get(f"{module}.{alias.name}") or module_of.get(module)
                origin[alias.asname or alias.name] = file
    found = []
    for call, address in path_calls(text):
        label = next((k.value for k in call.keywords if k.arg == "name"), None)
        files = {origin.get(n.id) for n in ast.walk(call.args[1]) if isinstance(n, ast.Name)}
        found.append(
            Route(
                shape=f"/{prefix}{address}",
                name=str(label.value) if isinstance(label, ast.Constant) else "",
                modules=frozenset(file for file in files if file),
                lines=range(call.lineno, (call.end_lineno or call.lineno) + 1),
            )
        )
    return found


# ── What the files say about each other ──────────────────────────────────────


class Project:
    """One version of the project.

    ``paths`` are its files and those the change deleted, which others may still use.
    ``urls`` holds the texts of all urls.py.
    """

    def __init__(
        self, paths: Iterable[str], read: Mapping[str, Facts], urls: Mapping[str, str]
    ) -> None:
        self.paths = set(paths)
        self.facts = read
        self.tests = sorted(path for path in read if is_test(path))
        self.module_of = {}
        self.named: dict[str, set[str]] = defaultdict(set)
        for path in self.paths:
            if path.endswith(".py"):
                module = path.removesuffix(".py").removesuffix("/__init__")
                self.module_of[module.replace("/", ".")] = path
            for name in names_of(path):
                self.named[name].add(path)
        self.prefix = {}
        for call, address in path_calls(urls[ROOT_URLS]):
            for node in ast.walk(call.args[1]):
                if isinstance(node, ast.Constant) and node.value in self.module_of:
                    self.prefix[self.module_of[node.value]] = address
        self.pages = [
            page
            for path, text in urls.items()
            if path != ROOT_URLS
            for page in self.routes(path, text)
        ]
        self.views = set().union(*(page.modules for page in self.pages))

    def routes(self, path: str, text: str) -> list[Route]:
        return routes(path, text, self.prefix.get(path, ""), self.module_of)

    def file_of(self, dotted: str) -> str | None:
        """The file of core.services.rbac.get_role: the longest beginning that is a module."""
        while dotted and dotted not in self.module_of:
            dotted = dotted.rpartition(".")[0]
        return self.module_of.get(dotted)

    @cached_property
    def uses(self) -> dict[str, set[str]]:
        """The files that every file imports or names, or whose pages a test asks for."""
        found = {}
        for path, own in self.facts.items():
            dotted = own.modules | {word for word in own.words if "." in word}
            used = {file for file in map(self.file_of, dotted) if file}
            used = used.union(*(self.named[word] for word in own.words & self.named.keys()))
            for shape in filter(FILE_BY_NAME.fullmatch, own.strings):
                full = {shape.replace("*", name) for name in own.strings}
                used |= full & self.paths
                used.update(self.module_of[name] for name in full & self.module_of.keys())
            if path.startswith("tests/"):
                used = used.union(*(page.modules for page in self.pages if page.asked_by(own)))
            found[path] = used
        return found

    @cached_property
    def users(self) -> dict[str, set[str]]:
        """The other way round."""
        found: dict[str, set[str]] = defaultdict(set)
        for path, used in self.uses.items():
            for other in used:
                found[other].add(path)
        return found

    @cached_property
    def around(self) -> dict[str, set[str]]:
        """Every test with all it uses, itself or through other files in tests/."""
        found = {}
        for test in self.tests:
            seen, todo = {test}, [test]
            while todo:
                more = self.uses.get(todo.pop(), set()) - seen
                seen |= more
                todo += [path for path in more if path.startswith("tests/")]
            found[test] = seen
        return found

    @cached_property
    def set_up(self) -> set[str]:
        """What every test gets, whether it says so or not: tests/conftest.py and its helpers."""
        seen: set[str] = set()
        todo = ["tests/conftest.py"]
        while todo:
            path = todo.pop()
            seen.add(path)
            used = self.uses.get(path, set()) - seen
            todo += [other for other in used if other.startswith("tests/") and not is_test(other)]
        return seen

    @cached_property
    def page_tests(self) -> set[str]:
        openers = {path for path, own in self.facts.items() if own.opens_a_page}
        openers = {path for path in openers if path.startswith("tests/") or is_test(path)}
        return {test for test in self.tests if self.around[test] & openers}

    def tests_of(self, files: set[str]) -> set[str]:
        """The tests that use one of the files, or a file that uses one of them."""
        near = files.union(*(self.users.get(path, set()) for path in files))
        return {test for test in self.tests if self.around[test] & near}

    def shown_in(self, template: str) -> set[str]:
        """The template with all others that show it: extend or include it, at any depth."""
        seen, todo = {template}, [template]
        while todo:
            more = {path for path in self.users.get(todo.pop(), set()) if matches(path, TEMPLATES)}
            todo += more - seen
            seen |= more
        return seen

    def rules_of(self, test: str) -> set[str]:
        """Its tests that check the whole project."""
        helpers = {path for path in self.around[test] & self.facts.keys() if not is_test(path)}
        listed = any(self.facts[path].rules for path in helpers)
        return {"*"} if listed else self.facts[test].rules


def names_of(path: str) -> set[str]:
    """The words by which other files speak of this one, beside importing it."""
    name = PurePosixPath(path).name
    if "/management/commands/" in path:
        return {name, name.removesuffix(".py")}
    if path.startswith("tests/frontend/"):
        return {name, name.removesuffix(".cjs"), name.removesuffix(".test.cjs")}
    return {name}


# ── The choice ───────────────────────────────────────────────────────────────


@dataclass
class Choice:
    everything: list[str] = field(default_factory=list)  # why the whole suite, or empty
    files: dict[str, str] = field(default_factory=dict)  # test files, each with one reason
    rules: list[str] = field(default_factory=list)  # single tests, tests/test_x.py::test_name


def choose(
    changed: Sequence[str],
    project: Project,
    old: Mapping[str, str],
    new: Mapping[str, str],
    gone: Set[str] = frozenset(),
) -> Choice:
    """The tests for these changed files, of which some are gone.

    ``old`` and ``new`` hold the texts of the changed SETTINGS, URLS and TEMPLATES.
    """
    choice = Choice()
    for path in changed:
        try:
            if path == SETTINGS:
                hits = tests_of_settings(project, old.get(path, ""), new.get(path, ""))
            elif matches(path, URLS) and path != ROOT_URLS:
                hits = tests_of_routes(project, path, old.get(path, ""), new.get(path, ""))
            elif matches(path, EVERYTHING) or path in project.set_up:
                raise NeedsEverything("can change the result of any test")
            elif matches(path, NOTHING):
                hits = {test for test in project.tests if path in project.uses[test]}
            else:
                before, after = (VERSION.sub("", texts.get(path, "")) for texts in (old, new))
                new_page = matches(path, TEMPLATES) and before != after
                hits = project.tests_of(project.shown_in(path) if new_page else {path})
                if matches(path, PAGES) or path in project.views:
                    hits |= project.page_tests
                elif not hits and path not in gone:
                    raise NeedsEverything("is known to no test")
        except NeedsEverything as reason:
            choice.everything.append(f"{path} {reason}")
        else:
            for test in sorted(hits):
                choice.files.setdefault(test, path)
    choice.rules = sorted(
        f"{test}::{name}" for test in project.tests for name in project.rules_of(test)
    )
    return choice


class NeedsEverything(Exception):
    """The file cannot be tied to single tests."""


@dataclass
class Side:
    """One side of a change in a long list: the file before it, or after it."""

    text: str
    lines: set[int]  # the numbers of those that the other side does not have
    is_new: bool

    def statements(self) -> list[ast.stmt]:
        """Those with a changed line."""
        return [node for node in ast.parse(self.text).body if self.lines & lines_of(node)]


def lines_of(node: ast.stmt | ast.expr) -> set[int]:
    return set(range(node.lineno, (node.end_lineno or node.lineno) + 1))


def both_sides(old: str, new: str) -> tuple[Side, Side]:
    before, after = Side(old, set(), False), Side(new, set(), True)
    lines = old.splitlines(), new.splitlines()
    for kind, a, b, c, d in difflib.SequenceMatcher(None, *lines, False).get_opcodes():
        if kind != "equal":
            before.lines.update(range(a + 1, b + 1))
            after.lines.update(range(c + 1, d + 1))
    return before, after


def names_in(node: ast.AST, kind: type[ast.expr_context]) -> set[str]:
    found = (part for part in ast.walk(node) if isinstance(part, ast.Name))
    return {part.id for part in found if isinstance(part.ctx, kind)}


def tests_of_settings(project: Project, old: str, new: str) -> set[str]:
    hits: set[str] = set()
    for side in both_sides(old, new):
        for node in side.statements():
            names = names_in(node, ast.Store)
            if not names or not all(map(OWN_SETTING.match, names)):
                raise NeedsEverything(f"changes {', '.join(sorted(names)) or 'more than settings'}")
            if names & names_in(ast.parse(side.text), ast.Load):
                raise NeedsEverything(f"changes {', '.join(sorted(names))}, read by other settings")
            for name in names:
                readers = {path for path, own in project.facts.items() if name in own.words}
                known = project.tests_of(readers - {SETTINGS})
                if not known and side.is_new:
                    raise NeedsEverything(f"changes {name}, known to no test")
                hits |= known
    return hits


def tests_of_routes(project: Project, path: str, old: str, new: str) -> set[str]:
    hits: set[str] = set()
    for side in both_sides(old, new):
        for node in side.statements():
            if isinstance(node, ast.Import | ast.ImportFrom):
                continue  # a wrong one stops every page, and the rules ask for pages
            if not isinstance(node, ast.Assign) or names_in(node, ast.Store) != {"urlpatterns"}:
                raise NeedsEverything("changes more than its list of pages")
        for page in project.routes(path, side.text):
            if side.lines & set(page.lines):
                askers = {file for file, own in project.facts.items() if page.asked_by(own)}
                known = project.tests_of(askers - {path})
                if not known and side.is_new:
                    raise NeedsEverything(f"changes {page.shape}, known to no test")
                hits |= known | project.page_tests
    return hits


# ── The command ──────────────────────────────────────────────────────────────


def expected_seconds(choice: Choice, known: Mapping[str, Mapping[str, float]]) -> float:
    """How long the chosen tests should take one after the other."""
    if choice.everything:
        return math.inf
    whole, single = Counter(known["files"]), Counter[str]()
    for nodeid, seconds in known["tests"].items():
        whole[nodeid.split("::")[0]] += seconds
        single[nodeid.split("::")[0] + "::" + nodeid.split("[")[0].split("::")[-1]] += seconds
    total = sum(whole.get(file, UNKNOWN_FILE_SECONDS) for file in choice.files)
    for rule in choice.rules:
        file, name = rule.split("::")
        if file not in choice.files:
            total += whole[file] if name == "*" else single[rule] + 0.5
    return total


def machines(seconds: float) -> int:
    return max(1, math.ceil(min(seconds / PART_SECONDS, MOST_PARTS)))


def git(*arguments: str) -> str:
    done = subprocess.run(  # nosec B603 B607
        ["git", *arguments], cwd=ROOT, capture_output=True, check=True, encoding="utf-8"
    )
    return done.stdout


def choose_since(base: str) -> tuple[list[str], Choice]:
    """The files that differ from ``base``, and the tests they need."""
    start = git("merge-base", base, "HEAD").strip()
    changed = git("diff", "--name-only", "--no-renames", "-z", start).split("\0")[:-1]
    paths = [path for path in git("ls-files", "-z").split("\0")[:-1] if (ROOT / path).is_file()]
    texts = {p: (ROOT / p).read_text(encoding="utf-8") for p in paths if p.endswith(READABLE)}
    gone = set(changed) - set(paths)
    read = {}
    for path, text in texts.items():
        try:
            read[path] = facts(path, text)
        except SyntaxError:
            return changed, Choice(everything=[f"{path} cannot be read"])
    project = Project(gone.union(paths), read, {p: t for p, t in texts.items() if matches(p, URLS)})
    compared = [path for path in changed if matches(path, (SETTINGS, *URLS, *TEMPLATES))]
    old = {p: git("show", f"{start}:{p}") for p in compared if git("ls-tree", start, p)}
    return changed, choose(changed, project, old, texts, gone)


def report(changed: Sequence[str], choice: Choice) -> str:
    if choice.everything:
        lines = ["The whole suite runs, because:"]
        lines += [f"- {reason}" for reason in choice.everything[:10]]
    else:
        reasons = Counter(choice.files.values())
        lines = [
            "A short test. The whole suite runs every night and before a release.",
            f"- changed files: {len(changed)}",
            f"- test files that have to do with them: {len(choice.files)}",
            *(f"  - {count} for {path}" for path, count in reasons.most_common(20)),
            f"- single tests that check the whole project: {len(choice.rules)}",
        ]
    return "\n".join(lines)


def main(arguments: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="See the text at the top of this script.")
    parser.add_argument("--base", required=True, help="the version before the change")
    options = parser.parse_args(arguments)
    event = os.environ.get("GITHUB_EVENT_NAME", "")
    changed: list[str] = []
    if event in ("", "pull_request"):
        changed, choice = choose_since(options.base)
        for test, path in sorted(choice.files.items()):
            print(f"{test}  ({path})")
    else:
        choice = Choice(everything=["this run was started by the clock or by hand"])
    if event == "pull_request" and (problem := ci_full_run.problem_on_master()):
        choice.everything.append(problem)
    known = json.loads(SECONDS_FILE.read_text(encoding="utf-8"))
    wanted = machines(expected_seconds(choice, known))
    text = report(changed, choice)
    print(text)
    if event:
        selection = {
            "everything": bool(choice.everything),
            "files": sorted(choice.files),
            "rules": choice.rules,
        }
        with Path(os.environ["GITHUB_OUTPUT"]).open("a", encoding="utf-8") as output:
            output.write(f"selection={json.dumps(selection)}\n")
            output.write(f"parts={json.dumps(list(range(1, wanted + 1)))}\n")
        with Path(os.environ["GITHUB_STEP_SUMMARY"]).open("a", encoding="utf-8") as summary:
            summary.write(text + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
